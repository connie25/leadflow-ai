# -*- coding: utf-8 -*-
"""
URL 抓取 routes
"""
import json
import uuid
import logging
import threading
from datetime import datetime, timedelta
from flask import Blueprint, request, jsonify, render_template, session, current_app
from sqlalchemy import text, desc

from models import db, UrlFetchTask, UrlFetchResult, Lead, ImportBatch
from services.url_fetcher import normalize_url, fetch_url_with_depth
from services.lead_extractor import extract_customer_from_webpage, GeminiQuotaExceededError

logger = logging.getLogger(__name__)

url_fetch_bp = Blueprint('url_fetch', __name__)

MAX_URLS_PER_TASK = 20  # 单次任务最多 20 个 URL


def _current_operator():
    user = session.get('user') or {}
    return user.get('id'), user.get('username') or user.get('name') or '未知'


def _normalize_email(email):
    return (email or '').strip().lower()


# ════════════════════════════════════════════════════════════
# 页面路由
# ════════════════════════════════════════════════════════════
@url_fetch_bp.route('/task-import-url.html')
def page_url_fetch():
    return render_template('task-import-url.html')


# ════════════════════════════════════════════════════════════
# 任务 CRUD
# ════════════════════════════════════════════════════════════

@url_fetch_bp.route('/api/url-fetch/tasks', methods=['GET'])
def list_tasks():
    page = int(request.args.get('page', 1))
    size = int(request.args.get('size', 20))

    q = UrlFetchTask.query.order_by(desc(UrlFetchTask.created_at))
    total = q.count()
    items = q.offset((page - 1) * size).limit(size).all()

    return jsonify({
        'success': True,
        'total': total,
        'page': page,
        'size': size,
        'items': [t.to_dict() for t in items],
    })


@url_fetch_bp.route('/api/url-fetch/tasks/<int:task_id>', methods=['GET'])
def get_task(task_id):
    task = UrlFetchTask.query.get(task_id)
    if not task:
        return jsonify({'success': False, 'message': '任务不存在'}), 404
    return jsonify({'success': True, 'task': task.to_dict()})


@url_fetch_bp.route('/api/url-fetch/tasks', methods=['POST'])
def create_task():
    data = request.get_json(silent=True) or {}
    raw_urls = data.get('urls') or ''  # 可能是字符串(每行一个)或数组
    depth = data.get('depth') or 'home'
    task_name = (data.get('task_name') or '').strip()

    if depth not in ('home', 'deep'):
        depth = 'home'

    # 解析 URL 列表
    if isinstance(raw_urls, str):
        url_lines = [u.strip() for u in raw_urls.splitlines() if u.strip()]
    elif isinstance(raw_urls, list):
        url_lines = [str(u).strip() for u in raw_urls if str(u).strip()]
    else:
        url_lines = []

    # 规范化 + 去重
    normalized = []
    seen = set()
    for u in url_lines:
        nu = normalize_url(u)
        if nu and nu not in seen:
            seen.add(nu)
            normalized.append(nu)

    if not normalized:
        return jsonify({'success': False, 'message': '请输入至少一个有效 URL'}), 400
    if len(normalized) > MAX_URLS_PER_TASK:
        return jsonify({
            'success': False,
            'message': f'单次最多 {MAX_URLS_PER_TASK} 个 URL,你输入了 {len(normalized)} 个',
        }), 400

    # 自动任务名:用第一个 URL 域名
    if not task_name:
        from urllib.parse import urlparse
        host = urlparse(normalized[0]).netloc
        task_name = f'{host}' + (f' 等 {len(normalized)} 站' if len(normalized) > 1 else '')

    op_id, op_name = _current_operator()

    task = UrlFetchTask(
        task_name=task_name[:200],
        urls=json.dumps(normalized),
        url_count=len(normalized),
        depth=depth,
        status='pending',
        operator_id=op_id,
        operator_name=op_name,
    )
    db.session.add(task)
    db.session.commit()

    # 启动后台线程
    app = current_app._get_current_object()
    thread = threading.Thread(
        target=_run_url_fetch_task,
        args=(app, task.id),
        daemon=True,
    )
    thread.start()

    return jsonify({'success': True, 'task': task.to_dict()})


@url_fetch_bp.route('/api/url-fetch/tasks/<int:task_id>/retry', methods=['POST'])
def retry_task(task_id):
    src = UrlFetchTask.query.get(task_id)
    if not src:
        return jsonify({'success': False, 'message': '任务不存在'}), 404

    op_id, op_name = _current_operator()
    new_task = UrlFetchTask(
        task_name=src.task_name + ' (重试)',
        urls=src.urls,
        url_count=src.url_count,
        depth=src.depth,
        status='pending',
        operator_id=op_id,
        operator_name=op_name,
    )
    db.session.add(new_task)
    db.session.commit()

    app = current_app._get_current_object()
    threading.Thread(target=_run_url_fetch_task, args=(app, new_task.id), daemon=True).start()

    return jsonify({'success': True, 'task': new_task.to_dict()})


@url_fetch_bp.route('/api/url-fetch/tasks/<int:task_id>', methods=['DELETE'])
def delete_task(task_id):
    task = UrlFetchTask.query.get(task_id)
    if not task:
        return jsonify({'success': False, 'message': '任务不存在'}), 404
    if task.status == 'running':
        return jsonify({'success': False, 'message': '任务进行中,无法删除'}), 400

    UrlFetchResult.query.filter_by(task_id=task_id).delete()
    db.session.delete(task)
    db.session.commit()
    return jsonify({'success': True})


# ════════════════════════════════════════════════════════════
# 结果列表
# ════════════════════════════════════════════════════════════
@url_fetch_bp.route('/api/url-fetch/tasks/<int:task_id>/results', methods=['GET'])
def list_results(task_id):
    task = UrlFetchTask.query.get(task_id)
    if not task:
        return jsonify({'success': False, 'message': '任务不存在'}), 404

    page = int(request.args.get('page', 1))
    size = int(request.args.get('size', 20))
    keyword = (request.args.get('keyword') or '').strip()
    filter_type = request.args.get('filter') or 'all'
    # 过滤选项: all / has_email / has_phone / has_website / imported / not_imported / failed / success

    q = UrlFetchResult.query.filter_by(task_id=task_id)

    if keyword:
        like = f'%{keyword}%'
        q = q.filter(db.or_(
            UrlFetchResult.company.like(like),
            UrlFetchResult.email.like(like),
            UrlFetchResult.source_url.like(like),
        ))

    if filter_type == 'has_email':
        q = q.filter(UrlFetchResult.email != None, UrlFetchResult.email != '')
    elif filter_type == 'has_phone':
        q = q.filter(UrlFetchResult.phone != None, UrlFetchResult.phone != '')
    elif filter_type == 'has_website':
        q = q.filter(UrlFetchResult.website != None, UrlFetchResult.website != '')
    elif filter_type == 'imported':
        q = q.filter(UrlFetchResult.imported_at != None)
    elif filter_type == 'not_imported':
        q = q.filter(UrlFetchResult.imported_at == None, UrlFetchResult.fetch_status == 'success')
    elif filter_type == 'failed':
        q = q.filter(UrlFetchResult.fetch_status == 'failed')
    elif filter_type == 'success':
        q = q.filter(UrlFetchResult.fetch_status == 'success')

    q = q.order_by(UrlFetchResult.id)
    total = q.count()
    items = q.offset((page - 1) * size).limit(size).all()

    # 统计
    all_in_task = UrlFetchResult.query.filter_by(task_id=task_id)
    stat_total = all_in_task.count()
    stat_success = all_in_task.filter_by(fetch_status='success').count()
    stat_failed = all_in_task.filter_by(fetch_status='failed').count()
    stat_email = all_in_task.filter(UrlFetchResult.email != None, UrlFetchResult.email != '').count()

    return jsonify({
        'success': True,
        'task': task.to_dict(),
        'total': total,
        'page': page,
        'size': size,
        'items': [r.to_dict() for r in items],
        'stats': {
            'total': stat_total,
            'success': stat_success,
            'failed': stat_failed,
            'has_email': stat_email,
        },
    })


# ════════════════════════════════════════════════════════════
# 导入到线索池(完全复用搜索页的批次写入逻辑)
# ════════════════════════════════════════════════════════════
@url_fetch_bp.route('/api/url-fetch/tasks/<int:task_id>/import', methods=['POST'])
def import_to_leads(task_id):
    task = UrlFetchTask.query.get(task_id)
    if not task:
        return jsonify({'success': False, 'message': '任务不存在'}), 404

    data = request.get_json(silent=True) or {}
    result_ids = data.get('result_ids') or []
    import_all = bool(data.get('all'))

    # 只导入 success 状态且未导入的
    q = UrlFetchResult.query.filter_by(
        task_id=task_id,
        fetch_status='success',
        imported_at=None,
    )
    if not import_all:
        if not result_ids:
            return jsonify({'success': False, 'message': '请选择要导入的客户'}), 400
        q = q.filter(UrlFetchResult.id.in_(result_ids))

    candidates = q.all()
    if not candidates:
        return jsonify({'success': False, 'message': '没有可导入的数据'}), 400

    op_id, op_name = _current_operator()
    batch_code = str(uuid.uuid4())

    # 邮箱去重
    emails_to_check = list({_normalize_email(c.email) for c in candidates if c.email})
    existing_emails = set()
    if emails_to_check:
        rows = db.session.execute(
            text("SELECT LOWER(email) FROM leads WHERE LOWER(email) IN :emails AND email IS NOT NULL AND email != ''"),
            {'emails': tuple(emails_to_check) if len(emails_to_check) > 1 else (emails_to_check[0],)}
        ).fetchall()
        existing_emails = {r[0] for r in rows}

    success_count = 0
    skip_count = 0
    detail_rows = []
    now = datetime.now()

    for idx, c in enumerate(candidates, start=1):
        email_lc = _normalize_email(c.email)
        if email_lc and email_lc in existing_emails:
            skip_count += 1
            detail_rows.append(_build_detail(idx, 'skipped', '邮箱已存在', c))
            continue

        lead = Lead(
            company=c.company or '',
            name=c.name or '',
            title=c.title or '',
            email=email_lc or None,
            phone=c.phone or '',
            whatsapp=c.whatsapp or '',
            website=c.website or c.source_url or '',
            country=c.country or '',
            city=c.city or '',
            address=c.address or '',
            import_batch=batch_code,
            source_type='url_fetch',
            status='new',
        )
        db.session.add(lead)
        db.session.flush()

        c.imported_at = now
        c.imported_lead_id = lead.id
        c.imported_batch_code = batch_code

        if email_lc:
            existing_emails.add(email_lc)

        success_count += 1
        detail_rows.append(_build_detail(idx, 'success', '', c))

    # 批次主记录
    batch_log = ImportBatch(
        batch_code=batch_code,
        source_type='url_fetch',
        total_count=len(candidates),
        success_count=success_count,
        skip_count=skip_count,
        file_name=f'URL 抓取: {task.task_name}',
        operator_id=op_id,
        operator_name=op_name,
    )
    db.session.add(batch_log)

    # 批次明细
    for d in detail_rows:
        db.session.execute(
            text("""
                INSERT INTO import_log_details
                (`batch_code`, `row_num`, `status`, `error_message`,
                 `company`, `name`, `nickname`, `fax`, `title`, `email`,
                 `phone`, `mobile`, `website`, `country`, `city`, `address`,
                 `industry`, `channel`, `tags`, `product`, `notes`)
                VALUES
                (:batch_code, :row_num, :status, :error_message,
                 :company, :name, '', '', :title, :email,
                 :phone, '', :website, :country, :city, :address,
                 '', 'url_fetch', '', '', :notes)
            """),
            d,
        )

    db.session.commit()

    return jsonify({
        'success': True,
        'batch_code': batch_code,
        'total': len(candidates),
        'imported': success_count,
        'skipped': skip_count,
    })


def _build_detail(row_num, status, error_msg, c):
    return {
        'batch_code': '',  # 由调用方设置
        'row_num': row_num,
        'status': status,
        'error_message': error_msg,
        'company': c.company or '',
        'name': c.name or '',
        'title': c.title or '',
        'email': c.email or '',
        'phone': c.phone or '',
        'website': c.website or c.source_url or '',
        'country': c.country or '',
        'city': c.city or '',
        'address': c.address or '',
        'notes': f"WhatsApp: {c.whatsapp}" if c.whatsapp else '',
    }


# ════════════════════════════════════════════════════════════
# 异步抓取执行
# ════════════════════════════════════════════════════════════
def _run_url_fetch_task(app, task_id):
    with app.app_context():
        task = UrlFetchTask.query.get(task_id)
        if not task:
            return

        try:
            task.status = 'running'
            task.started_at = datetime.now()
            db.session.commit()

            urls = json.loads(task.urls) if task.urls else []
            depth = task.depth or 'home'

            quota_exceeded = False

            for idx, url in enumerate(urls, start=1):
                if quota_exceeded:
                    break

                try:
                    # 1. 抓页面
                    fetch_result = fetch_url_with_depth(url, depth=depth)

                    # 2. 创建 result 行
                    sr = UrlFetchResult(
                        task_id=task_id,
                        source_url=url,
                        fetch_status=fetch_result['fetch_status'],
                        fetch_error=fetch_result.get('fetch_error'),
                        pages_fetched=fetch_result.get('pages_fetched', 0),
                    )

                    if fetch_result['fetch_status'] == 'success':
                        # 3. 调 Gemini 提取
                        try:
                            customer = extract_customer_from_webpage(
                                fetch_result['combined_text'],
                                source_url=url,
                            )
                            if customer:
                                sr.company = customer.get('company') or ''
                                sr.name = customer.get('name') or ''
                                sr.title = customer.get('title') or ''
                                sr.email = customer.get('email') or None
                                sr.phone = customer.get('phone') or ''
                                sr.whatsapp = customer.get('whatsapp') or ''
                                sr.website = customer.get('website') or url
                                sr.country = customer.get('country') or ''
                                sr.city = customer.get('city') or ''
                                sr.address = customer.get('address') or ''
                                # 真正抓到内容
                                t = UrlFetchTask.query.get(task_id)
                                if t:
                                    t.fetched_count = (t.fetched_count or 0) + 1
                            else:
                                # 提取后判定为非客户
                                sr.fetch_status = 'no_data'
                                sr.fetch_error = 'AI 判定非客户网站(可能是博客/新闻/聚合站)'
                        except GeminiQuotaExceededError as e:
                            sr.fetch_status = 'failed'
                            sr.fetch_error = 'Gemini 配额耗尽'
                            quota_exceeded = True
                            logger.error(f"[url_fetch] 任务 {task_id} 触发 Gemini 配额限制,终止")

                    db.session.add(sr)

                    # 更新已处理数
                    t = UrlFetchTask.query.get(task_id)
                    if t:
                        t.processed_url_count = idx
                    db.session.commit()

                except Exception as e:
                    logger.exception(f"[url_fetch] 处理 URL 失败: {url}")
                    db.session.rollback()
                    # 记一个失败行
                    try:
                        sr = UrlFetchResult(
                            task_id=task_id,
                            source_url=url,
                            fetch_status='failed',
                            fetch_error=f'处理异常: {str(e)[:200]}',
                        )
                        db.session.add(sr)
                        db.session.commit()
                    except Exception:
                        db.session.rollback()

            # 标记完成 - 根据实际成功率判定
            task = UrlFetchTask.query.get(task_id)
            if task:
                success_count = UrlFetchResult.query.filter_by(
                    task_id=task_id, fetch_status='success'
                ).count()
                no_data_count = UrlFetchResult.query.filter_by(
                    task_id=task_id, fetch_status='no_data'
                ).count()
                failed_count = UrlFetchResult.query.filter_by(
                    task_id=task_id, fetch_status='failed'
                ).count()
                total_count = UrlFetchResult.query.filter_by(task_id=task_id).count()

                if quota_exceeded:
                    task.status = 'failed'
                    task.error_code = 'quota_exceeded'
                    task.error_message = 'Gemini 配额耗尽,任务部分完成,请明日重试剩余 URL'
                elif total_count == 0:
                    task.status = 'failed'
                    task.error_code = 'no_data'
                    task.error_message = '未产生任何结果'
                elif failed_count == total_count:
                    # 全部因为网络问题失败
                    task.status = 'failed'
                    task.error_code = 'all_failed'
                    task.error_message = f'所有 {total_count} 个 URL 都抓取失败,可能网络问题或网站不可访问'
                elif success_count == 0 and no_data_count == total_count:
                    # 全部 no_data — 抓取成功了但 AI 判定无客户数据
                    task.status = 'completed'
                    task.error_message = f'所有 {total_count} 个 URL 都已抓取,但未发现客户信息(可能是 B2B 平台/新闻站等)'
                elif success_count < total_count:
                    # 部分成功
                    task.status = 'partial'
                    task.error_message = f'{success_count}/{total_count} 个 URL 抓取成功'
                else:
                    # 全部成功
                    task.status = 'completed'
                task.completed_at = datetime.now()
                db.session.commit()

        except Exception as e:
            logger.exception(f"[url_fetch] 任务 {task_id} 未预期异常")
            try:
                t = UrlFetchTask.query.get(task_id)
                if t:
                    t.status = 'failed'
                    t.error_code = 'unknown'
                    t.error_message = str(e)[:500]
                    t.completed_at = datetime.now()
                    db.session.commit()
            except Exception:
                pass


# ════════════════════════════════════════════════════════════
# 启动钩子(跟搜索页同样模式)
# ════════════════════════════════════════════════════════════
def cleanup_stale_url_fetch_tasks(app):
    with app.app_context():
        try:
            running = UrlFetchTask.query.filter_by(status='running').all()
            for t in running:
                t.status = 'failed'
                t.error_code = 'process_restart'
                t.error_message = '应用重启导致任务中断'
                t.completed_at = datetime.now()
            if running:
                db.session.commit()
                logger.info(f"[cleanup] 重置 {len(running)} 个残留 url_fetch 任务")
        except Exception as e:
            logger.exception(f"[cleanup] 清理 url_fetch 残留任务异常: {e}")

# -*- coding: utf-8 -*-
"""
关键词搜索 routes
"""
import json
import uuid
import logging
import threading
from datetime import datetime, timedelta
from flask import Blueprint, request, jsonify, render_template, session, current_app
from sqlalchemy import text, desc

from models import db, SearchTask, SearchResult, Lead, ImportBatch
from services.search_engine import execute_search, SearchProviderError
from services.lead_extractor import extract_customers

logger = logging.getLogger(__name__)

search_bp = Blueprint('search', __name__)


# ════════════════════════════════════════════════════════════
# 工具
# ════════════════════════════════════════════════════════════
def _current_operator():
    """从 session 取当前操作人"""
    user = session.get('user') or {}
    return user.get('id'), user.get('username') or user.get('name') or '未知'


def _normalize_email(email):
    return (email or '').strip().lower()


# ════════════════════════════════════════════════════════════
# 页面路由
# ════════════════════════════════════════════════════════════
# @search_bp.route('/task-import-search.html')
# def page_search_keyword():
#     return render_template('task-import-search.html')


# @search_bp.route('/task-import-search.html')
# def page_search_task_detail():
#     return render_template('task-import-search.html')

@search_bp.route('/task-import-search.html')
def page_search_keyword():
    return render_template('task-import-search.html')

@search_bp.route('/search-task-detail.html')
def page_search_task_detail():
    return render_template('search-task-detail.html')


# ════════════════════════════════════════════════════════════
# 任务 CRUD
# ════════════════════════════════════════════════════════════

@search_bp.route('/api/search/tasks', methods=['GET'])
def list_tasks():
    """搜索任务列表,支持分页"""
    page = int(request.args.get('page', 1))
    size = int(request.args.get('size', 20))

    q = SearchTask.query.order_by(desc(SearchTask.created_at))
    total = q.count()
    items = q.offset((page - 1) * size).limit(size).all()

    return jsonify({
        'success': True,
        'total': total,
        'page': page,
        'size': size,
        'items': [t.to_dict() for t in items],
    })


@search_bp.route('/api/search/tasks/<int:task_id>', methods=['GET'])
def get_task(task_id):
    task = SearchTask.query.get(task_id)
    if not task:
        return jsonify({'success': False, 'message': '任务不存在'}), 404
    return jsonify({'success': True, 'task': task.to_dict()})


@search_bp.route('/api/search/tasks', methods=['POST'])
def create_task():
    """创建搜索任务并立即异步执行"""
    data = request.get_json(silent=True) or {}
    keyword = (data.get('keyword') or '').strip()
    countries = data.get('countries') or []  # list of ISO codes
    max_results = int(data.get('max_results') or 50)
    task_name = (data.get('task_name') or '').strip() or keyword

    if not keyword:
        return jsonify({'success': False, 'message': '关键词必填'}), 400
    if max_results not in (10, 50, 100, 200):
        max_results = 10
    if not isinstance(countries, list):
        countries = []
    countries = [c for c in countries if isinstance(c, str)][:20]

    op_id, op_name = _current_operator()

    task = SearchTask(
        task_name=task_name[:200],
        keyword=keyword[:200],
        countries=json.dumps(countries) if countries else None,
        max_results=max_results,
        status='pending',
        operator_id=op_id,
        operator_name=op_name,
    )
    db.session.add(task)
    db.session.commit()

    # 启动后台线程执行
    app = current_app._get_current_object()
    thread = threading.Thread(
        target=_run_search_task,
        args=(app, task.id),
        daemon=True,
    )
    thread.start()

    return jsonify({'success': True, 'task': task.to_dict()})


@search_bp.route('/api/search/tasks/<int:task_id>/retry', methods=['POST'])
def retry_task(task_id):
    """用同样参数重新创建一个新任务"""
    src = SearchTask.query.get(task_id)
    if not src:
        return jsonify({'success': False, 'message': '任务不存在'}), 404

    op_id, op_name = _current_operator()
    new_task = SearchTask(
        task_name=src.task_name + ' (重试)',
        keyword=src.keyword,
        countries=src.countries,
        max_results=src.max_results,
        status='pending',
        operator_id=op_id,
        operator_name=op_name,
    )
    db.session.add(new_task)
    db.session.commit()

    app = current_app._get_current_object()
    threading.Thread(
        target=_run_search_task,
        args=(app, new_task.id),
        daemon=True,
    ).start()

    return jsonify({'success': True, 'task': new_task.to_dict()})


@search_bp.route('/api/search/tasks/<int:task_id>', methods=['DELETE'])
def delete_task(task_id):
    """删除任务和所有结果(慎用)"""
    task = SearchTask.query.get(task_id)
    if not task:
        return jsonify({'success': False, 'message': '任务不存在'}), 404
    if task.status == 'running':
        return jsonify({'success': False, 'message': '任务进行中,无法删除'}), 400

    SearchResult.query.filter_by(task_id=task_id).delete()
    db.session.delete(task)
    db.session.commit()
    return jsonify({'success': True})


# ════════════════════════════════════════════════════════════
# 结果列表
# ════════════════════════════════════════════════════════════
@search_bp.route('/api/search/tasks/<int:task_id>/results', methods=['GET'])
def list_results(task_id):
    """某个任务的搜索结果,支持筛选"""
    task = SearchTask.query.get(task_id)
    if not task:
        return jsonify({'success': False, 'message': '任务不存在'}), 404

    page = int(request.args.get('page', 1))
    size = int(request.args.get('size', 20))
    keyword = (request.args.get('keyword') or '').strip()
    filter_type = request.args.get('filter') or 'all'  # all/has_email/has_phone/has_website/imported/not_imported

    q = SearchResult.query.filter_by(task_id=task_id)

    if keyword:
        like = f'%{keyword}%'
        q = q.filter(db.or_(
            SearchResult.company.like(like),
            SearchResult.email.like(like),
            SearchResult.website.like(like),
        ))

    if filter_type == 'has_email':
        q = q.filter(SearchResult.email != None, SearchResult.email != '')
    elif filter_type == 'has_phone':
        q = q.filter(SearchResult.phone != None, SearchResult.phone != '')
    elif filter_type == 'has_website':
        q = q.filter(SearchResult.website != None, SearchResult.website != '')
    elif filter_type == 'imported':
        q = q.filter(SearchResult.imported_at != None)
    elif filter_type == 'not_imported':
        q = q.filter(SearchResult.imported_at == None)

    q = q.order_by(SearchResult.id)
    total = q.count()
    items = q.offset((page - 1) * size).limit(size).all()

    # 统计卡数据
    all_in_task = SearchResult.query.filter_by(task_id=task_id)
    stat_total = all_in_task.count()
    stat_email = all_in_task.filter(SearchResult.email != None, SearchResult.email != '').count()
    stat_phone = all_in_task.filter(SearchResult.phone != None, SearchResult.phone != '').count()
    stat_website = all_in_task.filter(SearchResult.website != None, SearchResult.website != '').count()

    return jsonify({
        'success': True,
        'task': task.to_dict(),
        'total': total,
        'page': page,
        'size': size,
        'items': [r.to_dict() for r in items],
        'stats': {
            'total': stat_total,
            'has_email': stat_email,
            'has_phone': stat_phone,
            'has_website': stat_website,
        },
    })


# ════════════════════════════════════════════════════════════
# 导入到线索池
# ════════════════════════════════════════════════════════════
@search_bp.route('/api/search/tasks/<int:task_id>/import', methods=['POST'])
def import_to_leads(task_id):
    """把选中的(或全部)搜索结果导入 leads 表。

    Body:
      { "result_ids": [1,2,3], "all": false }
      result_ids 为空且 all=true 时表示导入所有未导入的
    """
    task = SearchTask.query.get(task_id)
    if not task:
        return jsonify({'success': False, 'message': '任务不存在'}), 404

    data = request.get_json(silent=True) or {}
    result_ids = data.get('result_ids') or []
    import_all = bool(data.get('all'))

    # 锁定要导入的搜索结果
    q = SearchResult.query.filter_by(task_id=task_id, imported_at=None)
    if not import_all:
        if not result_ids:
            return jsonify({'success': False, 'message': '请选择要导入的客户'}), 400
        q = q.filter(SearchResult.id.in_(result_ids))

    candidates = q.all()
    if not candidates:
        return jsonify({'success': False, 'message': '没有可导入的数据(可能已全部导入)'}), 400

    op_id, op_name = _current_operator()
    batch_code = str(uuid.uuid4())

    # ─── 邮箱去重: 一次性查 leads 表中所有相关邮箱 ───
    emails_to_check = list({_normalize_email(c.email) for c in candidates if c.email})
    existing_emails = set()
    if emails_to_check:
        # 用 LOWER() 比对忽略大小写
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
        # 空邮箱直接导入,有邮箱才查重
        if email_lc and email_lc in existing_emails:
            skip_count += 1
            detail_rows.append({
                'row_num': idx,
                'status': 'skipped',
                'error_message': '邮箱已存在',
                'company': c.company or '',
                'email': c.email or '',
                'phone': c.phone or '',
                'website': c.website or '',
                'country': c.country or '',
                'city': c.city or '',
                'name': c.name or '',
                'title': c.title or '',
                'address': c.address or '',
                'whatsapp': c.whatsapp or '',
            })
            continue

        # 写入 leads
        lead = Lead(
            company=c.company or '',
            name=c.name or '',
            title=c.title or '',
            email=email_lc or None,
            phone=c.phone or '',
            whatsapp=c.whatsapp or '',
            website=c.website or '',
            country=c.country or '',
            city=c.city or '',
            address=c.address or '',
            import_batch=batch_code,
            source_type='search',
            status='new',
        )
        db.session.add(lead)
        db.session.flush()  # 拿到 lead.id

        # 标记搜索结果已导入
        c.imported_at = now
        c.imported_lead_id = lead.id
        c.imported_batch_code = batch_code

        # 同邮箱在本批内也要查重(防止两条搜索结果邮箱一样)
        if email_lc:
            existing_emails.add(email_lc)

        success_count += 1
        detail_rows.append({
            'row_num': idx,
            'status': 'success',
            'error_message': '',
            'company': c.company or '',
            'email': c.email or '',
            'phone': c.phone or '',
            'website': c.website or '',
            'country': c.country or '',
            'city': c.city or '',
            'name': c.name or '',
            'title': c.title or '',
            'address': c.address or '',
            'whatsapp': c.whatsapp or '',
        })

    # ─── 写入 import_batches 主记录 ───
    batch_log = ImportBatch(
        batch_code=batch_code,
        source_type='search',
        total_count=len(candidates),
        success_count=success_count,
        skip_count=skip_count,
        file_name=f'搜索任务: {task.task_name}',
        operator_id=op_id,
        operator_name=op_name,
    )
    db.session.add(batch_log)

    # ─── 写入 import_log_details(逐行明细) ───
    # 复用 Excel 导入同样的 SQL 模板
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
                 '', 'search', '', '', :notes)
            """),
            {
                'batch_code': batch_code,
                'row_num': d['row_num'],
                'status': d['status'],
                'error_message': d['error_message'],
                'company': d['company'],
                'name': d['name'],
                'title': d['title'],
                'email': d['email'],
                'phone': d['phone'],
                'website': d['website'],
                'country': d['country'],
                'city': d['city'],
                'address': d['address'],
                'notes': f"WhatsApp: {d['whatsapp']}" if d['whatsapp'] else '',
            }
        )

    db.session.commit()

    return jsonify({
        'success': True,
        'batch_code': batch_code,
        'total': len(candidates),
        'imported': success_count,
        'skipped': skip_count,
    })


# ════════════════════════════════════════════════════════════
# 异步搜索执行 (后台线程)
# ════════════════════════════════════════════════════════════
def _run_search_task(app, task_id):
    """后台线程入口:执行真实搜索"""
    with app.app_context():
        task = SearchTask.query.get(task_id)
        if not task:
            return

        try:
            task.status = 'running'
            task.started_at = datetime.now()
            db.session.commit()

            countries = []
            if task.countries:
                try:
                    countries = json.loads(task.countries)
                except Exception:
                    countries = []

            # ─── 1. 调用搜索引擎 ───
            try:
                search_items, provider = execute_search(
                    keyword=task.keyword,
                    countries=countries,
                    max_results=task.max_results,
                )
                task.provider = provider
                db.session.commit()
            except SearchProviderError as e:
                task.status = 'failed'
                task.error_code = e.code
                task.error_message = e.message
                task.completed_at = datetime.now()
                db.session.commit()
                logger.error(f"[search_task {task_id}] 搜索失败: {e.code} - {e.message}")
                return
            except Exception as e:
                task.status = 'failed'
                task.error_code = 'unknown'
                task.error_message = str(e)[:500]
                task.completed_at = datetime.now()
                db.session.commit()
                logger.exception(f"[search_task {task_id}] 搜索异常")
                return

            if not search_items:
                task.status = 'failed'
                task.error_code = 'no_results'
                task.error_message = '该关键词未匹配到任何搜索结果'
                task.completed_at = datetime.now()
                db.session.commit()
                return

            # ─── 2. 用 Gemini 提取结构化数据 ───
            # on_each 回调:每完成一条就更新进度并入库
            def on_each(customer, completed, total):
                if customer:
                    try:
                        sr = SearchResult(
                            task_id=task_id,
                            company=customer.get('company') or '',
                            name=customer.get('name') or '',
                            title=customer.get('title') or '',
                            email=customer.get('email') or None,
                            phone=customer.get('phone') or '',
                            whatsapp=customer.get('whatsapp') or '',
                            website=customer.get('website') or '',
                            country=customer.get('country') or '',
                            city=customer.get('city') or '',
                            address=customer.get('address') or '',
                            source_url=customer.get('source_url') or '',
                            source_snippet=customer.get('source_snippet') or '',
                        )
                        db.session.add(sr)
                        # 每条都 commit,前端轮询能看到实时进度
                        # 注意:多线程下需要刷新 task 引用
                        t = SearchTask.query.get(task_id)
                        if t:
                            t.fetched_count = (t.fetched_count or 0) + 1
                        db.session.commit()
                    except Exception as e:
                        logger.error(f"[search_task {task_id}] 写入结果失败: {e}")
                        db.session.rollback()

            try:
                extract_customers(search_items, on_each=on_each, max_workers=3)
            except RuntimeError as e:
                # Gemini 配置错误等
                task.status = 'failed'
                task.error_code = 'config_missing'
                task.error_message = str(e)[:500]
                task.completed_at = datetime.now()
                db.session.commit()
                return

            # ─── 3. 标记完成 ───
            task = SearchTask.query.get(task_id)  # 重新查避免 stale
            if task:
                task.status = 'completed'
                task.completed_at = datetime.now()
                db.session.commit()
            logger.info(f"[search_task {task_id}] 完成,fetched={task.fetched_count if task else '?'}")

        except Exception as e:
            logger.exception(f"[search_task {task_id}] 未预期异常")
            try:
                t = SearchTask.query.get(task_id)
                if t:
                    t.status = 'failed'
                    t.error_code = 'unknown'
                    t.error_message = str(e)[:500]
                    t.completed_at = datetime.now()
                    db.session.commit()
            except Exception:
                pass


# ════════════════════════════════════════════════════════════
# 启动钩子: 残留 running 任务标记 failed
# ════════════════════════════════════════════════════════════
def cleanup_stale_tasks(app):
    """应用启动时调用:把所有 running 状态的任务标记为 failed
    因为进程重启会丢失 threading,这些任务实际上已经死了。

    另外把超过 30 分钟还在 running 的任务也标记 failed (30 分钟超时兜底)。
    """
    with app.app_context():
        try:
            # 1. 启动时所有 running 直接标记失败
            running = SearchTask.query.filter_by(status='running').all()
            for t in running:
                t.status = 'failed'
                t.error_code = 'process_restart'
                t.error_message = '应用重启导致任务中断'
                t.completed_at = datetime.now()
            if running:
                db.session.commit()
                logger.info(f"[cleanup] 重置 {len(running)} 个残留 running 任务")
        except Exception as e:
            logger.exception(f"[cleanup] 清理残留任务异常: {e}")


def check_timeout_tasks(app):
    """周期性检查:超过 30 分钟还在 running 的任务标记失败
    可以挂在 cron 或单独的守护线程上,本次先提供函数。
    """
    with app.app_context():
        cutoff = datetime.now() - timedelta(minutes=30)
        try:
            stale = SearchTask.query.filter(
                SearchTask.status == 'running',
                SearchTask.started_at < cutoff,
            ).all()
            for t in stale:
                t.status = 'failed'
                t.error_code = 'timeout'
                t.error_message = '任务超过 30 分钟未完成'
                t.completed_at = datetime.now()
            if stale:
                db.session.commit()
        except Exception as e:
            logger.exception(f"[timeout_check] 异常: {e}")

@search_bp.route('/api/search/tasks/<int:task_id>/no-email-urls', methods=['GET'])
def get_no_email_urls(task_id):
    """获取搜索任务里无邮箱客户的官网 URL 列表"""
    from models import SearchTask, SearchResult
    from sqlalchemy import or_

    try:
        task = SearchTask.query.get(task_id)
        if not task:
            return jsonify({'success': False, 'message': '搜索任务不存在'}), 404

        rows = SearchResult.query.filter(
            SearchResult.task_id == task_id,
            or_(SearchResult.email == None, SearchResult.email == ''),
            SearchResult.source_url != None,
            SearchResult.source_url != ''
        ).all()

        urls = []
        for r in rows:
            url = (r.source_url or '').strip()
            if url and url not in urls:
                urls.append(url)

        return jsonify({
            'success': True,
            'urls': urls,
            'count': len(urls),
            'search_task_name': task.task_name,
        })
    except Exception as e:
        import traceback
        traceback.print_exc()
        return jsonify({'success': False, 'message': str(e)}), 500
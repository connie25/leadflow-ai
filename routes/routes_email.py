from flask import Blueprint, request, jsonify
from models import db,EmailQueue,EmailTracking
from datetime import datetime
import pandas as pd
import os
import smtplib
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
import hmac, hashlib, base64, urllib.parse, urllib.request, uuid
from datetime import timezone
import json
from dotenv import load_dotenv, find_dotenv
from email.utils import formataddr
import re
import uuid
from flask import redirect
from datetime import timedelta
import time
from .utils import _current_operator,auto_update_contact_status_to_contacted


load_dotenv(find_dotenv())

email_bp = Blueprint('email', __name__)


def get_email_config():
    rows = db.session.execute(db.text(
        "SELECT config_key, config_value FROM email_service_configs WHERE service_id=1"
    )).fetchall()
    if not rows:
        return None
    cfg = {row[0]: row[1] for row in rows}
    cfg['access_key_id'] = os.environ.get('ALIYUN_ACCESS_KEY_ID', cfg.get('access_key_id', ''))
    cfg['access_key_secret'] = os.environ.get('ALIYUN_ACCESS_KEY_SECRET', cfg.get('access_key_secret', ''))
    cfg['smtp_password'] = os.environ.get('SMTP_PASSWORD', '')
    return cfg

def replace_placeholder(text, ctx):
    """
    替换占位符。ctx 是 dict，支持任意 key。
    text 中的 {{key}} 会被替换为 ctx[key]，缺失字段替换为空字符串。
    
    向后兼容：如果传进来是字符串，按旧逻辑当 nickname 处理。
    """
    if not text:
        return ''
    if isinstance(ctx, str):
        ctx = {'nickname': ctx}
    if not ctx:
        return text
    for key, value in ctx.items():
        text = text.replace('{{' + key + '}}', str(value or ''))
    return text


@email_bp.route('/api/email/parse-excel', methods=['POST'])
def parse_excel():
    """解析Excel获取收件人列表"""
    if 'file' not in request.files:
        return jsonify({'success': False, 'message': '没有上传文件'})
    
    file = request.files['file']
    if not file.filename:
        return jsonify({'success': False, 'message': '文件名为空'})
    
    try:
        # 读取Excel
        df = pd.read_excel(file)
        
        # 必须有email列
        email_col = None
        for col in df.columns:
            if col.lower() in ['email', 'e-mail', '邮箱', '电子邮件']:
                email_col = col
                break
        
        if not email_col:
            return jsonify({'success': False, 'message': '未找到email列，请确保Excel中有email列'})
        
        # 提取数据
        result = []
        for _, row in df.iterrows():
            email = str(row[email_col]).strip() if pd.notna(row[email_col]) else ''
            if not email or '@' not in email:
                continue
            
            item = {'email': email}
            
            # 可选列
            for col in df.columns:
                col_lower = col.lower()
                if col_lower in ['nickname', '昵称', '称呼']:
                    item['nickname'] = str(row[col]).strip() if pd.notna(row[col]) else ''
                elif col_lower in ['name', '姓名', '名字']:
                    item['name'] = str(row[col]).strip() if pd.notna(row[col]) else ''
                elif col_lower in ['company', '公司', '公司名称']:
                    item['company'] = str(row[col]).strip() if pd.notna(row[col]) else ''
                elif col_lower in ['country', '国家', '所在国家']:                    # 新增
                    item['country'] = str(row[col]).strip() if pd.notna(row[col]) else ''
                elif col_lower in ['product', '产品', '采购产品', '需求产品']:          # 新增
                    item['product'] = str(row[col]).strip() if pd.notna(row[col]) else ''
            
            result.append(item)
        
        return jsonify({
            'success': True,
            'data': result,
            'count': len(result)
        })
        
    except Exception as e:
        return jsonify({'success': False, 'message': f'解析失败: {str(e)}'})


@email_bp.route('/api/email/send', methods=['POST','PUT'])
def send_single():
    """发送单封邮件"""

    req_data = request.get_json()
    cfg = get_email_config()
    sender = req_data.get('sender') or (cfg.get('from_alias', '') if cfg else '')
    subject = req_data.get('subject', '')
    body = req_data.get('body', '')
    recipient = req_data.get('recipient', {})
    schedule_time_str = req_data.get('schedule_time')
    
    email = recipient.get('email', '')
    nickname = recipient.get('nickname', '')
    cc = recipient.get('cc', '')
    sender_name = cfg.get('from_alias', '') if cfg else ''
    template_id = req_data.get('template_id')

    
    if not sender or not subject or not body or not email:
        return jsonify({'success': False, 'message': '缺少必填参数'})
    
    # 替换占位符
    ctx = {
        'nickname': nickname,
        'name':     recipient.get('name', ''),
        'company':  recipient.get('company', ''),
        'country':  recipient.get('country', ''),
        'product':  recipient.get('product', ''),
    }
    final_subject = replace_placeholder(subject, ctx)
    final_body = replace_placeholder(body, ctx)
    
    # 解析定时时间
    schedule_time = None
    if schedule_time_str:
        try:
            schedule_time = datetime.fromisoformat(schedule_time_str)
        except:
            pass
    
    # 如果是定时发送，加入队列
    if schedule_time and schedule_time > datetime.now():
        _op_id, _op_name = _current_operator()
        queue_item = EmailQueue(
            sender=sender,
            recipient=email,
            cc=cc,
            subject=final_subject,
            body=final_body,
            nickname=nickname,
            schedule_time=schedule_time,
            sender_name=sender_name,
            template_id=int(template_id) if template_id else None,
            status='pending',operator_id=_op_id,
            operator_name=_op_name
            
        )
        db.session.add(queue_item)
        db.session.commit()
        
        return jsonify({
            'success': True,
            'message': '已加入定时发送队列',
            'scheduled': True,
            'queue_id': queue_item.id
        })
    tracking_id = generate_tracking_id()
    final_body = replace_links_with_tracking(final_body, tracking_id)

    success, error = send_email_smtp(sender, email, final_subject, final_body, cc)

    follow_up_days = get_follow_up_days()
    follow_up_date = datetime.now().date() + timedelta(days=follow_up_days)

    _op_id, _op_name = _current_operator()
    queue_item = EmailQueue(
        follow_up_date=follow_up_date if success else None,
        follow_up_done=False,
        sender=sender,
        recipient=email,
        cc=cc,
        subject=final_subject,
        body=final_body,
        nickname=nickname,
        status='sent' if success else 'failed',
        error_msg=error,
        # EmailQueue里加
        sender_name=sender_name,
        tracking_id=tracking_id,
        template_id=int(template_id) if template_id else None,
        sent_at=datetime.utcnow() if success else None,
        operator_id=_op_id,
        operator_name=_op_name
    )
    db.session.add(queue_item)
    db.session.commit()

    if success:
        print(f'[AUTO_STATUS] 触发: email={email}')
        auto_update_contact_status_to_contacted(email)
        db.session.commit()   # ← 加这行,把 status 改动持久化
        return jsonify({'success': True, 'message': '发送成功'})
    else:
        return jsonify({'success': False, 'message': error})


@email_bp.route('/api/email/send-batch', methods=['POST'])
def send_batch():
    """批量发送邮件"""
    data = request.get_json()
    cfg = get_email_config()
    
    sender = data.get('sender', '')
    subject = data.get('subject', '')
    body = data.get('body', '')
    batch_name = data.get('batch_name', '')
    recipients = data.get('recipients', [])
    schedule_time_str = data.get('schedule_time')
    sender_name = cfg.get('from_alias', '') if cfg else ''
    template_id = data.get('template_id')

    
    if not sender or not subject or not body or not recipients:
        return jsonify({'success': False, 'message': '缺少必填参数'})
    
    # 解析定时时间
    schedule_time = None
    if schedule_time_str:
        try:
            schedule_time = datetime.fromisoformat(schedule_time_str)
        except:
            pass
    
    # 生成批次ID
    batch_id = int(datetime.now().timestamp())
    
    # 是否立即发送
    immediate = not schedule_time or schedule_time <= datetime.now()
    
    sent_count = 0
    failed_count = 0
    
    for r in recipients:
        email = r.get('email', '')
        nickname = r.get('nickname', r.get('name', ''))
        
        if not email:
            continue
        
        # 构造完整占位符 ctx,前端传什么就用什么
        ctx = {
            'nickname': nickname,
            'name':     r.get('name', ''),
            'company':  r.get('company', ''),
            'country':  r.get('country', ''),
            'product':  r.get('product', ''),
        }
        print('[send_batch] ctx:', ctx)  # ← 加这行
    
        final_subject = replace_placeholder(subject, ctx)
        final_body = replace_placeholder(body, ctx)
        
        print('[send_batch] subject 模板:', subject)  # ← 加这行
        print('[send_batch] subject 替换后:', final_subject)  # ← 加这行
        
        # final_subject = replace_placeholder(subject, ctx)
        # final_body = replace_placeholder(body, ctx)
            
        if immediate:
            # 立即发送
            success, error = send_email_smtp(sender, email, final_subject, final_body)

            follow_up_days = get_follow_up_days()
            follow_up_date = datetime.now().date() + timedelta(days=follow_up_days)

            _op_id, _op_name = _current_operator()
            queue_item = EmailQueue(
                # ... 其他字段
                follow_up_date=follow_up_date if success else None,
                follow_up_done=False,
                sender=sender,
                recipient=email,
                subject=final_subject,
                body=final_body,
                nickname=nickname,
                batch_name=batch_name,
                batch_id=batch_id,
                status='sent' if success else 'failed',
                error_msg=error,
                # EmailQueue里加
                sender_name=sender_name,
                template_id=int(template_id) if template_id else None,
                sent_at=datetime.utcnow() if success else None,
                operator_id=_op_id,
                operator_name=_op_name
            )
            db.session.add(queue_item)
            
            if success:
                sent_count += 1
                print(f'[AUTO_STATUS] 触发: email={email}')
                auto_update_contact_status_to_contacted(email)
            else:
                failed_count += 1
        else:
            # 定时发送
            _op_id, _op_name = _current_operator()
            queue_item = EmailQueue(
                sender=sender,
                recipient=email,
                subject=final_subject,
                body=final_body,
                nickname=nickname,
                batch_name=batch_name,
                batch_id=batch_id,
                schedule_time=schedule_time,
                sender_name=sender_name,
                template_id=int(template_id) if template_id else None,
                status='pending',operator_id=_op_id,
                operator_name=_op_name

            )
            db.session.add(queue_item)
            sent_count += 1
    
    db.session.commit()
    
    if immediate:
        return jsonify({
            'success': True,
            'message': f'批量发送完成，成功 {sent_count} 封，失败 {failed_count} 封',
            'count': sent_count,
            'failed': failed_count
        })
    else:
        return jsonify({
            'success': True,
            'message': f'已加入定时发送队列，共 {sent_count} 封',
            'count': sent_count,
            'scheduled': True
        })


@email_bp.route('/api/email/queue', methods=['GET'])
def get_queue():
    """获取邮件队列"""
    status = request.args.get('status', 'pending')
    page = request.args.get('page', 1, type=int)
    page_size = request.args.get('page_size', 50, type=int)
    
    query = EmailQueue.query
    
    if status == 'pending':
        query = query.filter(EmailQueue.status == 'pending')
    elif status == 'sent':
        query = query.filter(EmailQueue.status == 'sent')
    elif status == 'failed':
        query = query.filter(EmailQueue.status == 'failed')
    # 'all' 不加筛选
    
    total = query.count()
    items = query.order_by(EmailQueue.created_at.desc()).offset((page - 1) * page_size).limit(page_size).all()
    
    return jsonify({
        'success': True,
        'data': [item.to_dict() for item in items],
        'total': total,
        'page': page,
        'page_size': page_size
    })


@email_bp.route('/api/email/queue/<int:queue_id>/cancel', methods=['POST'])
def cancel_scheduled(queue_id):
    """取消定时任务"""
    item = EmailQueue.query.get(queue_id)
    
    if not item:
        return jsonify({'success': False, 'message': '任务不存在'})
    
    if item.status != 'pending':
        return jsonify({'success': False, 'message': '只能取消待发送的任务'})
    
    db.session.delete(item)
    db.session.commit()
    
    return jsonify({'success': True, 'message': '已取消'})


@email_bp.route('/api/email/templates', methods=['GET'])
def get_templates():
    """获取邮件模板列表"""
    try:
        rows = db.session.execute(db.text(
            "SELECT id, name, subject, body FROM email_templates ORDER BY id DESC"
        )).fetchall()
        templates = [{'id': r[0], 'name': r[1], 'subject': r[2], 'body': r[3]} for r in rows]
        return jsonify({'success': True, 'data': templates})
    except Exception as e:
        return jsonify({'success': False, 'message': str(e)})


@email_bp.route('/api/email/senders', methods=['GET'])
def get_senders():
    try:
        email_row = db.session.execute(db.text(
            "SELECT config_value FROM email_service_configs WHERE service_id='1' AND is_valid='Y' AND config_key='from_address'"
        )).fetchone()
        alias_row = db.session.execute(db.text(
            "SELECT config_value FROM email_service_configs WHERE service_id='1' AND is_valid='Y' AND config_key='from_alias'"
        )).fetchone()
        
        email = email_row[0] if email_row else ''
        alias = alias_row[0] if alias_row else ''
        
        return jsonify({'success': True, 'data': [{'email': email, 'name': alias}]})
    except Exception as e:
        return jsonify({'success': False, 'message': str(e)})

@email_bp.route('/api/email/history', methods=['GET'])
def get_history():
    """获取发送历史"""
    page = request.args.get('page', 1, type=int)
    page_size = request.args.get('page_size', 20, type=int)
    search = request.args.get('search', '')
    status = request.args.get('status', '')
    source = request.args.get('source', '')  # single 或 batch
    
    query = EmailQueue.query
    clicked = request.args.get('clicked', '')
    if clicked == 'clicked':
        clicked_ids = db.session.execute(db.text("""
            SELECT DISTINCT q.id FROM email_queue q
            INNER JOIN email_tracking t ON t.tracking_id COLLATE utf8mb4_unicode_ci = q.tracking_id COLLATE utf8mb4_unicode_ci
        """)).fetchall()
        ids = [r[0] for r in clicked_ids]
        if ids:
            query = query.filter(EmailQueue.id.in_(ids))
        else:
            query = query.filter(db.text('1=0'))
    elif clicked == 'not_clicked':
        clicked_ids = db.session.execute(db.text("""
            SELECT DISTINCT q.id FROM email_queue q
            INNER JOIN email_tracking t ON t.tracking_id COLLATE utf8mb4_unicode_ci = q.tracking_id COLLATE utf8mb4_unicode_ci
        """)).fetchall()
        ids = [r[0] for r in clicked_ids]
        if ids:
            query = query.filter(~EmailQueue.id.in_(ids))
    
    # 状态筛选
    if status:
        query = query.filter(EmailQueue.status == status)
    
    # 来源筛选
    if source == 'single':
        query = query.filter(db.or_(EmailQueue.batch_name == None, EmailQueue.batch_name == ''))
    elif source == 'batch':
        query = query.filter(EmailQueue.batch_name != None, EmailQueue.batch_name != '')
    
    template_id = request.args.get('template_id', '')
    if template_id:
        query = query.filter(EmailQueue.template_id == template_id)

    # 搜索
    if search:
        query = query.filter(
            db.or_(
                EmailQueue.recipient.ilike(f'%{search}%'),
                EmailQueue.subject.ilike(f'%{search}%'),
                EmailQueue.nickname.ilike(f'%{search}%'),
                EmailQueue.batch_name.ilike(f'%{search}%')
            )
        )
    
    total = query.count()
    # 查所有 tracking_id 对应的点击数
    items = query.order_by(EmailQueue.created_at.desc()).offset((page - 1) * page_size).limit(page_size).all()

    # 批量查点击数
    tracking_ids = [i.tracking_id for i in items if i.tracking_id]
    click_counts = {}
    if tracking_ids:
        rows = db.session.execute(db.text("""
            SELECT tracking_id, COUNT(*) as cnt 
            FROM email_tracking 
            WHERE event_type='click' AND tracking_id IN :ids
            GROUP BY tracking_id
        """).bindparams(db.bindparam('ids', expanding=True)), {'ids': tracking_ids}).fetchall()
        click_counts = {r[0]: r[1] for r in rows}

    data = []
    for item in items:
        d = item.to_dict()
        d['click_count'] = click_counts.get(item.tracking_id, 0) if item.tracking_id else 0
        data.append(d)
    
    # 统计
    stats = {
        'total': EmailQueue.query.count(),
        'sent': EmailQueue.query.filter(EmailQueue.status == 'sent').count(),
        'failed': EmailQueue.query.filter(EmailQueue.status == 'failed').count(),
        'pending': EmailQueue.query.filter(EmailQueue.status == 'pending').count()
    }

    return jsonify({
    'success': True,
    'data': data,  # 改这里
    'total': total,
    'page': page,
    'page_size': page_size,
    'stats': stats
})
    


@email_bp.route('/api/email/history/<int:email_id>', methods=['GET'])
def get_history_detail(email_id):
    """获取邮件详情"""
    item = EmailQueue.query.get(email_id)
    if not item:
        return jsonify({'success': False, 'message': '记录不存在'})
    
    data = item.to_dict()
    
    # 查点击记录
    clicks = []
    if item.tracking_id:
        rows = db.session.execute(db.text("""
            SELECT event_type, target_url, ip_address, event_time 
            FROM email_tracking 
            WHERE tracking_id=:tid 
            ORDER BY event_time DESC
        """), {'tid': item.tracking_id}).fetchall()
        clicks = [{
            'event_type': r[0],
            'target_url': r[1],
            'ip_address': r[2],
            'event_time': r[3].strftime('%Y-%m-%d %H:%M:%S') if r[3] else ''
        } for r in rows]
    
    data['clicks'] = clicks
    data['click_count'] = len(clicks)
    
    return jsonify({'success': True, 'data': data})


@email_bp.route('/api/email/history/<int:email_id>/resend', methods=['POST'])
def resend_email(email_id):
    """重新发送失败的邮件"""
    item = EmailQueue.query.get(email_id)
    if not item:
        return jsonify({'success': False, 'message': '记录不存在'})
    if item.status != 'failed':
        return jsonify({'success': False, 'message': '只能重发失败的邮件'})

    # 重新发送
    success, error = send_email_smtp(item.sender, item.recipient, item.subject, item.body, item.cc)

    # 创建新记录（而不是修改旧记录）
    new_item = EmailQueue(
        sender=item.sender,
        recipient=item.recipient,
        cc=item.cc,
        subject=item.subject,
        body=item.body,
        nickname=item.nickname,
        sender_name=item.sender_name,
        template_id=item.template_id,
        tracking_id=item.tracking_id,
        batch_name=item.batch_name,
        batch_id=item.batch_id,
        status='sent' if success else 'failed',
        error_msg=error,
        sent_at=datetime.utcnow() if success else None,
        follow_up_date=(datetime.now().date() + timedelta(days=get_follow_up_days())) if success else None,
    )
    db.session.add(new_item)
    db.session.commit()

    if success:
        return jsonify({'success': True, 'message': '重新发送成功'})
    else:
        return jsonify({'success': False, 'message': f'重新发送失败: {error}'})
    
def send_email_smtp(sender, recipient, subject, body, cc=None):

    t0 = time.time()
    try:
        cfg = get_email_config() 
        print(f"DEBUG get_config: {time.time()-t0:.2f}s")
        if not cfg:
            return False, '未找到有效的邮件配置'

        smtp_host = 'smtpdm.aliyun.com'
        smtp_port = 465
        
        msg = MIMEMultipart()
        msg['From'] = formataddr((cfg['from_alias'], sender))
        msg['To'] = recipient
        msg['Subject'] = subject
        reply_to = cfg.get('MAIL_REPLY', '')
        if reply_to:
            msg['Reply-To'] = reply_to
        if cc:
            msg['Cc'] = cc
        
        body_type = 'html' if body.strip().startswith('<') else 'plain'
        msg.attach(MIMEText(body, body_type, 'utf-8'))
        

        t1 = time.time()
        with smtplib.SMTP_SSL(smtp_host, smtp_port) as server:
            print(f"DEBUG connect: {time.time()-t1:.2f}s")
            pwd = cfg['smtp_password']

            t2 = time.time()
            server.login(sender, pwd)
            print(f"DEBUG login: {time.time()-t2:.2f}s")
            recipients = [recipient]
            if cc:
                recipients.extend([c.strip() for c in cc.split(',')])
            t3 = time.time()
            result = server.sendmail(sender, recipients, msg.as_string())
            print(f"DEBUG send: {time.time()-t3:.2f}s")
            return True, None
        
        return True, None
    except Exception as e:
        return False, str(e)
    
def generate_tracking_id():
    return uuid.uuid4().hex[:16]

def replace_links_with_tracking(body, tracking_id, base_url='https://www.mymailbot.top'):
    """把正文里的URL替换成追踪链接"""
    url_pattern = r'(https?://[^\s<>"]+)'
    def replacer(match):
        original_url = match.group(1)
        # 跳过已经是追踪链接的
        if base_url in original_url:
            return original_url
        encoded = urllib.parse.quote(original_url, safe='')
        return f'{base_url}/track/click/{tracking_id}?url={encoded}'
    return re.sub(url_pattern, replacer, body)

@email_bp.route('/track/click/<tracking_id>')
def track_click(tracking_id):
    target_url = request.args.get('url', '')
    try:
        tracking = EmailTracking(
            tracking_id=tracking_id,
            event_type='click',
            target_url=target_url,
            ip_address=request.remote_addr,
            user_agent=request.headers.get('User-Agent', '')[:500]
        )
        db.session.add(tracking)
        db.session.commit()
    except Exception as e:
        print(f"track_click error: {e}")
    
    if target_url:
        return redirect(target_url)
    return '', 204

def get_follow_up_days():
    """从配置获取跟进天数"""
    try:
        row = db.session.execute(db.text(
            "SELECT config_value FROM system_configs where config_key = 'follow_up_dates'"
        )).fetchone()
        return int(row[0]) if row and row[0] else 3
    except:
        return 3
    
@email_bp.route('/api/email/follow-up', methods=['GET'])
def get_follow_ups():
    """获取待跟进邮件列表"""
    try:
        today = datetime.now().date()
        items = EmailQueue.query.filter(
            EmailQueue.follow_up_date <= today,
            # EmailQueue.follow_up_date != None,
            EmailQueue.follow_up_done == False,
            EmailQueue.status == 'sent'
        ).order_by(EmailQueue.follow_up_date.asc()).all()
        
        return jsonify({
            'success': True,
            'data': [item.to_dict() for item in items],
            'total': len(items)
        })
    except Exception as e:
        return jsonify({'success': False, 'message': str(e)})


@email_bp.route('/api/email/follow-up/<int:email_id>/done', methods=['POST'])
def mark_follow_up_done(email_id):
    """标记跟进已完成"""
    item = EmailQueue.query.get(email_id)
    if not item:
        return jsonify({'success': False, 'message': '记录不存在'})
    item.follow_up_done = True
    db.session.commit()
    return jsonify({'success': True})

@email_bp.route('/api/email/feedback-stats', methods=['GET'])
def feedback_stats():
    try:
        # 总发送数
        total_sent = db.session.execute(db.text(
            "SELECT COUNT(*) FROM email_queue WHERE status='sent'"
        )).scalar() or 0
        
        # 总点击数（不重复邮件数）
        total_clicked = db.session.execute(db.text("""
            SELECT COUNT(DISTINCT q.id) FROM email_queue q
            INNER JOIN email_tracking t ON t.tracking_id COLLATE utf8mb4_unicode_ci = q.tracking_id COLLATE utf8mb4_unicode_ci
        """)).scalar() or 0
        
        # 总点击次数（所有click事件）
        total_clicks = db.session.execute(db.text("""
            SELECT COUNT(*) FROM email_tracking t
            INNER JOIN email_queue q ON t.tracking_id COLLATE utf8mb4_unicode_ci = q.tracking_id COLLATE utf8mb4_unicode_ci
            WHERE t.event_type='click'
        """)).scalar() or 0
        
        click_rate = round((total_clicked / total_sent * 100), 2) if total_sent > 0 else 0
        
        # 近7天趋势
        trend_rows = db.session.execute(db.text("""
            SELECT DATE(created_at) as d, COUNT(*) as cnt 
            FROM email_queue 
            WHERE status='sent' AND created_at >= DATE_SUB(CURDATE(), INTERVAL 6 DAY)
            GROUP BY DATE(created_at)
        """)).fetchall()
        send_trend = {r[0].strftime('%m-%d'): r[1] for r in trend_rows}
        
        click_rows = db.session.execute(db.text("""
            SELECT DATE(event_time) as d, COUNT(*) as cnt 
            FROM email_tracking 
            WHERE event_type='click' AND event_time >= DATE_SUB(CURDATE(), INTERVAL 6 DAY)
            GROUP BY DATE(event_time)
        """)).fetchall()
        click_trend = {r[0].strftime('%m-%d'): r[1] for r in click_rows}
        
        # 最新点击记录
        recent = db.session.execute(db.text("""
            SELECT q.recipient, q.subject, t.target_url, t.event_time
            FROM email_tracking t
            INNER JOIN email_queue q ON t.tracking_id COLLATE utf8mb4_unicode_ci = q.tracking_id COLLATE utf8mb4_unicode_ci
            WHERE t.event_type='click'
            ORDER BY t.event_time DESC
            LIMIT 20
        """)).fetchall()
        recent_clicks = [{
            'recipient': r[0],
            'subject': r[1],
            'target_url': r[2],
            'event_time': r[3].strftime('%Y-%m-%d %H:%M') if r[3] else ''
        } for r in recent]
        
        return jsonify({
            'success': True,
            'total_sent': total_sent,
            'total_clicked': total_clicked,
            'total_clicks': total_clicks,
            'click_rate': click_rate,
            'send_trend': send_trend,
            'click_trend': click_trend,
            'recent_clicks': recent_clicks
        })
    except Exception as e:
        return jsonify({'success': False, 'message': str(e)})
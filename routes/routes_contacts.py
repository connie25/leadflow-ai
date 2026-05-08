from flask import Blueprint, request, jsonify
from models import db, Contact,EmailQueue, EmailTracking
from datetime import datetime
from flask import send_file
from io import BytesIO
import openpyxl
from .leads import _log_operation
from sqlalchemy import text



contacts_bp = Blueprint('contacts', __name__)


@contacts_bp.route('/api/contacts', methods=['GET'])
def get_contacts():
    """获取客户列表"""
    page = request.args.get('page', 1, type=int)
    page_size = request.args.get('page_size', 10, type=int)
    search = request.args.get('search', '')
    status = request.args.get('status', '')
    
    query = Contact.query

    clicked = request.args.get('clicked', '')
    if clicked == 'clicked':
        clicked_emails = db.session.execute(db.text("""
            SELECT DISTINCT q.recipient 
            FROM email_queue q 
            INNER JOIN email_tracking t ON t.tracking_id COLLATE utf8mb4_unicode_ci = q.tracking_id COLLATE utf8mb4_unicode_ci
        """)).fetchall()
        emails = [r[0] for r in clicked_emails]
        if emails:
            query = query.filter(Contact.email.in_(emails))
        else:
            query = query.filter(db.text('1=0'))
    elif clicked == 'not_clicked':
        clicked_emails = db.session.execute(db.text("""
            SELECT DISTINCT q.recipient 
            FROM email_queue q 
            INNER JOIN email_tracking t ON t.tracking_id COLLATE utf8mb4_unicode_ci = q.tracking_id COLLATE utf8mb4_unicode_ci
        """)).fetchall()
        emails = [r[0] for r in clicked_emails]
        if emails:
            query = query.filter(~Contact.email.in_(emails))
    
    if search:
        query = query.filter(
            db.or_(
                Contact.name.ilike(f'%{search}%'),
                Contact.company.ilike(f'%{search}%'),
                Contact.email.ilike(f'%{search}%')
            )
        )
    
    if status:
        query = query.filter(Contact.status == status)
    
    total = query.count()
    contacts = query.order_by(Contact.id.desc()).offset((page - 1) * page_size).limit(page_size).all()

    # 查每个客户的点击次数
    emails = [c.email for c in contacts if c.email]
    click_counts = {}
    if emails:
        rows = db.session.execute(db.text("""
            SELECT q.recipient, COUNT(*) as cnt 
            FROM email_tracking t
            INNER JOIN email_queue q ON t.tracking_id COLLATE utf8mb4_unicode_ci = q.tracking_id COLLATE utf8mb4_unicode_ci
            WHERE t.event_type='click' AND q.recipient IN :emails
            GROUP BY q.recipient
        """).bindparams(db.bindparam('emails', expanding=True)), {'emails': emails}).fetchall()
        click_counts = {r[0]: r[1] for r in rows}

        
    # 统计
    stats = {
        'closed': Contact.query.filter(Contact.status == '已成交').count(),
        'intent': Contact.query.filter(Contact.status == '意向客户').count(),
        'grade_a': 0  # 可以根据评分逻辑计算
    }
    
    data = []
    for c in contacts:
        d = c.to_dict()
        d['click_count'] = click_counts.get(c.email, 0)
        data.append(d)

    return jsonify({
        'success': True,
        'data': data,
        'total': total,
        'page': page,
        'page_size': page_size,
        'stats': stats
    })


@contacts_bp.route('/api/contacts/<int:id>', methods=['GET'])
def get_customer(id):
    """获取客户详情"""
    customer = Contact.query.get(id)
    if not customer:
        return jsonify({'success': False, 'message': '客户不存在'})
    
    data = customer.to_dict()
    
    # 统计邮件互动
    if customer.email:
        # 总发送数
        total_sent = db.session.execute(db.text(
            "SELECT COUNT(*) FROM email_queue WHERE recipient=:email AND status='sent'"
        ), {'email': customer.email}).scalar() or 0
        
        # 总点击数和最近点击时间
        stats = db.session.execute(db.text("""
            SELECT COUNT(*) as cnt, MAX(t.event_time) as last_click
            FROM email_tracking t
            JOIN email_queue q ON t.tracking_id = q.tracking_id
            WHERE q.recipient = :email
        """), {'email': customer.email}).fetchone()
        
        data['email_stats'] = {
            'total_sent': total_sent,
            'total_clicks': stats[0] or 0,
            'last_click': stats[1].strftime('%Y-%m-%d %H:%M') if stats[1] else ''
        }
    else:
        data['email_stats'] = {'total_sent': 0, 'total_clicks': 0, 'last_click': ''}
    
    return jsonify({'success': True, 'data': data})


@contacts_bp.route('/api/contacts', methods=['POST'])
def create_customer():
    """创建客户"""
    data = request.get_json()
    
    # 处理生日格式
    birthday_value = None
    birthday_str = data.get('birthday', '')
    if birthday_str:
        try:
            birthday_value = datetime.strptime(birthday_str, '%Y-%m-%d').date()
        except:
            birthday_value = None
    
    customer = Contact(
        name=data.get('name', ''),
        company=data.get('company', ''),
        phone=data.get('phone', ''),
        whatsapp=data.get('whatsapp', ''),
        email=data.get('email', ''),
        country=data.get('country', ''),
        industry=data.get('industry', ''),
        channel=data.get('channel', ''),
        birthday=birthday_value,
        product=data.get('product', ''),
        notes=data.get('notes', ''),
        status='新线索'
    )
    
    db.session.add(customer)
    db.session.flush()  # 先拿到 customer.id

    _log_operation(customer, 'contact', 'create', source='contact_list')

    db.session.commit()

    return jsonify({
        'success': True,
        'message': '创建成功',
        'id': customer.id
    })


@contacts_bp.route('/api/contacts/<int:id>', methods=['PUT'])
def update_customer(id):
    """更新客户"""
    customer = Contact.query.get(id)
    if not customer:
        return jsonify({'success': False, 'message': '客户不存在'})
    
    data = request.get_json()
    
    fields = ['name', 'nickname', 'company', 'title', 'phone', 'mobile', 'whatsapp', 
              'email', 'country', 'address', 'industry', 'channel', 'product', 
              'notes', 'status', 'tags', 'source', 'website', 'fax',
              'twitter', 'linkedin', 'facebook', 'instagram']
    
    # 对比变更
    changes = {}
    for field in fields:
        if field in data:
            old_val = getattr(customer, field, None) or ''
            new_val = data[field] or ''
            if str(old_val) != str(new_val):
                changes[field] = {'old': old_val, 'new': new_val}
            setattr(customer, field, data[field])
    
    # 处理生日
    if 'birthday' in data and data['birthday']:
        try:
            old_birthday = str(customer.birthday or '')
            new_birthday = data['birthday']
            if old_birthday != new_birthday:
                changes['birthday'] = {'old': old_birthday, 'new': new_birthday}
            customer.birthday = datetime.strptime(data['birthday'], '%Y-%m-%d').date()
        except:
            pass
    
    if changes:
        _log_operation(customer, 'contact', 'update', changes=changes, source='contact_list')
    
    db.session.commit()
    
    return jsonify({
        'success': True,
        'message': '更新成功'
    })

@contacts_bp.route('/api/contacts/<int:id>', methods=['DELETE'])
def delete_customer(id):
    """删除客户"""
    customer = Contact.query.get(id)
    if not customer:
        return jsonify({'success': False, 'message': '客户不存在'})
    
    _log_operation(customer, 'contact', 'delete', source='contact_list')
    
    _log_operation(customer, 'contact', 'delete', source='contact_list')
    db.session.delete(customer)
    db.session.commit()
    
    return jsonify({
        'success': True,
        'message': '删除成功'
    })

@contacts_bp.route('/api/contacts/export', methods=['GET'])
def export_contacts():
    try:
        # 支持按当前筛选条件导出
        search = request.args.get('search', '').strip()
        status = request.args.get('status', '')
        clicked = request.args.get('clicked', '')
        
        query = Contact.query
        if search:
            query = query.filter(db.or_(
                Contact.email.ilike(f'%{search}%'),
                Contact.name.ilike(f'%{search}%'),
                Contact.company.ilike(f'%{search}%'),
                Contact.country.ilike(f'%{search}%')
            ))
        if status:
            query = query.filter(Contact.status == status)
        
        if clicked == 'clicked':
            clicked_emails = db.session.execute(db.text("""
                SELECT DISTINCT q.recipient FROM email_queue q
                INNER JOIN email_tracking t ON t.tracking_id COLLATE utf8mb4_unicode_ci = q.tracking_id COLLATE utf8mb4_unicode_ci
            """)).fetchall()
            emails = [r[0] for r in clicked_emails]
            if emails:
                query = query.filter(Contact.email.in_(emails))
            else:
                query = query.filter(db.text('1=0'))
        elif clicked == 'not_clicked':
            clicked_emails = db.session.execute(db.text("""
                SELECT DISTINCT q.recipient FROM email_queue q
                INNER JOIN email_tracking t ON t.tracking_id COLLATE utf8mb4_unicode_ci = q.tracking_id COLLATE utf8mb4_unicode_ci
            """)).fetchall()
            emails = [r[0] for r in clicked_emails]
            if emails:
                query = query.filter(~Contact.email.in_(emails))
        
        contacts = query.order_by(Contact.id.desc()).all()
        
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = '客户列表'
        ws.append(['姓名', '昵称', '邮箱', '公司', '职位', '国家', '地址', '电话', '手机', 'WhatsApp',
                   '网站', '行业', '产品', '渠道', '来源', '状态', '标签', '生日',
                   'LinkedIn', 'Twitter', 'Facebook', 'Instagram', '备注', '创建时间'])
        for c in contacts:
            ws.append([
                c.name or '', c.nickname or '', c.email or '', c.company or '',
                c.title or '', c.country or '', c.address or '', c.phone or '',
                c.mobile or '', c.whatsapp or '', c.website or '', c.industry or '',
                c.product or '', c.channel or '', c.source or '', c.status or '',
                c.tags or '',
                c.birthday.strftime('%Y-%m-%d') if c.birthday else '',
                c.linkedin or '', c.twitter or '', c.facebook or '', c.instagram or '',
                c.notes or '',
                c.created_at.strftime('%Y-%m-%d %H:%M:%S') if c.created_at else ''
            ])
        
        buf = BytesIO()
        wb.save(buf)
        buf.seek(0)
        return send_file(buf, as_attachment=True, download_name='contacts.xlsx',
                         mimetype='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
    except Exception as e:
        return jsonify({'success': False, 'error': str(e)}), 500


@contacts_bp.route('/api/contacts/batch-delete', methods=['POST'])
def batch_delete_customers():
    """批量删除客户"""
    data = request.get_json() or {}
    ids = data.get('ids', [])
    if not ids or not isinstance(ids, list):
        return jsonify({'success': False, 'error': '请传入 ids 列表'}), 400
    
    customers = Contact.query.filter(Contact.id.in_(ids)).all()
    if not customers:
        return jsonify({'success': False, 'error': '未找到任何客户'}), 404
    
    deleted = 0
    for c in customers:
        _log_operation(c, 'contact', 'delete', source='contact_list_batch')
        db.session.delete(c)
        deleted += 1
    
    db.session.commit()
    return jsonify({
        'success': True,
        'count': deleted,
        'message': f'成功删除 {deleted} 个客户'
    })

@contacts_bp.route('/api/contacts/batch-update', methods=['POST'])
def batch_update_customers():
    """批量修改客户。fields 里只传需要改的字段。"""
    data = request.get_json() or {}
    ids = data.get('ids', [])
    fields = data.get('fields', {})
    
    if not ids or not isinstance(ids, list):
        return jsonify({'success': False, 'error': '请传入 ids 列表'}), 400
    if not fields or not isinstance(fields, dict):
        return jsonify({'success': False, 'error': '请传入要修改的字段'}), 400
    
    # 白名单:只允许批量改这些字段(姓名/邮箱等身份字段不允许批量改)
    ALLOWED_BATCH_FIELDS = {'status', 'tags', 'country', 'product', 'owner_id', 'industry'}
    safe_fields = {k: v for k, v in fields.items() if k in ALLOWED_BATCH_FIELDS}
    if not safe_fields:
        return jsonify({'success': False, 'error': f'字段不在允许范围内,可批量修改:{list(ALLOWED_BATCH_FIELDS)}'}), 400
    
    customers = Contact.query.filter(Contact.id.in_(ids)).all()
    if not customers:
        return jsonify({'success': False, 'error': '未找到任何客户'}), 404
    
    updated = 0
    for c in customers:
        # 计算 changes(用于日志)
        changes = {}
        for k, new_v in safe_fields.items():
            old_v = getattr(c, k, None)
            if (old_v or '') != (new_v or ''):
                changes[k] = {'old': old_v, 'new': new_v}
                setattr(c, k, new_v)
        
        if changes:
            _log_operation(c, 'contact', 'update', changes=changes, source='contact_list_batch')
            updated += 1
    
    db.session.commit()
    return jsonify({
        'success': True,
        'count': updated,
        'message': f'成功修改 {updated} 个客户'
    })

# 销售看板状态映射:前端 key ↔ DB 中文值
BOARD_STATUS_MAP = {
    'new':        '新线索',
    'contacted':  '已联系',
    'interested': '感兴趣',
    'closed':     '已成交',
    'lost':       '已流失',
}
BOARD_STATUS_REVERSE = {v: k for k, v in BOARD_STATUS_MAP.items()}


@contacts_bp.route('/api/contacts/board', methods=['GET'])
def board_data():
    """销售看板数据。返回 5 列分组的客户列表 + 顶部统计。"""
    try:
        all_contacts = Contact.query.all()
        
        columns = {key: [] for key in BOARD_STATUS_MAP.keys()}
        for c in all_contacts:
            key = BOARD_STATUS_REVERSE.get(c.status, 'new')
            
            # 距今多少天文案
            days_text = '未联系'
            ref_time = getattr(c, 'updated_at', None) or getattr(c, 'created_at', None)
            if ref_time:
                delta = (datetime.utcnow() - ref_time).days
                if delta == 0:
                    days_text = '今天'
                elif delta == 1:
                    days_text = '昨天'
                elif delta < 30:
                    days_text = f'{delta}天前'
                else:
                    days_text = ref_time.strftime('%Y/%m/%d')
            
            columns[key].append({
                'id': c.id,
                'name': c.name or '未知',
                'company': c.company or '',
                'product': c.product or '',
                'email': c.email or '',
                'channel': c.channel or '',
                'days_text': days_text,
                'status': c.status or '新线索',
            })
        
        # 顶部统计
        total = len(all_contacts)
        closed_count = len(columns['closed'])
        pending = len(columns['new']) + len(columns['contacted']) + len(columns['interested'])
        conversion_rate = (closed_count / total * 100) if total > 0 else 0
        
        return jsonify({
            'success': True,
            'stats': {
                'total': total,
                'closed': closed_count,
                'conversion_rate': round(conversion_rate, 1),
                'pending': pending,
            },
            'columns': columns,
        })
    except Exception as e:
        import traceback
        traceback.print_exc()
        return jsonify({'success': False, 'error': str(e)}), 500


@contacts_bp.route('/api/contacts/<int:cid>/board-status', methods=['POST'])
def update_board_status(cid):
    """拖拽改状态。入参 {status: 'closed'} 等英文 key。"""
    try:
        data = request.get_json() or {}
        new_key = data.get('status', '').strip()
        
        if new_key not in BOARD_STATUS_MAP:
            return jsonify({'success': False, 'error': f'非法状态值,允许:{list(BOARD_STATUS_MAP.keys())}'}), 400
        
        c = Contact.query.get(cid)
        if not c:
            return jsonify({'success': False, 'error': '客户不存在'}), 404
        
        old_status = c.status
        new_status = BOARD_STATUS_MAP[new_key]
        
        if old_status == new_status:
            return jsonify({'success': True, 'message': '状态未变化'})
        
        c.status = new_status
        
        # 写日志
        _log_operation(c, 'contact', 'update', 
                       changes={'status': {'old': old_status, 'new': new_status}},
                       source='sales_board')
        
        db.session.commit()
        return jsonify({'success': True, 'old': old_status, 'new': new_status})
    except Exception as e:
        import traceback
        traceback.print_exc()
        return jsonify({'success': False, 'error': str(e)}), 500
    
@contacts_bp.route('/api/contacts/follow-up-alert', methods=['GET'])
def follow_up_alert():
    """跟进提醒:按距离上次联系天数分活跃度档位,返回客户列表 + 统计"""
    try:
        sql = text("""
            SELECT 
                c.id, c.name, c.company, c.email, c.status, c.product, c.country,
                MAX(eq.sent_at) AS last_sent_at,
                CASE 
                    WHEN MAX(eq.sent_at) IS NULL THEN NULL
                    ELSE DATEDIFF(NOW(), MAX(eq.sent_at))
                END AS days_since
            FROM contacts c
            LEFT JOIN email_queue eq ON eq.recipient = c.email AND eq.status = 'sent'
            WHERE c.status NOT IN ('已成交', '已流失')
            GROUP BY c.id, c.name, c.company, c.email, c.status, c.product, c.country
            ORDER BY days_since DESC
        """)
        rows = db.session.execute(sql).fetchall()
        
        # 分桶
        buckets = {
            'active': [],      # ≤3 天
            'pending': [],     # 4-7 天
            'warning': [],     # 8-14 天
            'sleeping': [],    # 15-30 天
            'dead': [],        # >30 天
            'never': [],       # 从没发过邮件
        }
        
        for r in rows:
            item = {
                'id': r[0],
                'name': r[1] or '未知',
                'company': r[2] or '',
                'email': r[3] or '',
                'status': r[4] or '新线索',
                'product': r[5] or '',
                'country': r[6] or '',
                'last_sent_at': r[7].strftime('%Y-%m-%d') if r[7] else None,
                'days_since': r[8],
            }
            
            d = r[8]
            if d is None:
                buckets['never'].append(item)
            elif d <= 3:
                buckets['active'].append(item)
            elif d <= 7:
                buckets['pending'].append(item)
            elif d <= 14:
                buckets['warning'].append(item)
            elif d <= 30:
                buckets['sleeping'].append(item)
            else:
                buckets['dead'].append(item)
        
        # 顶部统计
        stats = {
            'active': len(buckets['active']),
            'pending': len(buckets['pending']),
            'warning': len(buckets['warning']),
            'sleeping': len(buckets['sleeping']),
            'dead': len(buckets['dead']),
            'never': len(buckets['never']),
            'total': sum(len(v) for v in buckets.values()),
        }
        
        return jsonify({
            'success': True,
            'stats': stats,
            'buckets': buckets,
        })
    except Exception as e:
        import traceback
        traceback.print_exc()
        return jsonify({'success': False, 'error': str(e)}), 500
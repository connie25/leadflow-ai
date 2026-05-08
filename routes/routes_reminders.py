"""系统提醒接口(派生数据,不建表)"""
from flask import Blueprint, jsonify, request
from sqlalchemy import text
from datetime import date, timedelta
from models import db

reminders_bp = Blueprint('reminders', __name__)


@reminders_bp.route('/api/reminders/system', methods=['GET'])
def system_reminders():
    """生日提醒 + 未回复预警"""
    try:
        items = []
        today = date.today()
        
        # 1) 生日提醒(未来 7 天内)
        # contacts.birthday 是 'YYYY-MM-DD' 格式,按 MM-DD 月日匹配
        birthday_sql = text("""
            SELECT id, name, company, email, birthday
            FROM contacts
            WHERE birthday IS NOT NULL
              AND status NOT IN ('已流失')
        """)
        rows = db.session.execute(birthday_sql).fetchall()
        for r in rows:
            try:
                bd = r[4]   # date 对象
                if not bd:
                    continue
                # 取月日,忽略年份
                this_year_bd = date(today.year, bd.month, bd.day)
                if this_year_bd < today:
                    this_year_bd = date(today.year + 1, bd.month, bd.day)
                
                days_until = (this_year_bd - today).days
                if 0 <= days_until <= 7:
                    items.append({
                        'type': 'birthday',
                        'id': f'birthday_{r[0]}',
                        'contact_id': r[0],
                        'title': f'{r[1] or "客户"}生日提醒',
                        'description': f'{r[2] or ""}的{r[1] or "客户"} {days_until}天后生日({this_year_bd.strftime("%m月%d日")})',
                        'days_until': days_until,
                        'urgency': 'high' if days_until <= 1 else 'medium',
                    })
            except Exception:
                continue
        
        # 2) 待跟进邮件(已到 follow_up_date 且未标记完成)
        followup_email_sql = text("""
            SELECT
                eq.id, eq.recipient, eq.subject, eq.sent_at, eq.follow_up_date,
                DATEDIFF(CURDATE(), eq.follow_up_date) AS overdue_days,
                c.id AS contact_id, c.name AS contact_name, c.company AS contact_company
            FROM email_queue eq
            LEFT JOIN contacts c ON c.email = eq.recipient
            WHERE eq.status = 'sent'
              AND eq.follow_up_date IS NOT NULL
              AND eq.follow_up_date <= CURDATE()
              AND COALESCE(eq.follow_up_done, 0) = 0
            ORDER BY eq.follow_up_date ASC
            LIMIT 200
        """)
        rows = db.session.execute(followup_email_sql).fetchall()

        for r in rows:
            eq_id, recipient, subject, sent_at, fu_date, overdue_days, c_id, c_name, c_company = r

            # 分桶
            if overdue_days == 0:
                bucket = 'today'         # 今天到期
                urgency = 'high'
            elif overdue_days <= 3:
                bucket = 'overdue_short' # 1-3 天逾期
                urgency = 'high'
            elif overdue_days <= 7:
                bucket = 'overdue_mid'   # 4-7 天逾期
                urgency = 'medium'
            else:
                bucket = 'overdue_long'  # >7 天逾期
                urgency = 'low'

            # 标题:邮件主题 + 收件人
            display_name = c_name or recipient
            title = subject or '(无主题)'

            # 描述
            sent_str = sent_at.strftime('%Y-%m-%d') if sent_at else '-'
            fu_str = fu_date.strftime('%Y-%m-%d') if fu_date else '-'
            if overdue_days == 0:
                desc = f'今天到跟进日 · 发送于 {sent_str} → {display_name}'
            else:
                desc = f'已逾期 {overdue_days} 天 · 发送于 {sent_str} → {display_name}'

            items.append({
                'type': 'followup_email',
                'bucket': bucket,
                'id': f'followup_email_{eq_id}',
                'email_queue_id': eq_id,
                'contact_id': c_id,
                'recipient': recipient,
                'subject': subject or '',
                'title': title,
                'description': desc,
                'overdue_days': overdue_days,
                'follow_up_date': fu_str,
                'urgency': urgency,
            })
        
        # 按紧急度 + 天数排
        items.sort(key=lambda x: (
            x.get('urgency') != 'high',
            -(x.get('overdue_days') or x.get('days_until') or 0)
        ))

        # 过滤掉已忽略的提醒
        from models import ReminderDismissed
        dismissed_ids = set(r[0] for r in db.session.query(ReminderDismissed.reminder_id).all())
        items = [it for it in items if it['id'] not in dismissed_ids]
        
        return jsonify({
            'success': True,
            'items': items,
            'total': len(items),
        })
    except Exception as e:
        import traceback
        traceback.print_exc()
        return jsonify({'success': False, 'error': str(e)}), 500
    
@reminders_bp.route('/api/reminders/dismiss', methods=['POST'])
def dismiss_reminder():
    """忽略一条系统提醒,持久化入库"""
    try:
        from models import ReminderDismissed
        from .utils import _current_operator
        
        d = request.get_json() or {}
        reminder_id = d.get('reminder_id', '')
        reminder_type = d.get('reminder_type', '')
        contact_id = d.get('contact_id')
        title = d.get('title', '')
        description = d.get('description', '')
        
        if not reminder_id:
            return jsonify({'success': False, 'error': '缺少 reminder_id'}), 400
        
        # 已存在就忽略(幂等)
        exists = ReminderDismissed.query.filter_by(reminder_id=reminder_id).first()
        if exists:
            return jsonify({'success': True, 'message': '已忽略过'})
        
        op_id, op_name = _current_operator()
        rec = ReminderDismissed(
            reminder_id=reminder_id,
            reminder_type=reminder_type,
            contact_id=contact_id,
            title=title,
            description=description,
            operator_id=op_id,
            operator_name=op_name,
        )
        db.session.add(rec)
        db.session.commit()
        return jsonify({'success': True})
    except Exception as e:
        import traceback
        traceback.print_exc()
        return jsonify({'success': False, 'error': str(e)}), 500


@reminders_bp.route('/api/reminders/dismissed-history', methods=['GET'])
def dismissed_history():
    """查已忽略的提醒(给历史记录 tab 用)"""
    try:
        from models import ReminderDismissed
        rows = ReminderDismissed.query.order_by(ReminderDismissed.dismissed_at.desc()).limit(100).all()
        items = []
        for r in rows:
            items.append({
                'id': r.id,
                'reminder_id': r.reminder_id,
                'type': r.reminder_type,
                'contact_id': r.contact_id,
                'title': r.title,
                'description': r.description,
                'dismissed_at': r.dismissed_at.strftime('%Y-%m-%d %H:%M') if r.dismissed_at else None,
            })
        return jsonify({'success': True, 'items': items})
    except Exception as e:
        import traceback
        traceback.print_exc()
        return jsonify({'success': False, 'error': str(e)}), 500

@reminders_bp.route('/api/reminders/mark-email-followed', methods=['POST'])
def mark_email_followed():
    """标记某封邮件已跟进,更新 email_queue.follow_up_done = 1"""
    data = request.get_json(silent=True) or {}
    eq_id = data.get('email_queue_id')
    if not eq_id:
        return jsonify({'success': False, 'message': '缺少 email_queue_id'}), 400

    try:
        result = db.session.execute(
            text("UPDATE email_queue SET follow_up_done = 1 WHERE id = :eid"),
            {'eid': eq_id}
        )
        db.session.commit()
        if result.rowcount == 0:
            return jsonify({'success': False, 'message': '邮件不存在'}), 404
        return jsonify({'success': True})
    except Exception as e:
        db.session.rollback()
        return jsonify({'success': False, 'message': str(e)}), 500
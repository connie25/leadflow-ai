# routes/customers.py
# 正式客户管理（Contact 表）

from flask import Blueprint, request, jsonify
from models import db, Contact
from flask import session

customers_bp = Blueprint("customers", __name__)


@customers_bp.route('/api/customers', methods=['GET'])
def get_customers():
    """分页查询客户列表，支持关键字和状态筛选"""
    page = request.args.get('page', 1, type=int)
    page_size = request.args.get('page_size', 10, type=int)
    search = request.args.get('search', '')
    status = request.args.get('status', '')

    query = Contact.query.filter(Contact.is_blacklisted != 1)

    if search:
        query = query.filter(db.or_(
            Contact.name.like(f'%{search}%'),
            Contact.company.like(f'%{search}%'),
            Contact.email.like(f'%{search}%'),
            Contact.country.like(f'%{search}%')
        ))
    if status:
        query = query.filter(Contact.status == status)

    total = query.count()
    customers = query.order_by(Contact.id.desc()) \
                     .offset((page - 1) * page_size).limit(page_size).all()

    return jsonify({
        'success': True,
        'data': [{
            'id': c.id, 'name': c.name, 'email': c.email,
            'phone': c.phone, 'mobile': getattr(c, 'mobile', ''),
            'company': c.company, 'country': c.country,
            'industry': getattr(c, 'industry', ''),
            'status': getattr(c, 'status', 'new'),
            'created_at': c.created_at.strftime('%Y/%m/%d') if c.created_at else ''
        } for c in customers],
        'total': total,
        'page': page,
        'page_size': page_size,
        'stats': {
            'closed': Contact.query.filter_by(status='closed').count() if hasattr(Contact, 'status') else 0,
            'intent': Contact.query.filter_by(status='intent').count() if hasattr(Contact, 'status') else 0,
            'grade_a': 0
        }
    })

# ════════════════════════════════════════════
# 客户分配接口
# ════════════════════════════════════════════

@customers_bp.route('/api/customers/assign', methods=['POST'])
def assign_customers():
    role = session.get('role', 'super_admin')
    user_id = session.get('user_id', 1)
    if role not in ('super_admin', 'admin'):
        return jsonify({'success': False, 'error': '权限不足'}), 403
    
    try:
        body = request.json or {}
        customer_ids = body.get('customer_ids', [])
        target_user_id = body.get('user_id')
        
        if not customer_ids:
            return jsonify({'success': False, 'error': '请选择客户'}), 400
        if not target_user_id:
            return jsonify({'success': False, 'error': '请选择目标用户'}), 400
        
        target = db.session.execute(
            db.text("SELECT id, role, nickname, name FROM users WHERE id=:id AND status='active'"),
            {'id': target_user_id}
        ).fetchone()
        
        if not target:
            return jsonify({'success': False, 'error': '用户不存在'}), 404
        if target.role not in ('operator', 'admin'):
            return jsonify({'success': False, 'error': '只能分配给操作员或管理员'}), 400
        
        count = Contact.query.filter(Contact.id.in_(customer_ids)).update(
            {'owner_id': target_user_id}, synchronize_session=False
        )
        db.session.commit()
        
        return jsonify({
            'success': True,
            'message': f'已分配 {count} 个客户给 {target.nickname or target.name}',
            'count': count
        })
    except Exception as e:
        return jsonify({'success': False, 'error': str(e)}), 500
    
@customers_bp.route('/api/customers/blacklist', methods=['GET'])
def get_blacklist():
    """获取黑名单列表"""
    try:
        page = request.args.get('page', 1, type=int)
        page_size = request.args.get('page_size', 20, type=int)
        search = request.args.get('search', '').strip()

        query = Contact.query.filter(Contact.is_blacklisted == 1)
        if search:
            query = query.filter(db.or_(
                Contact.name.like(f'%{search}%'),
                Contact.email.like(f'%{search}%'),
                Contact.company.like(f'%{search}%')
            ))

        total = query.count()
        from datetime import datetime, timedelta
        thirty_days_ago = datetime.now() - timedelta(days=30)
        recent_count = Contact.query.filter(
            Contact.is_blacklisted == 1,
            Contact.blacklisted_at >= thirty_days_ago
        ).count()

        customers = query.order_by(Contact.blacklisted_at.desc()) \
                         .offset((page - 1) * page_size).limit(page_size).all()

        return jsonify({
            'success': True,
            'total': total,
            'recent_count': recent_count,
            'data': [{
                'id': c.id, 'name': c.name or '', 'email': c.email or '',
                'company': c.company or '', 'country': c.country or '',
                'phone': c.phone or '', 'industry': c.industry or '',
                'blacklist_reason': c.blacklist_reason or '',
                'blacklisted_at': c.blacklisted_at.strftime('%Y/%m/%d') if c.blacklisted_at else ''
            } for c in customers]
        })
    except Exception as e:
        return jsonify({'success': False, 'error': str(e)}), 500


@customers_bp.route('/api/customers/<int:customer_id>/blacklist', methods=['POST'])
def add_to_blacklist(customer_id):
    """加入黑名单"""
    try:
        d = request.json or {}
        reason = d.get('reason', '')
        from datetime import datetime
        contact = Contact.query.get(customer_id)
        if not contact:
            return jsonify({'success': False, 'error': '客户不存在'}), 404

        contact.is_blacklisted = 1
        contact.blacklist_reason = reason
        contact.blacklisted_at = datetime.now()
        contact.status = 'blacklisted'

        # 写清洗历史
        db.session.execute(db.text("""
            INSERT INTO clean_history (lead_id, field_name, old_value, new_value, clean_type, clean_result)
            VALUES (:id, 'status', 'active', 'blacklisted', 'blacklist', 'success')
        """), {'id': customer_id})

        db.session.commit()
        return jsonify({'success': True, 'message': '已加入黑名单'})
    except Exception as e:
        return jsonify({'success': False, 'error': str(e)}), 500


@customers_bp.route('/api/customers/<int:customer_id>/unblacklist', methods=['POST'])
def remove_from_blacklist(customer_id):
    """恢复客户"""
    try:
        contact = Contact.query.get(customer_id)
        if not contact:
            return jsonify({'success': False, 'error': '客户不存在'}), 404

        contact.is_blacklisted = 0
        contact.blacklist_reason = None
        contact.blacklisted_at = None
        contact.status = 'reactive'

        # 写清洗历史
        db.session.execute(db.text("""
            INSERT INTO clean_history (lead_id, field_name, old_value, new_value, clean_type, clean_result)
            VALUES (:id, 'status', 'blacklisted', 'reactive', 'unblacklist', 'success')
        """), {'id': customer_id})

        db.session.commit()
        return jsonify({'success': True, 'message': '已恢复客户'})
    except Exception as e:
        return jsonify({'success': False, 'error': str(e)}), 500


@customers_bp.route('/api/customers/<int:customer_id>/blacklist', methods=['DELETE'])
def delete_blacklist(customer_id):
    """永久删除黑名单客户"""
    try:
        contact = Contact.query.get(customer_id)
        if not contact:
            return jsonify({'success': False, 'error': '客户不存在'}), 404
        db.session.delete(contact)
        db.session.commit()
        return jsonify({'success': True, 'message': '已删除'})
    except Exception as e:
        return jsonify({'success': False, 'error': str(e)}), 500


@customers_bp.route('/api/customers/search', methods=['GET'])
def search_customers():
    """搜索客户（加入黑名单时用）"""
    try:
        search = request.args.get('q', '').strip()
        query = Contact.query.filter(Contact.is_blacklisted != 1)
        if search:
            query = query.filter(db.or_(
                Contact.name.like(f'%{search}%'),
                Contact.email.like(f'%{search}%'),
                Contact.company.like(f'%{search}%')
            ))
        customers = query.limit(20).all()
        return jsonify({'success': True, 'data': [{
            'id': c.id, 'name': c.name or '', 'company': c.company or '', 'email': c.email or ''
        } for c in customers]})
    except Exception as e:
        return jsonify({'success': False, 'error': str(e)}), 500
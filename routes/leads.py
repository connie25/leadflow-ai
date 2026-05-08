# routes/leads.py
# 线索池管理：查询、、转化为客户、去重(验证邮箱在routes_review.py的verfiy_leads)

import traceback
from datetime import datetime
from flask import Blueprint, request, jsonify
from models import db, Lead, Contact
from .utils import validate_email, _log_operation,_current_operator
from flask import session
import dns.resolver
import re
from models import Lead, Contact, CleanHistory ,ConvertHistory  
from sqlalchemy import func


leads_bp = Blueprint("leads", __name__)

# 全局缓存
_mx_cache = {}


@leads_bp.route("/api/leads", methods=["GET"])
def get_leads():
    try:
        page = int(request.args.get("page", 1))
        page_size = min(int(request.args.get("page_size", 50)), 200)
        status = request.args.get("status", "")
        search = request.args.get("search", "").strip()
        batch_id = request.args.get("batch_id", "").strip()
        sort = request.args.get("sort", "created_desc")

        query = Lead.query
        # 转化状态筛选：默认只显示未转化
        convert = request.args.get("convert", "active")
        if convert == "active":
            query = query.filter(Lead.status != "converted")
        elif convert == "converted":
            query = query.filter(Lead.status == "converted")
        # convert == "" 时不加过滤，全部显示
        if status:
            query = query.filter(Lead.status == status)
        if batch_id:
            query = query.filter(Lead.import_batch == batch_id)
        source_type = request.args.get("source_type", "").strip()
        if source_type:
            query = query.filter(Lead.source_type == source_type)
        if search:
            query = query.filter(db.or_(
                Lead.email.ilike(f"%{search}%"),
                Lead.name.ilike(f"%{search}%"),
                Lead.company.ilike(f"%{search}%")
            ))
        
        # 数据隔离
        role = session.get('role', 'super_admin')  # 没有session默认超级管理员
        user_id = session.get('user_id', 1)
        if role == 'operator':
            query = query.filter(Lead.owner_id == user_id)
        elif role == 'guest':
            return jsonify({'success': True, 'total': 0, 'data': []})

        # 展示层去重（不删数据）
        dedupe_company = request.args.get("dedupe_company", "1") == "1"
        if dedupe_company:
            keep_ids = _get_dedupe_keep_ids(query, source_type)
            query = query.filter(Lead.id.in_(keep_ids)) if keep_ids else query.filter(db.false())

        total = query.count()

        sort_map = {
            "created_desc": (Lead.created_at.desc(), Lead.id.desc()),
            "created_asc":  (Lead.created_at.asc(),  Lead.id.asc()),
        }
        order_cols = sort_map.get(sort, sort_map["created_desc"])

        # 状态分组统计：应用除 status 外的所有过滤 + 去重
        # 让用户能从卡片数字看到"当前搜索/来源/去重范围下，每种状态各有多少条"
        stats_query = Lead.query
        if batch_id:
            stats_query = stats_query.filter(Lead.import_batch == batch_id)
        if search:
            stats_query = stats_query.filter(db.or_(
                Lead.email.ilike(f"%{search}%"),
                Lead.name.ilike(f"%{search}%"),
                Lead.company.ilike(f"%{search}%")
            ))
        if source_type:
            stats_query = stats_query.filter(Lead.source_type == source_type)
        if convert == "active":
            stats_query = stats_query.filter(Lead.status != "converted")
        elif convert == "converted":
            stats_query = stats_query.filter(Lead.status == "converted")
        # 数据隔离
        if role == 'operator':
            stats_query = stats_query.filter(Lead.owner_id == user_id)
        elif role == 'guest':
            stats_query = stats_query.filter(db.false())
        # 去重
        if dedupe_company:
            stats_keep_ids = _get_dedupe_keep_ids(stats_query, source_type)
            stats_query = stats_query.filter(Lead.id.in_(stats_keep_ids)) if stats_keep_ids else stats_query.filter(db.false())

        stats_rows = db.session.query(
            Lead.status, func.count(Lead.id)
        ).filter(
            Lead.id.in_(db.select(stats_query.with_entities(Lead.id).subquery()))
        ).group_by(Lead.status).all()

        stats = {'total': 0, 'new': 0, 'verified': 0, 'rejected': 0, 'converted': 0}
        for st, cnt in stats_rows:
            if st in stats:
                stats[st] = cnt
        # total 是所有状态求和（但要尊重 convert 过滤对 converted 的排除，这里直接求非零项和最稳）
        stats['total'] = stats['new'] + stats['verified'] + stats['rejected'] + stats['converted']

        rows = query.order_by(*order_cols) \
                    .offset((page - 1) * page_size).limit(page_size).all()

        return jsonify({
            "success": True,
            "total": total,
            "stats": stats,
            "page": page,
            "page_size": page_size,
            "data": [r.to_dict() for r in rows]
        })
    except Exception as e:
        return jsonify({"success": False, "error": str(e)}), 500

def _get_dedupe_keep_ids(base_query, source_type_filter):
    """
    展示层去重，返回要保留的 id 列表。不修改数据。
    规则：
      - customs 按 company 折叠（company 为空的全保留）
      - 非 customs 按 email 折叠（email 为空的全保留）
      - 跨来源：非 customs 出现过的 company，其 customs 记录整体隐藏
      - 用户手动筛 source_type='customs' 时，跨来源覆盖规则不生效
    """
    # 复用外层所有过滤条件（status/search/channel/convert 等），只替换 select 的列
    # subquery 能确保过滤条件跟外层一致
    filtered_subq = base_query.with_entities(Lead.id).subquery()
    filtered_ids_q = db.session.query(Lead).filter(Lead.id.in_(db.select(filtered_subq)))

    # 1) 非 customs 部分：按 email 去重
    non_customs = filtered_ids_q.filter(
        db.or_(Lead.source_type != 'customs', Lead.source_type.is_(None))
    )
    # 1a) email 非空的按 email 取 min(id)
    non_customs_with_email_ids = db.session.query(func.min(Lead.id)).filter(
        Lead.id.in_(db.select(non_customs.with_entities(Lead.id).subquery())),
        Lead.email.isnot(None),
        Lead.email != ''
    ).group_by(Lead.email).all()
    # 1b) email 为空的全保留
    non_customs_no_email_ids = db.session.query(Lead.id).filter(
        Lead.id.in_(db.select(non_customs.with_entities(Lead.id).subquery())),
        db.or_(Lead.email.is_(None), Lead.email == '')
    ).all()

    # 2) customs 部分：先应用"跨来源覆盖"规则（除非用户主动筛 customs），再按 company 去重
    customs = filtered_ids_q.filter(Lead.source_type == 'customs')
    if source_type_filter != 'customs':
        # 非 customs 来源出现过的 company 列表（全局范围，不受当前 query 过滤影响）
        covered_companies = db.session.query(Lead.company).filter(
            Lead.company.isnot(None),
            Lead.company != '',
            db.or_(Lead.source_type != 'customs', Lead.source_type.is_(None))
        ).distinct().subquery()
        customs = customs.filter(~Lead.company.in_(db.select(covered_companies)))
    # 2a) company 非空的按 company 取 min(id)
    customs_with_company_ids = db.session.query(func.min(Lead.id)).filter(
        Lead.id.in_(db.select(customs.with_entities(Lead.id).subquery())),
        Lead.company.isnot(None),
        Lead.company != ''
    ).group_by(Lead.company).all()
    # 2b) company 为空的全保留
    customs_no_company_ids = db.session.query(Lead.id).filter(
        Lead.id.in_(db.select(customs.with_entities(Lead.id).subquery())),
        db.or_(Lead.company.is_(None), Lead.company == '')
    ).all()

    keep = set()
    for rows in (non_customs_with_email_ids, non_customs_no_email_ids,
                 customs_with_company_ids, customs_no_company_ids):
        for r in rows:
            if r[0] is not None:
                keep.add(r[0])
    return keep


@leads_bp.route('/api/leads/<int:lead_id>', methods=['GET'])
def get_lead(lead_id):
    '''获取单条线索'''
    lead = Lead.query.get(lead_id)
    if not lead:
        return jsonify({'success': False, 'error': '未找到'}), 404
    return jsonify({'success': True, 'data': lead.to_dict()})

@leads_bp.route("/api/leads/convert", methods=["POST"])
def convert_leads():
    """将线索转化为正式客户（写入 contacts 表）"""
    print('[CONVERT] ========== 开始 ==========')
    try:
        lead_ids = request.json.get("lead_ids", [])
        print(f'[CONVERT] lead_ids={lead_ids}')
        if not lead_ids:
            return jsonify({"success": False, "error": "没有选中的线索"}), 400

        role = session.get('role', 'super_admin')
        user_id = session.get('user_id', 1)

        # 基础条件：必须审核通过 + 未转化
        base_filter = [
            Lead.id.in_(lead_ids),
            Lead.status != "converted",
            Lead.review_status == "passed"
        ]
        if role == 'operator':
            base_filter.append(Lead.owner_id == user_id)

        leads = Lead.query.filter(*base_filter).all()

        if not leads:
            return jsonify({"success": False, "error": "没有审核通过的可转化线索，请先校验"}), 400

        _op_id, _op_name = _current_operator()

        n_converted = n_skipped = 0
        for lead in leads:
            if lead.email and Contact.query.filter_by(email=lead.email).first():
                n_skipped += 1
                db.session.add(ConvertHistory(
                    lead_id=lead.id,
                    email=lead.email,
                    name=lead.name,
                    company=lead.company,
                    convert_result='skipped',
                    error_msg='客户已存在',
                    operator_id=_op_id,
                    operator_name=_op_name
                ))
                continue

            contact = Contact(
                email=lead.email, name=lead.name,
                company=lead.company, country=lead.country,
                phone=lead.phone or lead.mobile, website=lead.website,
                product=lead.product, channel=lead.channel,
                industry=lead.industry, tags=lead.tags, notes=lead.notes
            )
            db.session.add(contact)
            db.session.flush()  # 获取 contact.id

            lead.status = "converted"
            lead.converted_at = datetime.utcnow()
            n_converted += 1

            db.session.add(ConvertHistory(
                lead_id=lead.id,
                contact_id=contact.id,
                email=lead.email,
                name=lead.name,
                company=lead.company,
                convert_result='success',
                operator_id=_op_id,
                operator_name=_op_name
            ))

        db.session.commit()
        return jsonify({"success": True, "converted": n_converted, "skipped": n_skipped})
    except Exception as e:
        traceback.print_exc()
        return jsonify({"success": False, "error": str(e)}), 500

@leads_bp.route('/api/leads/dedupe-preview', methods=['GET'])
def dedupe_preview():
    """预览重复线索数量（不删除）"""
    from sqlalchemy import func
    result = db.session.query(
        Lead.email, func.count(Lead.id).label('cnt')
    ).filter(
        Lead.email.isnot(None), Lead.email != '', Lead.status != 'converted'
    ).group_by(Lead.email).having(func.count(Lead.id) > 1).all()

    return jsonify({
        'success': True,
        'duplicate_emails': len(result),
        'duplicate_records': sum(r.cnt - 1 for r in result)
    })


@leads_bp.route('/api/leads/dedupe', methods=['POST'])
def dedupe_leads():
    """按邮箱去重，每组保留最早一条"""
    from sqlalchemy import func

    # dedupe_leads 里，subq 的 filter 里加
    role = session.get('role')
    user_id = session.get('user_id')
    base_filter = [Lead.email.isnot(None), Lead.email != '', Lead.status != 'converted']
    if role == 'operator':
        base_filter.append(Lead.owner_id == user_id)

    subq = db.session.query(
        Lead.email, func.min(Lead.id).label('keep_id')
    ).filter(*base_filter).group_by(Lead.email).having(func.count(Lead.id) > 1).subquery()
    
    # subq = db.session.query(
    #     Lead.email, func.min(Lead.id).label('keep_id')
    # ).filter(
    #     Lead.email.isnot(None), Lead.email != '', Lead.status != 'converted'
    # ).group_by(Lead.email).having(func.count(Lead.id) > 1).subquery()

    duplicates = db.session.query(Lead).join(
        subq, Lead.email == subq.c.email
    ).filter(Lead.id != subq.c.keep_id).all()

    count = len(duplicates)
    for lead in duplicates:
        db.session.delete(lead)
    db.session.commit()

    return jsonify({'success': True, 'removed': count, 'message': f'已删除 {count} 条重复线索'})

# ════════════════════════════════════════════
# 获取当前用户权限过滤条件的辅助函数，然后改查询接口
# ════════════════════════════════════════════

def get_data_filter():
    """根据当前用户角色返回数据过滤条件"""
    role = session.get('role', '')
    user_id = session.get('user_id')
    if role in ('super_admin', 'admin'):
        return '', {}  # 不过滤
    elif role == 'operator':
        return 'AND owner_id = :uid', {'uid': user_id}
    else:
        return 'AND 1=0', {}  # 访客看不到


# ════════════════════════════════════════════
# 分配接口
# ════════════════════════════════════════════

@leads_bp.route('/api/leads/assign', methods=['POST'])
def assign_leads():
    """分配线索给操作员（仅管理员和超级管理员可操作）"""
    role = session.get('role', '')
    if role not in ('super_admin', 'admin'):
        return jsonify({'success': False, 'error': '权限不足'}), 403
    
    try:
        body = request.json or {}
        lead_ids = body.get('lead_ids', [])
        target_user_id = body.get('user_id')
        
        if not lead_ids:
            return jsonify({'success': False, 'error': '请选择线索'}), 400
        if not target_user_id:
            return jsonify({'success': False, 'error': '请选择目标用户'}), 400
        
        # 验证目标用户是操作员
        target = db.session.execute(
            db.text("SELECT id, role, nickname, name FROM users WHERE id=:id AND status='active'"),
            {'id': target_user_id}
        ).fetchone()
        
        if not target:
            return jsonify({'success': False, 'error': '用户不存在'}), 404
        if target.role not in ('operator', 'admin'):
            return jsonify({'success': False, 'error': '只能分配给操作员或管理员'}), 400
        
        count = Lead.query.filter(Lead.id.in_(lead_ids)).update(
            {'owner_id': target_user_id}, synchronize_session=False
        )
        db.session.commit()
        
        return jsonify({
            'success': True,
            'message': f'已分配 {count} 条线索给 {target.nickname or target.name}',
            'count': count
        })
    except Exception as e:
        return jsonify({'success': False, 'error': str(e)}), 500
    
# ════════════════════════════════════════════
# 获取可分配用户列表的接口，前端弹窗选人用
# ════════════════════════════════════════════

@leads_bp.route('/api/users/operators', methods=['GET'])
def get_operators():
    """获取可分配的用户列表（操作员+管理员）"""
    role = session.get('role', '')
    if role not in ('super_admin', 'admin'):
        return jsonify({'success': False, 'error': '权限不足'}), 403
    
    rows = db.session.execute(
        db.text("SELECT id, nickname, name, email, role FROM users WHERE role IN ('operator','admin') AND status='active' ORDER BY role, id")
    ).fetchall()
    
    return jsonify({'success': True, 'users': [{
        'id': r.id,
        'name': r.nickname or r.name or r.email,
        'role': r.role,
        'email': r.email
    } for r in rows]})

def check_email_mx(email):
    """验证邮箱：格式 + MX记录"""
    if not email:
        return False, '邮箱为空'
    
    pattern = r'^[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}$'
    if not re.match(pattern, email.strip()):
        return False, '邮箱格式错误'
    
    domain = email.split('@')[1].lower().strip()
    
    if domain in _mx_cache:
        ok = _mx_cache[domain]
        return ok, '' if ok else '域名无MX记录'
    
    try:
        resolver = dns.resolver.Resolver()
        resolver.timeout = 3
        resolver.lifetime = 5
        answers = resolver.resolve(domain, 'MX')
        ok = len(answers) > 0
        _mx_cache[domain] = ok
        return ok, '' if ok else '域名无MX记录'
    except Exception as e:
        _mx_cache[domain] = False
        return False, f'DNS查询失败'

    
@leads_bp.route('/api/convert-history', methods=['GET'])
def get_convert_history():
    try:
        page = int(request.args.get('page', 1))
        page_size = int(request.args.get('page_size', 20))
        search = request.args.get('search', '').strip()
        result = request.args.get('result', '')
        operator_id = request.args.get('operator_id', '')
        
        query = ConvertHistory.query
        if result:
            query = query.filter(ConvertHistory.convert_result == result)
        if operator_id:
            try:
                query = query.filter(ConvertHistory.operator_id == int(operator_id))
            except ValueError:
                pass
        if search:
            query = query.filter(db.or_(
                ConvertHistory.email.ilike(f'%{search}%'),
                ConvertHistory.name.ilike(f'%{search}%'),
                ConvertHistory.company.ilike(f'%{search}%')
            ))
        
        total = query.count()
        items = query.order_by(ConvertHistory.created_at.desc()).offset((page-1)*page_size).limit(page_size).all()
        
        stats = {
            'total': ConvertHistory.query.count(),
            'success': ConvertHistory.query.filter(ConvertHistory.convert_result=='success').count(),
            'skipped': ConvertHistory.query.filter(ConvertHistory.convert_result=='skipped').count(),
        }
        
        return jsonify({
            'success': True,
            'data': [i.to_dict() for i in items],
            'total': total,
            'page': page,
            'page_size': page_size,
            'stats': stats
        })
    except Exception as e:
        return jsonify({'success': False, 'error': str(e)}), 500@leads_bp.route('/api/convert-history', methods=['GET'])
    

    
# ========= 新增 =========
@leads_bp.route('/api/leads', methods=['POST'])
def create_lead():
    try:
        data = request.json or {}
        if not data.get('company') and not data.get('email') and not data.get('name'):
            return jsonify({'success': False, 'error': '公司/邮箱/姓名至少填一项'}), 400
        
        # 邮箱查重
        email = (data.get('email') or '').strip()
        if email and Lead.query.filter_by(email=email).first():
            return jsonify({'success': False, 'error': '邮箱已存在'}), 400
        
        lead = Lead(
            name=data.get('name', '') or '',
            nickname=data.get('nickname', '') or '',
            title=data.get('title', '') or '',
            company=data.get('company', '') or '',
            email=email,
            phone=data.get('phone', '') or '',
            mobile=data.get('mobile', '') or '',
            whatsapp=data.get('whatsapp', '') or '',
            website=data.get('website', '') or '',
            country=data.get('country', '') or '',
            city=data.get('city', '') or '',
            address=data.get('address', '') or '',
            industry=data.get('industry', '') or '',
            product=data.get('product', '') or '',
            tags=data.get('tags', '') or '',
            notes=data.get('notes', '') or '',
            linkedin=data.get('linkedin', '') or '',
            facebook=data.get('facebook', '') or '',
            twitter=data.get('twitter', '') or '',
            instagram=data.get('instagram', '') or '',
            birthday=data.get('birthday', '') or '',
            channel='manual',
            source_type='manual',
            status='new',
            owner_id=session.get('user_id', 1),
        )
        db.session.add(lead)
        db.session.flush()

        _log_operation(lead, 'lead', 'create', source='leads_pool')

        db.session.commit()
        return jsonify({'success': True, 'id': lead.id, 'message': '创建成功'})

    except Exception as e:
        return jsonify({'success': False, 'error': str(e)}), 500


@leads_bp.route('/api/leads/<int:lead_id>', methods=['PUT'])
def update_lead(lead_id):
    try:
        lead = Lead.query.get(lead_id)
        if not lead:
            return jsonify({'success': False, 'error': '线索不存在'}), 404
        
        data = request.json or {}
        allowed = ['name', 'nickname', 'title', 'company', 'email', 'phone', 'mobile', 
                   'whatsapp', 'website', 'country', 'city', 'address', 'industry', 
                   'product', 'tags', 'notes', 'linkedin', 'facebook', 'twitter', 
                   'instagram', 'birthday', 'status']
        
        changes = {}
        for k in allowed:
            if k in data:
                old_val = getattr(lead, k, None) or ''
                new_val = data[k] or ''
                if str(old_val) != str(new_val):
                    changes[k] = {'old': old_val, 'new': new_val}
                setattr(lead, k, new_val)
        
        if changes:
            _log_operation(lead, 'lead', 'update', changes=changes, source='leads_pool')
    
        db.session.commit()
        return jsonify({'success': True, 'message': '更新成功'})
    except Exception as e:
        return jsonify({'success': False, 'error': str(e)}), 500


# ========= 删除单条 =========
@leads_bp.route('/api/leads/<int:lead_id>', methods=['DELETE'])
def delete_lead(lead_id):
    try:
        lead = Lead.query.get(lead_id)
        if not lead:
            return jsonify({'success': False, 'error': '线索不存在'}), 404
        
        # 删之前先记日志（留下删除瞬间的快照）
        _log_operation(lead, 'lead', 'delete', source='leads_pool')
        
        db.session.delete(lead)
        db.session.commit()
        return jsonify({'success': True, 'message': '删除成功'})
    except Exception as e:
        return jsonify({'success': False, 'error': str(e)}), 500


# ========= 批量删除 =========
@leads_bp.route('/api/leads/batch-delete', methods=['POST'])
def batch_delete_leads():
    try:
        lead_ids = request.json.get('lead_ids', [])
        if not lead_ids:
            return jsonify({'success': False, 'error': '未选择线索'}), 400
        
        # 先查出这批线索，为每条记日志
        leads_to_delete = Lead.query.filter(Lead.id.in_(lead_ids)).all()
        for lead in leads_to_delete:
            _log_operation(lead, 'lead', 'delete', source='leads_pool_bulk')
        
        count = Lead.query.filter(Lead.id.in_(lead_ids)).delete(synchronize_session=False)
        db.session.commit()
        return jsonify({'success': True, 'deleted': count, 'message': f'已删除 {count} 条'})
    except Exception as e:
        return jsonify({'success': False, 'error': str(e)}), 500
    

@leads_bp.route('/api/leads/source-types', methods=['GET'])
def get_lead_source_types():
    """获取所有已使用的 source_type 值（用于前端过滤下拉）"""
    try:
        rows = db.session.query(Lead.source_type).filter(
            Lead.source_type.isnot(None),
            Lead.source_type != ''
        ).distinct().all()
        values = sorted([r[0] for r in rows])
        return jsonify({'success': True, 'data': values})
    except Exception as e:
        return jsonify({'success': False, 'error': str(e)}), 500
    
@leads_bp.route('/api/leads/batch-update', methods=['POST'])
def batch_update_leads():
    try:
        body = request.json or {}
        lead_ids = body.get('lead_ids', [])
        updates = body.get('updates', {})
        
        if not lead_ids:
            return jsonify({'success': False, 'error': '未选择线索'}), 400
        if not updates:
            return jsonify({'success': False, 'error': '未指定更新字段'}), 400
        
        allowed = {'country', 'industry', 'product', 'channel', 'status', 'tags', 'owner_id'}
        safe_updates = {k: v for k, v in updates.items() if k in allowed}
        
        if not safe_updates:
            return jsonify({'success': False, 'error': '没有有效的更新字段'}), 400
        
        # 先查出这批线索，为每条计算变更并记日志
        leads_to_update = Lead.query.filter(Lead.id.in_(lead_ids)).all()
        for lead in leads_to_update:
            changes = {}
            for field, new_val in safe_updates.items():
                old_val = getattr(lead, field, None) or ''
                if str(old_val) != str(new_val or ''):
                    changes[field] = {'old': old_val, 'new': new_val or ''}
                setattr(lead, field, new_val)
            if changes:
                _log_operation(lead, 'lead', 'update', changes=changes, source='leads_pool_bulk')
        
        # 注意：这里已经通过 ORM 逐个设置了，不需要再走 update() 批量
        db.session.commit()
        count = len(leads_to_update)
        
        return jsonify({'success': True, 'updated': count, 'message': f'已更新 {count} 条线索'})
    except Exception as e:
        return jsonify({'success': False, 'error': str(e)}), 500
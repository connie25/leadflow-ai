# routes_review.py - 准入审核相关API
from flask import Blueprint, request, jsonify
import requests
import re
import time
from models import db, Lead, Contact, ApiConfig, CleanHistory
import dns.resolver
from .utils import _current_operator

review_bp = Blueprint('review', __name__)


# ════════════════════════════════════════════
# 验证邮箱
# ════════════════════════════════════════════

EMAIL_REGEX_STRICT = r'^[a-zA-Z0-9]([a-zA-Z0-9._%-]*[a-zA-Z0-9])?@[a-zA-Z0-9]([a-zA-Z0-9.-]*[a-zA-Z0-9])?\.[a-zA-Z]{2,}$'

# 导入清洗历史保存函数
def save_clean_history(lead_id, field_name, old_value, new_value, clean_type, clean_result, error_msg=None):
    """保存清洗历史记录"""
    from models import db, CleanHistory
    _op_id, _op_name = _current_operator()
    history = CleanHistory(
        lead_id=lead_id,
        field_name=field_name,
        old_value=old_value,
        new_value=new_value,
        clean_type=clean_type,
        clean_result=clean_result,
        error_msg=error_msg,
        operator_id=_op_id,
        operator_name=_op_name
    )
    db.session.add(history)
    return history


def verify_whatsapp(phone):
    """验证WhatsApp号码（暂时只做格式校验）"""
    if not phone:
        return {'status': 'empty'}
    
    # 清理号码
    cleaned = re.sub(r'[\s\-\.\(\)]', '', phone)
    
    # 格式校验：+号开头，10-15位数字
    if not cleaned.startswith('+'):
        cleaned = '+' + cleaned
    
    if re.match(r'^\+\d{10,15}$', cleaned):
        return {'status': 'passed', 'detail': '格式正确', 'cleaned': cleaned}
    else:
        return {'status': 'failed', 'detail': '格式错误', 'reason': '号码格式不正确'}
    
def clean_string(s):
    """清洗字符串，去除首尾空格和不可见字符"""
    if not s:
        return ''
    return str(s).strip()


def verify_mx_record(domain):
    """验证域名MX记录"""
    try:
        dns.resolver.resolve(domain, 'MX')
        return True
    except:
        return False


def check_duplicate(email, phone, lead_id):
    """检查是否重复"""
    # 检查邮箱重复
    if email:
        existing = Lead.query.filter(Lead.email == email, Lead.id != lead_id).first()
        if existing:
            return {'is_duplicate': True, 'reason': f'邮箱与ID {existing.id} 重复'}
        
        # 检查客户表
        contact = Contact.query.filter_by(email=email).first()
        if contact:
            return {'is_duplicate': True, 'reason': f'邮箱已存在于客户列表'}
    
    # 检查WhatsApp/手机重复
    if phone:
        cleaned_phone = re.sub(r'[\s\-\.\(\)]', '', phone)
        existing = Lead.query.filter(
            db.or_(Lead.mobile == cleaned_phone, Lead.phone == cleaned_phone),
            Lead.id != lead_id
        ).first()
        if existing:
            return {'is_duplicate': True, 'reason': f'号码与ID {existing.id} 重复'}
    
    return {'is_duplicate': False}


@review_bp.route('/api/leads/verify', methods=['POST'])
def verify_leads():
    """执行校验：邮箱MX验证 + WhatsApp格式 + 去重 + 数据清洗"""
    print('>>> verify_leads from routes_review.py called')
    data = request.get_json()
    lead_ids = data.get('lead_ids', [])
    
    passed = 0
    failed = 0
    
    for lead_id in lead_ids:
        lead = Lead.query.get(lead_id)
        if not lead:
            continue
        
        errors = []
        
        # 1. 邮箱MX记录验证
        email = clean_string(lead.email)
        old_email = email
        if email:
            try:
                domain = email.split('@')[1]
                if verify_mx_record(domain):
                    lead.email_verify_status = 'valid'
                    save_clean_history(lead_id, 'email', old_email, email, 'verify', 'valid')
                else:
                    lead.email_verify_status = 'invalid'
                    errors.append('邮箱MX记录无效')
                    save_clean_history(lead_id, 'email', old_email, email, 'verify', 'invalid', '邮箱MX记录无效')
            except:
                lead.email_verify_status = 'invalid'
                errors.append('邮箱格式错误')
                save_clean_history(lead_id, 'email', old_email, email, 'verify', 'invalid', '邮箱格式错误')
        else:
            lead.email_verify_status = 'valid'  # 空值直接通过
        
         # 2. WhatsApp格式校验
        whatsapp = getattr(lead, 'whatsapp', '') or ''
        print(f'DEBUG lead {lead.id} whatsapp raw: {repr(lead.whatsapp)}')
        whatsapp = clean_string(whatsapp)
        print(f'DEBUG lead {lead.id} whatsapp cleaned: {repr(whatsapp)}')
        if whatsapp:
            cleaned = ''.join(c for c in whatsapp if c.isdigit() or c == '+')
            if cleaned and not cleaned.startswith('+'):
                cleaned = '+' + cleaned
            if cleaned and len(cleaned) >= 8 and len(cleaned) <= 16:
                lead.whatsapp = cleaned
                lead.whatsapp_verify_status = 'valid'
            else:
                lead.whatsapp = cleaned
                lead.whatsapp_verify_status = 'invalid'
                errors.append('WhatsApp格式错误')
        else:
            lead.whatsapp_verify_status = 'valid'
        print(f'DEBUG lead {lead.id} whatsapp_verify_status: {repr(lead.whatsapp_verify_status)}')
        
        # 3. Phone清洗（不校验正确性）
        phone = (lead.phone or '').strip()
        if phone:
            cleaned_phone = ''.join(c for c in phone if c.isdigit() or c == '+' or c == ' ' or c == '-')
            lead.phone = cleaned_phone.strip()
        
        # 4. 去重检测
        if email:
            existing = Lead.query.filter(Lead.email == email, Lead.id != lead_id).first()
            if existing:
                lead.is_duplicate = True
                errors.append('邮箱重复')
            else:
                lead.is_duplicate = False
        else:
            lead.is_duplicate = False
        
        # 5. 社交信息清洗（不校验，只清洗）
        for field in ['linkedin', 'facebook', 'twitter', 'instagram']:
            value = getattr(lead, field, '') or ''
            if value:
                cleaned = clean_social(value)
                setattr(lead, field, cleaned)
        
        # 6. 生日格式清洗
        birthday = getattr(lead, 'birthday', '') or ''
        if birthday:
            lead.birthday = format_birthday(birthday)
        
        # 综合结果
        if errors:
            lead.review_status = 'failed'
            lead.review_reason = '; '.join(errors)
            failed += 1
        else:
            lead.review_status = 'passed'
            lead.review_reason = ''
            passed += 1
    
    db.session.commit()
    
    return jsonify({
        'success': True,
        'passed': passed,
        'failed': failed,
        'message': f'校验完成，通过 {passed} 条，不通过 {failed} 条'
    })


def clean_string(s):
    """去掉左右空格和特殊字符"""
    if not s:
        return ''
    # 去掉左右空格
    s = s.strip()
    # 去掉常见特殊字符
    special_chars = ['@', '#', '!', '*', '&', '^', '%', '$']
    for char in special_chars:
        if s.startswith(char):
            s = s[1:]
        if s.endswith(char):
            s = s[:-1]
    return s.strip()


def clean_social(value):
    """清洗社交账号：去掉空格、@符号等"""
    if not value:
        return ''
    value = value.strip()
    # 去掉开头的@
    if value.startswith('@'):
        value = value[1:]
    # 去掉多余空格
    value = ' '.join(value.split())
    return value


# def format_birthday(birthday):
#     """生日格式化为 YYYY-MM-DD，缺少部分则省略"""
#     import re
    
#     if not birthday:
#         return ''
    
#     birthday = str(birthday).strip()
    
#     # 提取数字
#     numbers = re.findall(r'\d+', birthday)
#     if not numbers:
#         return ''
    
#     year = month = day = None
    
#     # 尝试匹配 YYYY-MM-DD 或 YYYY/MM/DD
#     match = re.match(r'^(\d{4})[/-](\d{1,2})[/-](\d{1,2})$', birthday)
#     if match:
#         year, month, day = match.groups()
    
#     # 尝试匹配 MM-DD-YYYY 或 DD-MM-YYYY
#     if not year:
#         match = re.match(r'^(\d{1,2})[/-](\d{1,2})[/-](\d{4})$', birthday)
#         if match:
#             month, day, year = match.groups()
    
#     # 尝试匹配 YYYYMMDD
#     if not year:
#         match = re.match(r'^(\d{4})(\d{2})(\d{2})$', birthday)
#         if match:
#             year, month, day = match.groups()
    
#     # 尝试匹配 YYYY-MM
#     if not year:
#         match = re.match(r'^(\d{4})[/-](\d{1,2})$', birthday)
#         if match:
#             year, month = match.groups()
    
#     # 尝试匹配 MM-DD
#     if not year and not month:
#         match = re.match(r'^(\d{1,2})[/-](\d{1,2})$', birthday)
#         if match:
#             month, day = match.groups()
    
#     # 只有年份
#     if not year and len(numbers) == 1 and len(numbers[0]) == 4:
#         year = numbers[0]
    
#     # 格式化输出
#     result = ''
#     if year:
#         result = str(year)
#         if month:
#             result += '-' + str(month).zfill(2)
#             if day:
#                 result += '-' + str(day).zfill(2)
#     elif month and day:
#         result = str(month).zfill(2) + '-' + str(day).zfill(2)
    
#     return result

def verify_email_mx(email):
    """MX记录验证"""
    import re
    import dns.resolver
    
    # 格式检查
    pattern = r'^[a-zA-Z0-9]([a-zA-Z0-9._%-]*[a-zA-Z0-9])?@[a-zA-Z0-9]([a-zA-Z0-9.-]*[a-zA-Z0-9])?\.[a-zA-Z]{2,}$'
    if not re.match(pattern, email):
        return False
    
    # MX记录检查
    domain = email.split('@')[1]
    try:
        dns.resolver.resolve(domain, 'MX')
        return True
    except:
        return False


def format_birthday(birthday):
    """生日格式化为 YYYY-MM-DD"""
    import re
    
    if not birthday:
        return ''
    
    birthday = birthday.strip()
    
    # 尝试匹配各种格式
    patterns = [
        (r'^(\d{4})[/-](\d{1,2})[/-](\d{1,2})$', '{0}-{1:02d}-{2:02d}'),  # YYYY-MM-DD 或 YYYY/MM/DD
        (r'^(\d{1,2})[/-](\d{1,2})[/-](\d{4})$', '{2}-{0:02d}-{1:02d}'),  # MM-DD-YYYY 或 DD-MM-YYYY
        (r'^(\d{4})[/-](\d{1,2})$', '{0}-{1:02d}'),  # YYYY-MM
        (r'^(\d{1,2})[/-](\d{1,2})$', '{0:02d}-{1:02d}'),  # MM-DD
        (r'^(\d{4})(\d{2})(\d{2})$', '{0}-{1}-{2}'),  # YYYYMMDD
    ]
    
    for pattern, fmt in patterns:
        match = re.match(pattern, birthday)
        if match:
            groups = [int(g) for g in match.groups()]
            try:
                return fmt.format(*groups)
            except:
                pass
    
    return birthday  # 无法解析，返回原值


@review_bp.route('/api/leads/batch-pass', methods=['POST'])
def batch_pass():
    """批量通过，转入客户列表"""
    data = request.get_json()
    lead_ids = data.get('lead_ids', [])
    
    count = 0
    for lead_id in lead_ids:
        try:
            lead = Lead.query.get(lead_id)
            if not lead:
                continue
            
            # 处理生日格式
            birthday_value = None
            lead_birthday = getattr(lead, 'birthday', '') or ''
            if lead_birthday:
                try:
                    from datetime import datetime
                    birthday_value = datetime.strptime(lead_birthday, '%Y-%m-%d').date()
                except:
                    birthday_value = None

            contact = Contact(
                name=lead.name or '',
                nickname=getattr(lead, 'nickname', '') or '',
                company=lead.company or '',
                title=getattr(lead, 'title', '') or '',
                email=lead.email or '',
                phone=lead.phone or '',
                mobile=getattr(lead, 'mobile', '') or '',
                country=lead.country or '',
                address=getattr(lead, 'address', '') or '',
                website=lead.website or '',
                whatsapp=getattr(lead, 'whatsapp', '') or '',
                linkedin=getattr(lead, 'linkedin', '') or '',
                facebook=getattr(lead, 'facebook', '') or '',
                twitter=getattr(lead, 'twitter', '') or '',
                instagram=getattr(lead, 'instagram', '') or '',
                birthday=birthday_value,
                industry=getattr(lead, 'industry', '') or '',
                product=getattr(lead, 'product', '') or '',
                tags=getattr(lead, 'tags', '') or '',
                notes=getattr(lead, 'notes', '') or '',
                source='lead_pool',
                status='新线索',
                email_valid=1 if getattr(lead, 'email_verify_status', None) == 'valid' else 0
            )
            db.session.add(contact)
            
            # 更新线索状态
            lead.status = 'converted'
            lead.review_status = 'passed'
            count += 1
        except Exception as e:
            print(f'转入失败 lead_id={lead_id}: {e}')
            db.session.rollback()
            return jsonify({'success': False, 'message': str(e)})
    
    db.session.commit()
    
    return jsonify({'success': True, 'count': count})


@review_bp.route('/api/leads/batch-reject', methods=['POST'])
def batch_reject():
    """批量拒绝"""
    data = request.get_json()
    lead_ids = data.get('lead_ids', [])
    reason = data.get('reason', '手动拒绝')
    
    count = 0
    for lead_id in lead_ids:
        lead = Lead.query.get(lead_id)
        if not lead:
            continue
        
        lead.status = 'rejected'
        lead.review_status = 'failed'
        lead.review_reason = reason
        count += 1
    
    db.session.commit()
    
    return jsonify({'success': True, 'count': count})

EMAIL_REGEX_STRICT = r'^[a-zA-Z0-9]([a-zA-Z0-9._%-]*[a-zA-Z0-9])?@[a-zA-Z0-9]([a-zA-Z0-9.-]*[a-zA-Z0-9])?\.[a-zA-Z]{2,}$'

def validate_email_syntax(email):
    """邮箱语法验证"""
    if not isinstance(email, str) or not email.strip():
        return False
    return re.fullmatch(EMAIL_REGEX_STRICT, email.strip()) is not None

def validate_mx_record(domain):
    """验证域名MX记录"""
    try:
        mx_records = dns.resolver.resolve(domain, 'MX')
        return bool(mx_records)
    except:
        return False

def verify_email_full(email):
    """完整邮箱验证：语法+MX"""
    if not email:
        return {'status': 'empty'}
    
    email = email.strip().lower()
    
    # 语法校验
    if not validate_email_syntax(email):
        return {'status': 'failed', 'reason': '格式错误'}
    
    # MX校验
    domain = email.split('@')[1]
    if not validate_mx_record(domain):
        return {'status': 'failed', 'reason': f'域名 {domain} 无MX记录'}
    
    return {'status': 'passed', 'cleaned': email}

# ════════════════════════════════════════════
# ai智能工作台显示没有email和whatsapp的数据
# ════════════════════════════════════════════

@review_bp.route('/api/leads/ai-workspace', methods=['GET'])
def get_ai_workspace_list():
    """获取无联系方式的数据，用于AI补全"""
    page = request.args.get('page', 1, type=int)
    page_size = request.args.get('page_size', 20, type=int)
    
    query = Lead.query.filter(
        Lead.status.in_(['new', 'pending_review']),
        db.or_(Lead.email == None, Lead.email == ''),
        db.or_(Lead.mobile == None, Lead.mobile == '')
    )
    
    total = query.count()
    leads = query.order_by(Lead.created_at.desc()).offset((page - 1) * page_size).limit(page_size).all()
    
    return jsonify({
        'success': True,
        'leads': [{
            'id': l.id,
            'company': l.company or '',
            'country': l.country or '',
            'website': l.website or '',
            'created_at': l.created_at.strftime('%Y-%m-%d') if l.created_at else ''
        } for l in leads],
        'total': total
    })

@review_bp.route('/api/leads/fill-whatsapp', methods=['POST'])
def fill_whatsapp_from_phone():
    """用phone填充空的whatsapp"""
    data = request.get_json()
    lead_ids = data.get('lead_ids', [])
    
    filled_count = 0
    
    for lead_id in lead_ids:
        lead = Lead.query.get(lead_id)
        if not lead:
            continue
        
        whatsapp = getattr(lead, 'whatsapp', '') or ''
        phone = lead.phone or ''
        
        # 如果whatsapp为空且phone有值，用phone填充
        if not whatsapp and phone:
            # 清洗phone，只保留数字和+号
            cleaned = ''.join(c for c in phone if c.isdigit() or c == '+')
            # 如果没有+号，在开头加上
            if cleaned and not cleaned.startswith('+'):
                cleaned = '+' + cleaned
            lead.whatsapp = cleaned
            lead.whatsapp_source = 'f'

            # 保存清洗历史
            save_clean_history(lead_id, 'whatsapp', '', cleaned, 'fill', 'cleaned', '由Phone填充')

            filled_count += 1
    
    db.session.commit()
    
    return jsonify({
        'success': True,
        'count': filled_count,
        'message': f'填充了 {filled_count} 条记录'
    })

@review_bp.route('/api/leads/update-field', methods=['POST'])
def update_lead_field():
    """更新单个字段"""
    data = request.get_json()
    lead_id = data.get('lead_id')
    field = data.get('field')
    value = data.get('value', '')
    
    # 允许编辑的字段
    allowed_fields = ['name', 'email', 'phone', 'whatsapp', 'company', 'country', 'birthday', 'linkedin', 'facebook', 'twitter', 'instagram']
    
    if field not in allowed_fields:
        return jsonify({'success': False, 'message': '不允许编辑该字段'})
    
    lead = Lead.query.get(lead_id)
    if not lead:
        return jsonify({'success': False, 'message': '线索不存在'})
    
    setattr(lead, field, value.strip() if value else '')
    
    # 重置校验状态
    if field == 'email':
        lead.email_verify_status = None
        lead.review_status = 'pending'
        lead.review_reason = ''
    elif field == 'whatsapp':
        lead.whatsapp_verify_status = None
        lead.review_status = 'pending'
        lead.review_reason = ''
    
    db.session.commit()
    
    return jsonify({'success': True, 'message': '保存成功'})

@review_bp.route('/api/leads/review-list', methods=['GET'])
def get_review_list():
    """获取待审核列表"""
    page = request.args.get('page', 1, type=int)
    page_size = request.args.get('page_size', 20, type=int)
    search = request.args.get('search', '')
    filter_status = request.args.get('filter', '')  # 新增
    
    # 基础筛选条件
    base_filter = Lead.status.in_(['new', 'pending_review'])
    has_contact = db.or_(
        db.and_(Lead.email != None, Lead.email != ''),
        db.and_(Lead.mobile != None, Lead.mobile != '')
    )
    
    query = Lead.query.filter(base_filter, has_contact)
    
    # 状态筛选
    if filter_status == 'pending':
        query = query.filter(db.or_(Lead.review_status == None, Lead.review_status == 'pending'))
    elif filter_status == 'passed':
        query = query.filter(Lead.review_status == 'passed')
    elif filter_status == 'failed':
        query = query.filter(Lead.review_status == 'failed')
    elif filter_status == 'confirm':
        query = query.filter(Lead.review_status == 'confirm')
    elif filter_status == 'duplicate':
        query = query.filter(Lead.is_duplicate == True)
    
    if search:
        query = query.filter(
            db.or_(
                Lead.name.ilike(f'%{search}%'),
                Lead.company.ilike(f'%{search}%'),
                Lead.email.ilike(f'%{search}%')
            )
        )
    
    total = query.count()
    leads = query.order_by(Lead.created_at.desc()).offset((page - 1) * page_size).limit(page_size).all()
    
    # 统计 - 只统计待审核列表里的数据（不受筛选影响）
    stats = {
        'pending': Lead.query.filter(base_filter, has_contact, db.or_(Lead.review_status == None, Lead.review_status == 'pending')).count(),
        'passed': Lead.query.filter(base_filter, has_contact, Lead.review_status == 'passed').count(),
        'failed': Lead.query.filter(base_filter, has_contact, Lead.review_status == 'failed').count(),
        'confirm': Lead.query.filter(base_filter, has_contact, Lead.review_status == 'confirm').count(),
        'duplicate': Lead.query.filter(base_filter, has_contact, Lead.is_duplicate == True).count()
    }
    
    return jsonify({
        'success': True,
        'leads': [{
            'id': l.id,
            'name': l.name or '',
            'company': l.company or '',
            'email': l.email or '',
            'phone': l.phone or l.mobile or '',
            'whatsapp': getattr(l, 'whatsapp', '') or '',
            'whatsapp_source': getattr(l, 'whatsapp_source', 'o'),
            'country': l.country or '',
            'birthday': getattr(l, 'birthday', '') or '',
            'linkedin': getattr(l, 'linkedin', '') or '',
            'facebook': getattr(l, 'facebook', '') or '',
            'twitter': getattr(l, 'twitter', '') or '',
            'instagram': getattr(l, 'instagram', '') or '',
            'email_verify_status': getattr(l, 'email_verify_status', None),
            'whatsapp_verify_status': getattr(l, 'whatsapp_verify_status', None),
            'is_duplicate': getattr(l, 'is_duplicate', False),
            'review_status': getattr(l, 'review_status', 'pending'),
            'review_reason': getattr(l, 'review_reason', '')
        } for l in leads],
        'total': total,
        'stats': stats
    })


@review_bp.route('/api/leads/update-field', methods=['POST'])
def update_field():
    """更新单个字段"""
    data = request.get_json()
    lead_id = data.get('lead_id')
    field = data.get('field')
    value = data.get('value', '')
    
    # 允许更新的字段白名单
    allowed_fields = ['name', 'company', 'email', 'phone', 'whatsapp', 'birthday', 
                      'linkedin', 'facebook', 'twitter', 'instagram', 'country', 'address']
    
    if field not in allowed_fields:
        return jsonify({'success': False, 'message': '不允许更新该字段'})
    
    lead = Lead.query.get(lead_id)
    if not lead:
        return jsonify({'success': False, 'message': '线索不存在'})
    
    old_value = getattr(lead, field, '') or ''
    setattr(lead, field, value)
    
    # 修改email或whatsapp时重置校验状态
    if field == 'email':
        lead.email_verify_status = None
        lead.review_status = 'pending'
    elif field == 'whatsapp':
        lead.whatsapp_verify_status = None
        lead.review_status = 'pending'
    
    db.session.commit()
    
    return jsonify({'success': True})

# routes/utils.py
# 公共工具函数 & 常量（Excel解析、数据清洗、字段定义）

import os
import re
import openpyxl
from models import db

from flask import session
from functools import wraps

# ============ 常量 ============

UPLOAD_FOLDER = "uploads"
os.makedirs(UPLOAD_FOLDER, exist_ok=True)

# 内存会话存储（生产环境建议换成 Redis）
SESSION_STORE = {}

STANDARD_FIELDS = [
    {"key": "company",  "label": "公司名称"},
    {"key": "name",     "label": "联系人姓名"},
    {"key": "nickname", "label": "昵称"},
    {"key": "fax",      "label": "传真"},
    {"key": "title",    "label": "职务"},
    {"key": "email",    "label": "邮箱"},
    {"key": "phone",    "label": "电话"},
    {"key": "mobile",   "label": "手机"},
    {"key": "website",  "label": "网站"},
    {"key": "country",  "label": "国家"},
    {"key": "city",     "label": "城市"},
    {"key": "address",  "label": "地址"},
    {"key": "industry", "label": "行业"},
    {"key": "channel",  "label": "渠道来源"},
    {"key": "tags",     "label": "标签"},
    {"key": "product",  "label": "产品"},
    {"key": "notes",    "label": "备注"},
]

# ============ Excel 解析 ============

def parse_excel(filepath):
    """解析 Excel 文件，返回各 Sheet 的表头和预览数据"""
    results = []
    try:
        if filepath.lower().endswith('.xls') and not filepath.lower().endswith('.xlsx'):
            import xlrd
            wb = xlrd.open_workbook(filepath)
            for sheet_name in wb.sheet_names():
                ws = wb.sheet_by_name(sheet_name)
                if ws.nrows == 0:
                    results.append({"sheet_name": sheet_name, "headers": [], "preview": [], "total_rows": 0})
                    continue
                headers = [str(c.value) if c.value else f"列{i+1}" for i, c in enumerate(ws.row(0))]
                preview = []
                for row_idx in range(1, min(6, ws.nrows)):
                    row_data = ws.row(row_idx)
                    preview.append({
                        headers[i]: (str(row_data[i].value) if row_data[i].value else "")
                        for i in range(len(headers)) if i < len(row_data)
                    })
                results.append({
                    "sheet_name": sheet_name,
                    "headers": headers,
                    "preview": preview,
                    "total_rows": ws.nrows - 1
                })
        else:
            wb = openpyxl.load_workbook(filepath, read_only=True, data_only=True)
            for sheet_name in wb.sheetnames:
                ws = wb[sheet_name]
                rows = list(ws.iter_rows(max_row=6, values_only=True))
                if not rows:
                    results.append({"sheet_name": sheet_name, "headers": [], "preview": [], "total_rows": 0})
                    continue
                headers = [str(c) if c else f"列{i+1}" for i, c in enumerate(rows[0])]
                preview = [
                    {headers[i]: (str(row[i]) if row[i] else "") for i in range(len(headers)) if i < len(row)}
                    for row in rows[1:6]
                ]
                results.append({
                    "sheet_name": sheet_name,
                    "headers": headers,
                    "preview": preview,
                    "total_rows": ws.max_row - 1 if ws.max_row else 0
                })
            wb.close()
    except Exception as e:
        print(f"parse_excel 错误: {e}")
        results.append({"sheet_name": "Sheet1", "error": str(e), "headers": [], "preview": [], "total_rows": 0})
    return results


def extract_rows(filepath, sheet_name, mapping):
    """根据字段映射从 Excel 提取数据行"""
    rows = []
    try:
        if filepath.lower().endswith('.xls') and not filepath.lower().endswith('.xlsx'):
            import xlrd
            wb = xlrd.open_workbook(filepath)
            ws = wb.sheet_by_name(sheet_name)
            if ws.nrows < 2:
                return rows
            headers = [str(c.value) for c in ws.row(0)]
            header_to_idx = {h: i for i, h in enumerate(headers)}
            for row_idx in range(1, ws.nrows):
                row_data = ws.row(row_idx)
                record = {}
                for std_field, orig_header in mapping.items():
                    idx = header_to_idx.get(orig_header)
                    record[std_field] = (str(row_data[idx].value) if idx is not None and idx < len(row_data) and row_data[idx].value else "")
                if any(record.values()):
                    rows.append(record)
        else:
            wb = openpyxl.load_workbook(filepath, read_only=True, data_only=True)
            ws = wb[sheet_name]
            all_rows = list(ws.iter_rows(values_only=True))
            if len(all_rows) < 2:
                wb.close()
                return rows
            headers = all_rows[0]
            header_to_idx = {str(h): i for i, h in enumerate(headers)}
            for row in all_rows[1:]:
                record = {}
                for std_field, orig_header in mapping.items():
                    idx = header_to_idx.get(orig_header)
                    record[std_field] = (str(row[idx]) if idx is not None and idx < len(row) and row[idx] else "")
                if any(record.values()):
                    rows.append(record)
            wb.close()
    except Exception as e:
        print(f"extract_rows 错误: {e}")
    return rows

# ============ 数据清洗 ============

def validate_email(email):
    """验证邮箱格式，支持 / ; , 分隔的多邮箱（有一个有效即通过）"""
    if not email:
        return False, "邮箱为空"
    pattern = r'^[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}$'
    emails = [email]
    for sep in ['/', ';', ',']:
        if sep in email:
            emails = [e.strip() for e in email.split(sep) if e.strip()]
            break
    for e in emails:
        if re.match(pattern, e.strip()):
            return True, ""
    return False, "邮箱格式错误"


def clean_record(record):
    """清洗单条记录：邮箱标准化、电话去杂字符、网站补协议"""
    issues = {}
    email = record.get("email", "").strip().lower()
    record["email"] = email
    valid, msg = validate_email(email)
    record["email_valid"] = valid
    if not valid:
        issues["email"] = msg

    phone = record.get("phone", "")
    if phone:
        record["phone"] = re.sub(r'[^\d+\-\s]', '', phone).strip()

    website = record.get("website", "").strip()
    if website and not website.startswith(("http://", "https://")):
        record["website"] = "https://" + website

    record["_field_issues"] = issues
    record["data_quality"] = "; ".join(f"{k}:{v}" for k, v in issues.items()) if issues else ""
    return record


def dedup_within_batch(records):
    """批次内按邮箱去重，标记重复项"""
    seen_emails = {}
    for i, rec in enumerate(records):
        email = rec.get("email", "").strip().lower()
        if not email:
            continue
        if email in seen_emails:
            rec["_batch_dup"] = True
            rec["_batch_dup_type"] = "email"
            rec["_batch_dup_first"] = seen_emails[email]
        else:
            seen_emails[email] = i
            rec["_batch_dup"] = False
    return records

# ════════════════════════════════════════════
# 权限装饰器
# ════════════════════════════════════════════

def login_required(f):
    @wraps(f)
    def decorated(*args, **kwargs):
        if 'user_id' not in session:
            from flask import jsonify
            return jsonify({'success': False, 'message': '请先登录'}), 401
        return f(*args, **kwargs)
    return decorated

def role_required(*roles):
    def decorator(f):
        @wraps(f)
        def decorated(*args, **kwargs):
            if 'user_id' not in session:
                from flask import jsonify
                return jsonify({'success': False, 'message': '请先登录'}), 401
            if session.get('role') not in roles:
                from flask import jsonify
                return jsonify({'success': False, 'message': '权限不足'}), 403
            return f(*args, **kwargs)
        return decorated
    return decorator

def do_send(sender, to, subject, body, body_type, tracking_id=None, max_retries=3) -> dict:
    from alibabacloud_dm20151123.client import Client
    from alibabacloud_dm20151123 import models as dm_models
    import alibabacloud_tea_openapi.models as open_api_models
    from models import db
    import time

    def _get_email_config():
        """从数据库获取生效的邮件配置"""
        rows = db.session.execute(db.text("""
            SELECT config_key, config_value 
            FROM email_service_configs 
            WHERE service_id = 1 AND is_valid = 'Y'
        """)).fetchall()
        return {r.config_key: r.config_value for r in rows}

    def _create_client(config):
        cfg = open_api_models.Config(
            access_key_id=config.get('access_key_id', ''),
            access_key_secret=config.get('access_key_secret', ''),
            endpoint="dm.aliyuncs.com", read_timeout=60000, connect_timeout=10000)
        return Client(cfg)

    # 获取配置
    config = _get_email_config()
    if not config.get('access_key_id') or not config.get('access_key_secret'):
        return {"success": False, "request_id": "", "error": "邮件服务未配置或配置无效", "attempts": 0}

    email_addr, display_name = parse_sender(sender)
    # 如果sender没有别名，用配置里的from_alias
    if not display_name:
        display_name = config.get('from_alias', '')
    reply_to = config.get('reply_to', '') or os.environ.get("MAIL_REPLY_TO", "").strip()
    
    if tracking_id and body_type == "html":
        try: body = add_tracking_pixel(body, tracking_id, request.host)
        except: pass
    
    last_err = ""
    for attempt in range(1, max_retries + 1):
        try:
            client = _create_client(config)
            kw = dict(account_name=email_addr, address_type=1,
                      reply_to_address=False, to_address=to, subject=subject)
            if display_name: kw["from_alias"] = display_name
            if reply_to: kw["reply_to_address"] = True
            if body_type == "html": kw["html_body"] = body
            else: kw["text_body"] = body
            resp = client.single_send_mail(dm_models.SingleSendMailRequest(**kw))
            return {"success": True, "request_id": resp.body.request_id, "error": "", "attempts": attempt}
        except Exception as e:
            last_err = str(e)
            for kw_str, msg in [
                ("InvalidAccountName", "发信地址不存在"), ("Unauthorized", "AccessKey 错误"),
                ("InvalidAccessKeyId", "AccessKey 错误"), ("DailyQuotaExceeded", "今日发送量已达上限"),
                ("InvalidToAddress", "收件人邮箱格式错误"),
            ]:
                if kw_str in last_err:
                    return {"success": False, "request_id": "", "error": msg, "attempts": attempt}
            if attempt < max_retries: time.sleep(5)
    return {"success": False, "request_id": "", "error": last_err[:120], "attempts": max_retries}

def _current_operator():
    """
    返回 (operator_id, operator_name) 元组。没登录时返回 (None, None)。
    取 session 里的 user_id + nickname（同 _log_operation 的逻辑）。
    """
    from flask import session
    uid = session.get('user_id')
    if not uid:
        return None, None
    name = session.get('nickname') or session.get('user_name') or ''
    if not name:
        # 从 users 表查一次
        try:
            from models import db
            row = db.session.execute(
                db.text("SELECT nickname, name, email FROM users WHERE id = :uid"),
                {'uid': uid}
            ).fetchone()
            if row:
                name = row[0] or row[1] or row[2] or f'user_{uid}'
        except Exception:
            name = f'user_{uid}'
    return uid, name

def _log_operation(entity, entity_type, operation, changes=None, source=''):
    
    """
    记录实体操作日志。失败不抛错。
    
    :param entity: Lead / Contact 对象
    :param entity_type: 'lead' / 'contact'
    :param operation: 'create' / 'update' / 'delete'
    :param changes: update 时的变更字典
    :param source: 操作入口标识
    """
    print(f'[LOG] _log_operation called: {entity_type}/{operation}/id={getattr(entity,"id",None)}')
    try:
        from models import OperationLog, db
        from flask import session
        log = OperationLog(
            entity_type=entity_type,
            entity_id=entity.id,
            entity_company=getattr(entity, 'company', '') or '',
            operation=operation,
            operator_id=session.get('user_id'),
            operator_name=_get_operator_name(session.get('user_id')),
            snapshot=OperationLog.make_snapshot(entity, entity_type),
            changes=changes,
            source=source,
        )
        db.session.add(log)
        # 不 commit，由上层 route 统一 commit
    except Exception:
        import traceback
        traceback.print_exc()

def _log_operation_raw(entity_type, entity_id, operation, entity_company='', changes=None, snapshot=None, source=''):
    """
    裸 SQL 路径的日志记录（不要求 ORM entity 对象）。失败不抛错。
    用于 email_template 等没有 ORM model 的实体。
    """
    print(f'[LOG] _log_operation_raw called: {entity_type}/{operation}/id={entity_id}')
    try:
        from models import OperationLog, db
        from flask import session
        log = OperationLog(
            entity_type=entity_type,
            entity_id=entity_id,
            entity_company=entity_company or '',
            operation=operation,
            operator_id=session.get('user_id'),
            operator_name=_get_operator_name(session.get('user_id')),
            snapshot=snapshot,
            changes=changes,
            source=source,
        )
        db.session.add(log)
    except Exception:
        import traceback
        traceback.print_exc()

def _get_operator_name(user_id):
    """根据 user_id 从 users 表查 nickname。没登录或查不到时返回默认值。"""
    if not user_id:
        return '系统'
    try:
        row = db.session.execute(
            db.text("SELECT nickname, name, email FROM users WHERE id = :uid"),
            {'uid': user_id}
        ).fetchone()
        if row:
            return row[0] or row[1] or row[2] or f'user_{user_id}'
    except Exception:
        pass
    return f'user_{user_id}'

def call_gemini(prompt, model_name=None, max_retries=None):
    """
    统一的 Gemini 调用入口。返回字符串，失败返回 None。
    model_name / max_retries 不传时从 system_configs 读。
    """
    if model_name is None:
        model_name = get_system_config('gemini_model', 'gemini-2.5-flash-lite')
    if max_retries is None:
        try:
            max_retries = int(get_system_config('gemini_max_retries', '2'))
        except (ValueError, TypeError):
            max_retries = 2

    try:
        from .routes_ocr import get_gemini_config
        import google.generativeai as genai
        
        api_key = get_gemini_config()
        if not api_key:
            print('[call_gemini] ❌ 没有配置 Gemini API key')
            return None
        
        genai.configure(api_key=api_key)
        model = genai.GenerativeModel(model_name)
        
        for attempt in range(max_retries + 1):
            try:
                response = model.generate_content(prompt)
                return response.text
            except Exception as e:
                print(f'[call_gemini] 第 {attempt+1} 次调用失败: {e}')
                if attempt >= max_retries:
                    return None
    except Exception as e:
        import traceback
        traceback.print_exc()
        return None
    
# 内存缓存（启动时初始化，写操作后刷新）
_SYSTEM_CONFIG_CACHE = {}

def _refresh_system_configs():
    """从数据库重载所有配置到内存缓存"""
    global _SYSTEM_CONFIG_CACHE
    try:
        from models import db, SystemConfig
        rows = SystemConfig.query.all()
        _SYSTEM_CONFIG_CACHE = {r.config_key: (r.config_value or '') for r in rows}
    except Exception as e:
        import traceback
        traceback.print_exc()

def get_system_config(key, default=None):
    """从缓存读配置。读到空串时返回 default。"""
    if not _SYSTEM_CONFIG_CACHE:
        _refresh_system_configs()
    val = _SYSTEM_CONFIG_CACHE.get(key)
    if val is None or val == '':
        return default
    return val


def _log_operation_raw(entity_type, entity_id, operation, entity_company='', changes=None, snapshot=None, source=''):
    """
    裸 SQL 路径的日志记录（不要求 ORM entity 对象）。失败不抛错。
    用于 email_template 等没有 ORM model 的实体。
    """
    print(f'[LOG] _log_operation_raw called: {entity_type}/{operation}/id={entity_id}')
    try:
        from models import OperationLog, db
        from flask import session
        log = OperationLog(
            entity_type=entity_type,
            entity_id=entity_id,
            entity_company=entity_company or '',
            operation=operation,
            operator_id=session.get('user_id'),
            operator_name=_get_operator_name(session.get('user_id')),
            snapshot=snapshot,
            changes=changes,
            source=source,
        )
        db.session.add(log)
        # 不 commit，由上层 route 统一 commit
    except Exception:
        import traceback
        traceback.print_exc()

def auto_update_contact_status_to_contacted(email):
    """
    发邮件后,如果这个邮箱对应 contacts 表里某个状态为「新线索」的客户,
    自动改为「已联系」。其他状态不动。失败不抛错。
    """
    if not email:
        return
    try:
        from models import Contact, db
        contact = Contact.query.filter_by(email=email).first()
        if not contact:
            return
        if contact.status != '新线索':
            return  # 只改新线索状态,其他不动
        old_status = contact.status
        contact.status = '已联系'
        # 写日志
        _log_operation(contact, 'contact', 'update',
                       changes={'status': {'old': old_status, 'new': '已联系'}},
                       source='email_send_auto')
        # 不 commit,由上层统一 commit
    except Exception:
        import traceback
        traceback.print_exc()
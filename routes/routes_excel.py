# routes/cleaner_excel.py
# 线索清洗导入流程：上传 → 字段映射 → 预览 → 执行导入

from flask import session
import re
import os
import uuid
import openpyxl
import traceback
from io import BytesIO
from datetime import datetime
from flask import Blueprint, request, jsonify, send_file
from models import db, Lead, ImportBatch
from .utils import (
    SESSION_STORE, UPLOAD_FOLDER, STANDARD_FIELDS,
    parse_excel, extract_rows, clean_record, dedup_within_batch, validate_email
)
from .utils import _current_operator

cleaner_bp = Blueprint("cleaner", __name__)


excel_cache = {}
SESSION_STORE = {}


# ────────────────────────────────────────────
# 截取太长的字段
# ────────────────────────────────────────────

def truncate(val, length=200):
    if not val:
        return val
    val = str(val).replace('&nbsp;', ' ').strip()
    return val[:length] if len(val) > length else val

# ────────────────────────────────────────────
# 清理 HTML 实体和多余空格
# ────────────────────────────────────────────

def clean_text(val):
    if not val:
        return val
    val = val.replace('&nbsp;', ' ').replace('&amp;', '&').replace('&lt;', '<').replace('&gt;', '>')
    return re.sub(r'\s+', ' ', val).strip()

# ────────────────────────────────────────────
# 步骤 1：上传文件
# ────────────────────────────────────────────
@cleaner_bp.route("/api/cleaner/upload", methods=["POST"])
def cleaner_upload():
    """接收 Excel 文件，解析 Sheet 结构，返回表头和预览"""
    try:
        files = request.files.getlist("files") or request.files.getlist("files[]")
        if not files or all(f.filename == '' for f in files):
            return jsonify({"success": False, "error": "没有上传文件"}), 400

        session_id = str(uuid.uuid4())
        SESSION_STORE[session_id] = {"files": [], "status": "uploaded"}
        result_files = []

        for f in files:
            if not f.filename or not f.filename.lower().endswith((".xlsx", ".xls")):
                continue
            ext = os.path.splitext(f.filename)[1].lower()
            safe_name = f"file_{uuid.uuid4().hex[:8]}{ext}"
            tmp_path = os.path.join(UPLOAD_FOLDER, f"tmp_{session_id[:8]}_{safe_name}")
            f.save(tmp_path)

            parsed = parse_excel(tmp_path)
            SESSION_STORE[session_id]["files"].append({
                "name": f.filename,
                "path": tmp_path,
                "parsed": parsed
            })
            result_files.append({"name": f.filename, "sheets": parsed})

        if not SESSION_STORE[session_id]["files"]:
            return jsonify({"success": False, "error": "没有有效的 Excel 文件"}), 400

        return jsonify({
            "success": True,
            "session_id": session_id,
            "files": result_files,
            "standard_fields": STANDARD_FIELDS
        })
    except Exception as e:
        return jsonify({"success": False, "error": str(e)}), 500


# ────────────────────────────────────────────
# 步骤 2（可选）：获取标准字段定义
# ────────────────────────────────────────────
@cleaner_bp.route("/api/cleaner/fields", methods=["GET"])
def get_standard_fields():
    return jsonify({"success": True, "fields": STANDARD_FIELDS})


# ────────────────────────────────────────────
# 步骤 3：数据预清洗预览
# ────────────────────────────────────────────
@cleaner_bp.route("/api/cleaner/preview", methods=["POST"])
def cleaner_preview():
    """根据字段映射提取并清洗数据，返回分页预览 + 质量统计"""
    try:
        body = request.json
        session_id = body.get("session_id")
        mappings = body.get("mappings", {})
        page = int(body.get("page", 1))
        page_size = int(body.get("page_size", 50))

        sess = SESSION_STORE.get(session_id)
        if not sess:
            return jsonify({"success": False, "error": "会话已过期"}), 400

        all_rows = []
        for file_info in sess["files"]:
            fname = file_info["name"]
            fpath = file_info.get("path", "")
            for sheet in file_info["parsed"]:
                if sheet.get("error"):
                    continue
                map_key = f"{fname}|{sheet['sheet_name']}"
                sheet_mapping = mappings.get(map_key, {})
                if not sheet_mapping:
                    continue
                recs = extract_rows(fpath, sheet["sheet_name"], sheet_mapping)
                for rec in recs:
                    rec["_source"] = map_key
                all_rows.extend(recs)

        cleaned = [clean_record(r) for r in all_rows]
        cleaned = dedup_within_batch(cleaned)

        sess["preview_data"] = cleaned
        sess["filename"] = ','.join([f["name"] for f in sess["files"]])
        sess["status"] = "previewed"

        issues = {"email_invalid": 0, "phone_invalid": 0, "dup_batch": 0, "no_email": 0}
        for rec in cleaned:
            if not rec.get("email"):
                issues["no_email"] += 1
            elif not rec.get("email_valid"):
                issues["email_invalid"] += 1
            if rec.get("_batch_dup"):
                issues["dup_batch"] += 1

        total = len(cleaned)
        start = (page - 1) * page_size
        page_data = cleaned[start: start + page_size]

        return jsonify({
            "success": True,
            "total": total,
            "page": page,
            "page_size": page_size,
            "total_pages": (total + page_size - 1) // page_size,
            "issues": issues,
            "records": page_data
        })
    except Exception as e:
        traceback.print_exc()
        return jsonify({"success": False, "error": str(e)}), 500

# ────────────────────────────────────────────
# 步骤 4：执行导入
# ────────────────────────────────────────────
@cleaner_bp.route('/api/cleaner/import', methods=['POST'])
def import_leads():
    """将预览数据写入数据库，支持 standard / new_only / all 三种模式"""
    data = request.json
    session_id = data.get('session_id')
    mode = data.get('mode', 'standard')

    sess = SESSION_STORE.get(session_id)
    if not sess or "preview_data" not in sess:
        return jsonify({'success': False, 'error': '会话已过期，请重新上传'})

    rows = sess['preview_data']
    batch_id = str(uuid.uuid4())[:18]

    new_count = update_count = duplicate_count = error_count = 0
    row_details = []
    batch_emails = set()

    for i, row in enumerate(rows, 1):
        email = row.get('email', '').strip().lower()
        email_valid = row.get('email_valid', False)
        name = row.get('name', '')

        detail = {'row_num': i, 'name': name, 'email': email, 'status': 'imported', 'error_message': ''}

        if mode == 'standard':
            if not email:
                detail.update(status='error', error_message='邮箱为空', row_data=row)
                error_count += 1
                row_details.append(detail)
                continue
            if not email_valid:
                detail.update(status='error', error_message='邮箱格式无效', row_data=row)
                error_count += 1
                row_details.append(detail)
                continue
            if email in batch_emails:
                detail.update(status='duplicate', error_message='批次内重复', row_data=row)
                duplicate_count += 1
                row_details.append(detail)
                continue
            if Lead.query.filter_by(email=email).first():
                detail.update(status='duplicate', error_message='数据库已存在', row_data=row)
                duplicate_count += 1
                row_details.append(detail)
                continue

        elif mode == 'new_only':
            if email:
                if email in batch_emails:
                    detail.update(status='duplicate', error_message='批次内重复', row_data=row)
                    duplicate_count += 1
                    row_details.append(detail)
                    continue
                if Lead.query.filter_by(email=email).first():
                    detail.update(status='duplicate', error_message='数据库已存在', row_data=row)
                    duplicate_count += 1
                    row_details.append(detail)
                    continue

        product = clean_text(row.get('product'))

        # mode == 'all'：不做校验直接写入
        lead = Lead(
            name=name, email=email,
            phone=row.get('phone'), mobile=row.get('mobile'),
            company=row.get('company'), country=row.get('country'),
            city=row.get('city'), address=row.get('address'),
            website=row.get('website'), industry=row.get('industry'),
            channel=row.get('channel') or row.get('source'),
            product=truncate(product, 200),
            tags=truncate(row.get('tags'), 200),
            notes=truncate(row.get('notes'), 500),
            title=row.get('title'),
            status='new',
            email_status='valid' if email_valid else 'pending',
            data_quality=row.get('data_quality', ''),
            import_batch=batch_id,
            source_type='excel'
        )
        owner_id=session.get('user_id', 1),
        created_by=session.get('user_id', 1)
        db.session.add(lead)
        if email:
            batch_emails.add(email)
        detail.update(status='imported', row_data=row)
        new_count += 1
        row_details.append(detail)

    db.session.commit()

    # 写入行详情日志
    _save_row_details(batch_id, row_details)
    db.session.commit()

    # 写入批次汇总
    _save_batch_log(batch_id, sess, mode, len(rows), new_count, update_count, duplicate_count, error_count)

    # 清理临时文件 & 会话
    _cleanup_session(session_id, sess)

    return jsonify({
        'success': True,
        'batch_id': batch_id,
        'new_count': new_count,
        'update_count': update_count,
        'duplicate_count': duplicate_count,
        'error_count': error_count,
        # 兼容旧字段名
        'imported': new_count,
        'updated': update_count,
        'duplicated': duplicate_count,
        'skipped_invalid': error_count,
    })


# ────────────────────────────────────────────
# 内部辅助函数
# ────────────────────────────────────────────

def _save_row_details(batch_id, row_details):
    for detail in row_details:
        row = detail.get('row_data', {})
        db.session.execute(
            db.text("""
                INSERT INTO import_log_details
                (`batch_code`, `row_num`, `status`, `error_message`,
                 `company`, `name`, `nickname`, `fax`, `title`, `email`,
                 `phone`, `mobile`, `website`, `country`, `city`, `address`,
                 `industry`, `channel`, `tags`, `product`, `notes`)
                VALUES
                (:batch_code, :row_num, :status, :error_message,
                 :company, :name, :nickname, :fax, :title, :email,
                 :phone, :mobile, :website, :country, :city, :address,
                 :industry, :channel, :tags, :product, :notes)
            """),
            {
                'batch_code': batch_id,
                'row_num': detail['row_num'],
                'status': detail['status'],
                'error_message': detail['error_message'],
                'company': row.get('company', ''), 'name': row.get('name', ''),
                'nickname': row.get('nickname', ''), 'fax': row.get('fax', ''),
                'title': row.get('title', ''), 'email': row.get('email', ''),
                'phone': row.get('phone', ''), 'mobile': row.get('mobile', ''),
                'website': row.get('website', ''), 'country': row.get('country', ''),
                'city': row.get('city', ''), 'address': row.get('address', ''),
                'industry': row.get('industry', ''), 'channel': row.get('channel', ''),
                'tags': row.get('tags', ''), 'product': row.get('product', ''),
                'notes': row.get('notes', '')
            }
        )


def _save_batch_log(batch_id, sess, mode, total, new_count, update_count, duplicate_count, error_count):
    _op_id, _op_name = _current_operator()
    batch_log = ImportBatch(
        batch_code=batch_id,
        source_type='excel',
        total_count=total,
        success_count=new_count + update_count,
        skip_count=duplicate_count + error_count,
        file_name=sess.get('filename', ''),
        operator_id=_op_id,
        operator_name=_op_name
    )
    for attr, val in [('import_mode', mode), ('new_count', new_count),
                      ('update_count', update_count), ('duplicate_count', duplicate_count),
                      ('error_count', error_count)]:
        if hasattr(ImportBatch, attr):
            setattr(batch_log, attr, val)
    db.session.add(batch_log)
    db.session.commit()


def _cleanup_session(session_id, sess):
    if session_id in SESSION_STORE:
        for file_info in sess.get("files", []):
            tmp_path = file_info.get("path")
            if tmp_path and os.path.exists(tmp_path):
                try:
                    os.remove(tmp_path)
                except Exception:
                    pass
        del SESSION_STORE[session_id]

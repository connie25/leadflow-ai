# routes/customs.py
from flask import session
import os
import uuid
import openpyxl
import traceback
from flask import Blueprint, request, jsonify
from models import db
from .utils import SESSION_STORE, UPLOAD_FOLDER, parse_excel,_current_operator
from datetime import datetime, timedelta
from models import ImportBatch
import traceback

def _s(v):
    if v is None:
        return ''
    return str(v).strip()

customs_bp = Blueprint("customs", __name__)

excel_cache = {}
SESSION_STORE = {}

# 字段映射：Excel列名 -> 数据库字段
CUSTOMS_FIELDS = [
    {"key": "trade_date",      "label": "日期"},
    {"key": "import_country",  "label": "进口国/地区"},
    {"key": "buyer",           "label": "采购商"},
    {"key": "export_country",  "label": "销售国/地区"},
    {"key": "supplier",        "label": "供应商"},
    {"key": "origin_country",  "label": "原产国/地区"},
    {"key": "hs_code",         "label": "HS编码"},
    {"key": "product_desc",    "label": "产品描述"},
    {"key": "trade_type",      "label": "贸易类型"},
    {"key": "quantity",        "label": "数量"},
    {"key": "amount",          "label": "金额"},
    {"key": "weight",          "label": "重量"},
    {"key": "detail_info",     "label": "详单信息"},
]

def excel_date_to_str(val):
    """Excel日期序列号转字符串"""
    if not val:
        return ''
    try:
        # 尝试直接解析字符串日期
        if isinstance(val, str) and not val.strip().isdigit():
            return val.strip()
        # Excel序列号转换（1900年1月1日为基准）
        n = int(float(val))
        dt = datetime(1899, 12, 30) + timedelta(days=n)
        return dt.strftime('%Y-%m-%d')
    except:
        return str(val)


def dedup_within_batch(records):
    seen = set()
    result = []
    for rec in records:
        key = (
            _s(rec.get('trade_date')),
            _s(rec.get('buyer')),
            _s(rec.get('supplier')),
            _s(rec.get('hs_code')),
            _s(rec.get('quantity')),
            _s(rec.get('weight')),
        )

        if key in seen:
            rec['_batch_dup'] = True
        else:
            seen.add(key)
            rec['_batch_dup'] = False
        result.append(rec)
    return result


def dedup_with_db(records):
    """与数据库对比去重"""
    for rec in records:
        if rec.get('_batch_dup'):
            continue
        try:
            row = db.session.execute(db.text("""
                SELECT id FROM customs 
                WHERE trade_date=:d AND buyer=:b AND supplier=:s 
                AND hs_code=:h AND quantity=:q AND weight=:w LIMIT 1
            """), {
                'd': _s(rec.get('trade_date')),
                'b': _s(rec.get('buyer')),
                's': _s(rec.get('supplier')),
                'h': _s(rec.get('hs_code')),
                'q': _s(rec.get('quantity')),
                'w': _s(rec.get('weight')),
            }).fetchone()
            rec['_db_dup'] = row is not None
        except Exception:
            rec['_db_dup'] = False
    return records


@customs_bp.route('/api/customs/upload', methods=['POST'])
def customs_upload():
    """上传 Excel，返回 sheet 结构"""
    try:
        files = request.files.getlist('files') or request.files.getlist('files[]')
        if not files or all(f.filename == '' for f in files):
            return jsonify({'success': False, 'error': '没有上传文件'}), 400

        session_id = str(uuid.uuid4())
        SESSION_STORE[session_id] = {'files': [], 'status': 'uploaded'}
        

        for f in files:
            if not f.filename or not f.filename.lower().endswith(('.xlsx', '.xls')):
                continue
            ext = os.path.splitext(f.filename)[1].lower()
            tmp_path = os.path.join(UPLOAD_FOLDER, f'customs_{session_id[:8]}_{uuid.uuid4().hex[:6]}{ext}')
            f.save(tmp_path)
            parsed = parse_excel(tmp_path)
            SESSION_STORE[session_id]['files'].append({'name': f.filename, 'path': tmp_path, 'parsed': parsed})


        if not SESSION_STORE[session_id]['files']:
            return jsonify({'success': False, 'error': '没有有效的 Excel 文件'}), 400
        
        SESSION_STORE[session_id]['filename'] = ','.join([f.filename for f in files if f.filename])

        return jsonify({
            'success': True,
            'session_id': session_id,
            'files': [{'name': f['name'], 'sheets': f['parsed']} for f in SESSION_STORE[session_id]['files']],
            'fields': CUSTOMS_FIELDS
        })
    except Exception as e:
        traceback.print_exc()
        return jsonify({'success': False, 'error': str(e)}), 500


@customs_bp.route('/api/customs/preview', methods=['POST'])
def customs_preview():
    """预览+去重分析"""
    try:
        body = request.json or {}
        session_id = body.get('session_id')
        mappings = body.get('mappings', {})
        page = int(body.get('page', 1))
        page_size = int(body.get('page_size', 50))

        sess = SESSION_STORE.get(session_id)
        if not sess:
            return jsonify({'success': False, 'error': '会话已过期'}), 400

        from .utils import extract_rows
        all_rows = []
        for file_info in sess['files']:
            for sheet in file_info['parsed']:
                if sheet.get('error'):
                    continue
                map_key = f"{file_info['name']}|{sheet['sheet_name']}"
                sheet_mapping = mappings.get(map_key, {})
                if not sheet_mapping:
                    continue
                recs = extract_rows(file_info['path'], sheet['sheet_name'], sheet_mapping)
                all_rows.extend(recs)

        for rec in all_rows:
            rec['trade_date'] = excel_date_to_str(rec.get('trade_date', ''))
            all_rows = dedup_within_batch(all_rows)
            all_rows = dedup_with_db(all_rows)

        sess['preview_data'] = all_rows

        stats = {
            'total': len(all_rows),
            'batch_dup': sum(1 for r in all_rows if r.get('_batch_dup')), 
            'db_dup': sum(1 for r in all_rows if r.get('_db_dup')),
            'new': sum(1 for r in all_rows if not r.get('_batch_dup') and not r.get('_db_dup')),
        }

        total = len(all_rows)
        start = (page - 1) * page_size
        page_data = all_rows[start: start + page_size]

        return jsonify({
            'success': True,
            'stats': stats,
            'total': total,
            'page': page,
            'page_size': page_size,
            'total_pages': (total + page_size - 1) // page_size,
            'records': page_data
        })
    except Exception as e:
        traceback.print_exc()
        return jsonify({'success': False, 'error': str(e)}), 500


@customs_bp.route('/api/customs/import', methods=['POST'])
def customs_import():
    """执行导入，跳过两种重复"""
    try:
        body = request.json or {}
        session_id = body.get('session_id')
        sess = SESSION_STORE.get(session_id)
        if not sess or 'preview_data' not in sess:
            return jsonify({'success': False, 'error': '会话已过期'}), 400

        rows = sess['preview_data']
        print(f'DEBUG total rows: {len(rows)}')
        print(f'DEBUG batch_dup count: {sum(1 for r in rows if r.get("_batch_dup"))}')
        print(f'DEBUG db_dup count: {sum(1 for r in rows if r.get("_db_dup"))}')

        batch_id = str(uuid.uuid4())[:18]
        new_count = batch_dup = db_dup = error_count = 0

        for idx, rec in enumerate(rows):
            row_num = idx + 1
            row_status = 'imported'
            row_error = ''
            
            if rec.get('_batch_dup'):
                batch_dup += 1
                row_status = 'duplicate'
                row_error = '批次内重复'
            elif rec.get('_db_dup'):
                db_dup += 1
                row_status = 'duplicate'
                row_error = '数据库已存在'
            else:
                try:
                    # 写 leads
                    db.session.execute(db.text("""
                        INSERT IGNORE INTO leads
                        (company, name, email, phone, website, country, industry, source_type,
                         product, notes, status, email_status, import_batch, owner_id, created_by)
                        VALUES
                        (:company, :name, :email, :phone, :website, :country, :industry, 'customs',
                         :product, :notes, 'new', 'pending', :batch_id, :owner_id, :created_by)
                    """), {
                        'company': _s(rec.get('buyer')) or _s(rec.get('supplier')),
                        'name':     '',
                        'email':    '',
                        'phone':    '',
                        'website':  '',
                        'country': _s(rec.get('import_country')) or _s(rec.get('export_country')),
                        'industry': '',
                        'product':  _s(rec.get('product_desc')),
                        'notes':    f"HS:{_s(rec.get('hs_code'))} 供应商:{_s(rec.get('supplier'))} 金额:{_s(rec.get('amount'))}",
                        'batch_id': batch_id,
                        'owner_id': session.get('user_id', 1),
                        'created_by': session.get('user_id', 1)
                    })
                    
                    # 写 customs
                    db.session.execute(db.text("""
                        INSERT INTO customs
                        (trade_date, import_country, buyer, export_country, supplier,
                        origin_country, hs_code, product_desc, trade_type,
                        quantity, amount, weight, detail_info)
                        VALUES
                        (:trade_date, :import_country, :buyer, :export_country, :supplier,
                        :origin_country, :hs_code, :product_desc, :trade_type,
                        :quantity, :amount, :weight, :detail_info)
                    """), {
                        'trade_date': rec.get('trade_date') or None,
                        'import_country': _s(rec.get('import_country')),
                        'buyer': _s(rec.get('buyer')),
                        'export_country': _s(rec.get('export_country')),
                        'supplier': _s(rec.get('supplier')),
                        'origin_country': _s(rec.get('origin_country')),
                        'hs_code': _s(rec.get('hs_code')),
                        'product_desc': _s(rec.get('product_desc')),
                        'trade_type': _s(rec.get('trade_type')),
                        'quantity': parse_number(rec.get('quantity')),
                        'amount': parse_number(rec.get('amount')),
                        'weight': parse_number(rec.get('weight')),
                        'detail_info': _s(rec.get('detail_info'))
                    })
                    
                    new_count += 1
                except Exception as e:
                    import traceback
                    traceback.print_exc()
                    error_count += 1
                    row_status = 'error'
                    row_error = str(e)[:500]
            
            # 写 import_log_details（无论什么状态都记）
            try:
                db.session.execute(db.text("""
                    INSERT INTO import_log_details
                    (batch_code, row_num, status, error_message, company, country,
                    product, notes, filename, created_at,
                    hs_code, supplier, origin_country, trade_type, quantity, amount, weight,
                    trade_date, export_country, detail_info)
                    VALUES
                    (:batch_code, :row_num, :status, :error_message, :company, :country,
                    :product, :notes, :filename, NOW(),
                    :hs_code, :supplier, :origin_country, :trade_type, :quantity, :amount, :weight,
                    :trade_date, :export_country, :detail_info)
                """), {
                    'batch_code': batch_id,
                    'row_num': row_num,
                    'status': row_status,
                    'error_message': row_error,
                    'company': _s(rec.get('buyer')) or _s(rec.get('supplier')),
                    'country': _s(rec.get('import_country')) or _s(rec.get('export_country')),
                    'product': _s(rec.get('product_desc')),
                    'notes': '',
                    'filename': _s(sess.get('filename')),
                    'hs_code': _s(rec.get('hs_code')),
                    'supplier': _s(rec.get('supplier')),
                    'origin_country': _s(rec.get('origin_country')),
                    'trade_type':  _s(rec.get('trade_type')),
                    'quantity': str(rec.get('quantity', '')),
                    'amount': str(rec.get('amount', '')),
                    'weight': str(rec.get('weight', '')),
                    'trade_date': str(rec.get('trade_date', '')),
                    'export_country': _s(rec.get('export_country')),
                    'detail_info':  _s(rec.get('detail_info'))
                })
            except Exception as e:
                import traceback
                traceback.print_exc()


        # 写 import_batch
        _op_id, _op_name = _current_operator()
        batch_log = ImportBatch(
            batch_code=batch_id,
            source_type='customs',
            total_count=len(rows),
            success_count=new_count,
            skip_count=batch_dup + db_dup,
            file_name=sess.get('filename', ''),
            operator_id=_op_id,
            operator_name=_op_name
        )
        db.session.add(batch_log)
        db.session.commit()

        # 清理会话
        for f in sess.get('files', []):
            try:
                if os.path.exists(f['path']):
                    os.remove(f['path'])
            except Exception:
                pass
        del SESSION_STORE[session_id]

        return jsonify({
            'success': True,
            'new_count': new_count,
            'batch_dup': batch_dup,
            'db_dup': db_dup,
            'error_count': error_count
        })
    except Exception as e:
        import traceback
        traceback.print_exc()
        return jsonify({'success': False, 'error': str(e)}), 500


def parse_number(val):
    """提取字符串中的数字"""
    if val is None or val == '' or val == '-':
        return 0
    s = str(val).strip()
    import re
    m = re.search(r'[\d.]+', s)
    if not m:
        return 0
    try:
        return float(m.group())
    except:
        return 0


@customs_bp.route('/api/customs', methods=['GET'])
def get_customs():
    """查询海关数据列表"""
    try:
        page = int(request.args.get('page', 1))
        page_size = min(int(request.args.get('page_size', 50)), 200)
        search = request.args.get('search', '').strip()
        hs_code = request.args.get('hs_code', '').strip()

        where = ['1=1']
        params = {}
        if search:
            where.append('(buyer LIKE :s OR supplier LIKE :s OR product_desc LIKE :s)')
            params['s'] = f'%{search}%'
        if hs_code:
            where.append('hs_code = :hs')
            params['hs'] = hs_code

        where_sql = ' AND '.join(where)
        total = db.session.execute(db.text(f'SELECT COUNT(*) FROM customs WHERE {where_sql}'), params).scalar()
        rows = db.session.execute(db.text(f"""
            SELECT * FROM customs WHERE {where_sql}
            ORDER BY id DESC LIMIT :limit OFFSET :offset
        """), {**params, 'limit': page_size, 'offset': (page - 1) * page_size}).fetchall()

        return jsonify({
            'success': True,
            'total': total,
            'page': page,
            'page_size': page_size,
            'data': [dict(r._mapping) for r in rows]
        })
    except Exception as e:
        traceback.print_exc()
        return jsonify({'success': False, 'error': str(e)}), 500

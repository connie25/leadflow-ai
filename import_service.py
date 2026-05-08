"""
MyMailBot - Excel导入清洗后端服务
功能：文件验证、字段映射、数据预清洗、处理选项、确认导入
"""

from flask import Flask, request, jsonify
from flask_cors import CORS
import pandas as pd
import re
import os
import uuid
from datetime import datetime
from werkzeug.utils import secure_filename
import json

app = Flask(__name__)
CORS(app)

# 配置
UPLOAD_FOLDER = 'uploads'
ALLOWED_EXTENSIONS = {'xlsx', 'xls', 'csv'}
os.makedirs(UPLOAD_FOLDER, exist_ok=True)

# 临时存储上传的数据（生产环境用Redis）
upload_cache = {}

# 系统字段定义
SYSTEM_FIELDS = [
    {'key': 'email', 'label': '邮箱', 'required': True},
    {'key': 'name', 'label': '姓名', 'required': False},
    {'key': 'nickname', 'label': '昵称', 'required': False},
    {'key': 'company', 'label': '公司', 'required': False},
    {'key': 'title', 'label': '职位', 'required': False},
    {'key': 'country', 'label': '国家', 'required': False},
    {'key': 'address', 'label': '地址', 'required': False},
    {'key': 'phone', 'label': '电话', 'required': False},
    {'key': 'mobile', 'label': '手机', 'required': False},
    {'key': 'whatsapp', 'label': 'WhatsApp', 'required': False},
    {'key': 'website', 'label': '网站', 'required': False},
    {'key': 'industry', 'label': '行业', 'required': False},
    {'key': 'product', 'label': '产品', 'required': False},
    {'key': 'tags', 'label': '标签', 'required': False},
    {'key': 'notes', 'label': '备注', 'required': False},
    {'key': 'source', 'label': '来源', 'required': False},
]

def allowed_file(filename):
    return '.' in filename and filename.rsplit('.', 1)[1].lower() in ALLOWED_EXTENSIONS

def validate_email(email):
    """验证邮箱格式"""
    if not email or pd.isna(email):
        return False
    pattern = r'^[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}$'
    return bool(re.match(pattern, str(email).strip()))

def clean_email(email):
    """清洗邮箱"""
    if not email or pd.isna(email):
        return None
    email = str(email).strip().lower()
    # 移除多余空格
    email = re.sub(r'\s+', '', email)
    return email if validate_email(email) else None

def clean_phone(phone):
    """清洗电话号码"""
    if not phone or pd.isna(phone):
        return None
    phone = str(phone).strip()
    # 只保留数字和+号
    phone = re.sub(r'[^\d+\-\s]', '', phone)
    phone = re.sub(r'\s+', ' ', phone).strip()
    return phone if phone else None

def clean_text(text):
    """清洗普通文本"""
    if not text or pd.isna(text):
        return None
    text = str(text).strip()
    # 移除多余空格
    text = re.sub(r'\s+', ' ', text)
    return text if text else None

def auto_map_fields(columns):
    """自动映射字段"""
    mapping = {}
    column_lower = {col: col.lower().strip() for col in columns}
    
    # 映射规则
    rules = {
        'email': ['email', 'e-mail', '邮箱', '邮件', 'mail'],
        'name': ['name', '姓名', '名字', 'fullname', 'full name', '联系人'],
        'nickname': ['nickname', '昵称', 'nick'],
        'company': ['company', '公司', '公司名', '公司名称', 'organization', 'org'],
        'title': ['title', '职位', '职称', 'position', 'job title', 'job'],
        'country': ['country', '国家', 'nation'],
        'address': ['address', '地址', 'addr'],
        'phone': ['phone', '电话', 'tel', 'telephone'],
        'mobile': ['mobile', '手机', 'cell', 'cellphone'],
        'whatsapp': ['whatsapp', 'wa', 'what'],
        'website': ['website', '网站', 'web', 'url', 'site'],
        'industry': ['industry', '行业', '领域'],
        'product': ['product', '产品', 'products'],
        'tags': ['tags', '标签', 'tag', 'label'],
        'notes': ['notes', '备注', 'note', 'remark', 'remarks', '说明'],
        'source': ['source', '来源', 'from', 'channel'],
    }
    
    for sys_field, keywords in rules.items():
        for col, col_low in column_lower.items():
            if col_low in keywords or any(kw in col_low for kw in keywords):
                if sys_field not in mapping.values():
                    mapping[col] = sys_field
                    break
    
    return mapping

def analyze_data_quality(df, mapping):
    """分析数据质量"""
    total = len(df)
    issues = []
    
    # 检查邮箱
    email_col = None
    for col, field in mapping.items():
        if field == 'email':
            email_col = col
            break
    
    if email_col:
        valid_emails = df[email_col].apply(lambda x: validate_email(x)).sum()
        invalid_emails = total - valid_emails
        if invalid_emails > 0:
            issues.append({
                'type': 'invalid_email',
                'count': int(invalid_emails),
                'message': f'{invalid_emails} 条记录的邮箱格式无效'
            })
        
        # 检查重复邮箱
        duplicates = df[email_col].dropna().duplicated().sum()
        if duplicates > 0:
            issues.append({
                'type': 'duplicate_email',
                'count': int(duplicates),
                'message': f'{duplicates} 条记录的邮箱重复'
            })
    
    # 检查空值
    empty_rows = df.isnull().all(axis=1).sum()
    if empty_rows > 0:
        issues.append({
            'type': 'empty_row',
            'count': int(empty_rows),
            'message': f'{empty_rows} 条空记录'
        })
    
    return {
        'total': total,
        'issues': issues,
        'quality_score': max(0, 100 - len(issues) * 10)
    }

# ========== API接口 ==========

@app.route('/api/import/upload', methods=['POST'])
def upload_file():
    """步骤1：上传文件验证"""
    if 'file' not in request.files:
        return jsonify({'success': False, 'message': '没有上传文件'}), 400
    
    file = request.files['file']
    if file.filename == '':
        return jsonify({'success': False, 'message': '没有选择文件'}), 400
    
    if not allowed_file(file.filename):
        return jsonify({'success': False, 'message': '不支持的文件格式，请上传 xlsx/xls/csv 文件'}), 400
    
    try:
        # 生成唯一ID
        batch_id = str(uuid.uuid4())[:8]
        filename = secure_filename(file.filename)
        filepath = os.path.join(UPLOAD_FOLDER, f"{batch_id}_{filename}")
        file.save(filepath)
        
        # 读取文件
        if filename.endswith('.csv'):
            df = pd.read_csv(filepath, encoding='utf-8', on_bad_lines='skip')
        else:
            df = pd.read_excel(filepath)
        
        # 获取列名和预览数据
        columns = df.columns.tolist()
        preview = df.head(5).fillna('').to_dict('records')
        
        # 自动映射字段
        auto_mapping = auto_map_fields(columns)
        
        # 存入缓存
        upload_cache[batch_id] = {
            'filepath': filepath,
            'filename': filename,
            'columns': columns,
            'row_count': len(df),
            'df': df,
            'mapping': auto_mapping,
            'created_at': datetime.now().isoformat()
        }
        
        return jsonify({
            'success': True,
            'data': {
                'batch_id': batch_id,
                'filename': filename,
                'row_count': len(df),
                'columns': columns,
                'preview': preview,
                'auto_mapping': auto_mapping,
                'system_fields': SYSTEM_FIELDS
            }
        })
    
    except Exception as e:
        return jsonify({'success': False, 'message': f'文件解析失败: {str(e)}'}), 500

@app.route('/api/import/<batch_id>/mapping', methods=['POST'])
def save_mapping(batch_id):
    """步骤2：保存字段映射"""
    if batch_id not in upload_cache:
        return jsonify({'success': False, 'message': '批次不存在或已过期'}), 404
    
    data = request.json
    mapping = data.get('mapping', {})
    
    # 验证必须有邮箱映射
    if 'email' not in mapping.values():
        return jsonify({'success': False, 'message': '必须映射邮箱字段'}), 400
    
    upload_cache[batch_id]['mapping'] = mapping
    
    return jsonify({'success': True, 'message': '映射已保存'})

@app.route('/api/import/<batch_id>/preview', methods=['GET'])
def preview_clean(batch_id):
    """步骤3：数据预清洗预览"""
    if batch_id not in upload_cache:
        return jsonify({'success': False, 'message': '批次不存在或已过期'}), 404
    
    cache = upload_cache[batch_id]
    df = cache['df'].copy()
    mapping = cache['mapping']
    
    # 应用映射并清洗
    cleaned_data = []
    issues_detail = []
    
    for idx, row in df.iterrows():
        record = {'_row': idx + 2}  # Excel行号从2开始（1是表头）
        row_issues = []
        
        for col, field in mapping.items():
            value = row.get(col)
            
            if field == 'email':
                cleaned = clean_email(value)
                if value and not cleaned:
                    row_issues.append(f'邮箱格式无效: {value}')
                record[field] = cleaned
            elif field in ['phone', 'mobile', 'whatsapp']:
                record[field] = clean_phone(value)
            else:
                record[field] = clean_text(value)
        
        cleaned_data.append(record)
        if row_issues:
            issues_detail.append({'row': idx + 2, 'issues': row_issues})
    
    # 统计
    valid_count = sum(1 for r in cleaned_data if r.get('email'))
    invalid_count = len(cleaned_data) - valid_count
    
    # 检查重复
    emails = [r['email'] for r in cleaned_data if r.get('email')]
    duplicate_count = len(emails) - len(set(emails))
    
    return jsonify({
        'success': True,
        'data': {
            'preview': cleaned_data[:20],  # 只返回前20条预览
            'statistics': {
                'total': len(cleaned_data),
                'valid': valid_count,
                'invalid': invalid_count,
                'duplicate': duplicate_count
            },
            'issues': issues_detail[:50]  # 只返回前50条问题
        }
    })

@app.route('/api/import/<batch_id>/options', methods=['POST'])
def save_options(batch_id):
    """步骤4：保存处理选项"""
    if batch_id not in upload_cache:
        return jsonify({'success': False, 'message': '批次不存在或已过期'}), 404
    
    data = request.json
    options = {
        'skip_invalid_email': data.get('skip_invalid_email', True),
        'skip_duplicate': data.get('skip_duplicate', True),
        'update_existing': data.get('update_existing', False),
        'default_source': data.get('default_source', ''),
        'default_tags': data.get('default_tags', ''),
    }
    
    upload_cache[batch_id]['options'] = options
    
    return jsonify({'success': True, 'message': '选项已保存'})

@app.route('/api/import/<batch_id>/confirm', methods=['GET'])
def confirm_preview(batch_id):
    """步骤5：确认导入预览"""
    if batch_id not in upload_cache:
        return jsonify({'success': False, 'message': '批次不存在或已过期'}), 404
    
    cache = upload_cache[batch_id]
    df = cache['df']
    mapping = cache['mapping']
    options = cache.get('options', {})
    
    # 模拟处理统计
    total = len(df)
    
    # 计算会导入多少条
    valid_emails = 0
    for idx, row in df.iterrows():
        email_col = None
        for col, field in mapping.items():
            if field == 'email':
                email_col = col
                break
        if email_col and validate_email(row.get(email_col)):
            valid_emails += 1
    
    skip_count = total - valid_emails
    import_count = valid_emails
    
    return jsonify({
        'success': True,
        'data': {
            'batch_id': batch_id,
            'filename': cache['filename'],
            'statistics': {
                'total': total,
                'will_import': import_count,
                'will_skip': skip_count
            },
            'options': options
        }
    })

@app.route('/api/import/<batch_id>/execute', methods=['POST'])
def execute_import(batch_id):
    """步骤6：执行导入"""
    if batch_id not in upload_cache:
        return jsonify({'success': False, 'message': '批次不存在或已过期'}), 404
    
    cache = upload_cache[batch_id]
    df = cache['df']
    mapping = cache['mapping']
    options = cache.get('options', {})
    
    success_count = 0
    skip_count = 0
    errors = []
    
    # 这里应该写入数据库，现在只是模拟
    for idx, row in df.iterrows():
        try:
            record = {}
            for col, field in mapping.items():
                value = row.get(col)
                if field == 'email':
                    record[field] = clean_email(value)
                elif field in ['phone', 'mobile', 'whatsapp']:
                    record[field] = clean_phone(value)
                else:
                    record[field] = clean_text(value)
            
            # 添加默认值
            if options.get('default_source'):
                record['source'] = options['default_source']
            if options.get('default_tags'):
                record['tags'] = options['default_tags']
            
            # 验证邮箱
            if not record.get('email'):
                if options.get('skip_invalid_email', True):
                    skip_count += 1
                    continue
            
            # TODO: 写入数据库
            # db.insert('contacts', record)
            
            success_count += 1
            
        except Exception as e:
            errors.append({'row': idx + 2, 'error': str(e)})
            skip_count += 1
    
    # 清理缓存
    if batch_id in upload_cache:
        filepath = upload_cache[batch_id].get('filepath')
        if filepath and os.path.exists(filepath):
            os.remove(filepath)
        del upload_cache[batch_id]
    
    return jsonify({
        'success': True,
        'data': {
            'batch_id': batch_id,
            'success_count': success_count,
            'skip_count': skip_count,
            'errors': errors[:10]  # 只返回前10条错误
        }
    })

@app.route('/api/import/system-fields', methods=['GET'])
def get_system_fields():
    """获取系统字段列表"""
    return jsonify({
        'success': True,
        'data': SYSTEM_FIELDS
    })

if __name__ == '__main__':
    print("=" * 50)
    print("MyMailBot Excel导入清洗服务")
    print("=" * 50)
    print("API接口:")
    print("  POST /api/import/upload          - 上传文件")
    print("  POST /api/import/{id}/mapping    - 保存字段映射")
    print("  GET  /api/import/{id}/preview    - 预清洗预览")
    print("  POST /api/import/{id}/options    - 保存处理选项")
    print("  GET  /api/import/{id}/confirm    - 确认导入预览")
    print("  POST /api/import/{id}/execute    - 执行导入")
    print("=" * 50)
    app.run(host='0.0.0.0', port=5001, debug=True)

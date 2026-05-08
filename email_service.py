"""
智能客获系统 - 邮件发送后端服务
支持：单封发送、批量发送、模板管理、发送历史、邮箱验证等功能
"""

import os
import re
import smtplib
import time
import uuid
import json
import threading
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
from email.mime.application import MIMEApplication
from email.header import Header
from datetime import datetime
from functools import wraps

from flask import Flask, request, jsonify, send_file
from flask_cors import CORS
from flask_sqlalchemy import SQLAlchemy
import pandas as pd

# ============== 应用初始化 ==============
app = Flask(__name__)
CORS(app)

# 配置
app.config['SECRET_KEY'] = os.environ.get('SECRET_KEY', 'mymailbot-secret-key-2026')
app.config['SQLALCHEMY_DATABASE_URI'] = os.environ.get('DATABASE_URL', 'sqlite:///email_service.db')
app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False
app.config['UPLOAD_FOLDER'] = 'uploads'
app.config['MAX_CONTENT_LENGTH'] = 16 * 1024 * 1024  # 16MB

db = SQLAlchemy(app)

# 确保上传目录存在
os.makedirs(app.config['UPLOAD_FOLDER'], exist_ok=True)


# ============== 数据模型 ==============
class SmtpAccount(db.Model):
    """SMTP发件账户"""
    __tablename__ = 'smtp_accounts'
    
    id = db.Column(db.Integer, primary_key=True)
    key = db.Column(db.String(50), unique=True, nullable=False)
    name = db.Column(db.String(100), nullable=False)
    email = db.Column(db.String(200), nullable=False)
    smtp_server = db.Column(db.String(200), nullable=False)
    smtp_port = db.Column(db.Integer, default=465)
    username = db.Column(db.String(200), nullable=False)
    password = db.Column(db.String(200), nullable=False)
    use_ssl = db.Column(db.Boolean, default=True)
    is_active = db.Column(db.Boolean, default=True)
    daily_limit = db.Column(db.Integer, default=500)
    created_at = db.Column(db.DateTime, default=datetime.now)
    
    def to_dict(self):
        return {
            'id': self.id,
            'key': self.key,
            'name': self.name,
            'email': self.email,
            'display': f"{self.name} <{self.email}>",
            'smtp_server': self.smtp_server,
            'smtp_port': self.smtp_port,
            'use_ssl': self.use_ssl,
            'is_active': self.is_active,
            'daily_limit': self.daily_limit
        }


class EmailTemplate(db.Model):
    """邮件模板"""
    __tablename__ = 'email_templates'
    
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(200), nullable=False)
    subject = db.Column(db.String(500), nullable=False)
    body = db.Column(db.Text, nullable=False)
    body_type = db.Column(db.String(20), default='plain')
    is_active = db.Column(db.Boolean, default=True)
    use_count = db.Column(db.Integer, default=0)
    created_at = db.Column(db.DateTime, default=datetime.now)
    updated_at = db.Column(db.DateTime, default=datetime.now, onupdate=datetime.now)
    
    def to_dict(self):
        return {
            'id': self.id,
            'name': self.name,
            'subject': self.subject,
            'body': self.body,
            'body_type': self.body_type,
            'is_active': self.is_active,
            'use_count': self.use_count,
            'created_at': self.created_at.strftime('%Y-%m-%d %H:%M:%S'),
            'updated_at': self.updated_at.strftime('%Y-%m-%d %H:%M:%S')
        }


class SendHistory(db.Model):
    """发送历史"""
    __tablename__ = 'send_history'
    
    id = db.Column(db.Integer, primary_key=True)
    uuid = db.Column(db.String(36), unique=True, default=lambda: str(uuid.uuid4()))
    type = db.Column(db.String(20), nullable=False)
    sender_key = db.Column(db.String(50))
    sender_email = db.Column(db.String(200))
    to_email = db.Column(db.String(200))
    cc = db.Column(db.String(500))
    subject = db.Column(db.String(500))
    template_id = db.Column(db.Integer, db.ForeignKey('email_templates.id'))
    status = db.Column(db.String(20))
    error_message = db.Column(db.Text)
    batch_id = db.Column(db.String(36))
    created_at = db.Column(db.DateTime, default=datetime.now)
    
    template = db.relationship('EmailTemplate', backref='send_history')
    
    def to_dict(self):
        return {
            'id': self.id,
            'uuid': self.uuid,
            'type': self.type,
            'sender_email': self.sender_email,
            'to_email': self.to_email,
            'cc': self.cc,
            'subject': self.subject,
            'template_name': self.template.name if self.template else None,
            'status': self.status,
            'error_message': self.error_message,
            'batch_id': self.batch_id,
            'created_at': self.created_at.strftime('%Y-%m-%d %H:%M:%S')
        }


class BatchTask(db.Model):
    """批量发送任务"""
    __tablename__ = 'batch_tasks'
    
    id = db.Column(db.Integer, primary_key=True)
    uuid = db.Column(db.String(36), unique=True, default=lambda: str(uuid.uuid4()))
    batch_name = db.Column(db.String(200))
    sender_key = db.Column(db.String(50), nullable=False)
    template_id = db.Column(db.Integer, db.ForeignKey('email_templates.id'))
    total_count = db.Column(db.Integer, default=0)
    success_count = db.Column(db.Integer, default=0)
    failed_count = db.Column(db.Integer, default=0)
    current_index = db.Column(db.Integer, default=0)
    status = db.Column(db.String(20), default='pending')
    error_message = db.Column(db.Text)
    recipients_data = db.Column(db.Text)
    created_at = db.Column(db.DateTime, default=datetime.now)
    started_at = db.Column(db.DateTime)
    completed_at = db.Column(db.DateTime)
    
    template = db.relationship('EmailTemplate', backref='batch_tasks')
    
    def to_dict(self):
        return {
            'id': self.id,
            'uuid': self.uuid,
            'batch_name': self.batch_name,
            'sender_key': self.sender_key,
            'template_name': self.template.name if self.template else None,
            'total_count': self.total_count,
            'success_count': self.success_count,
            'failed_count': self.failed_count,
            'current_index': self.current_index,
            'progress': round(self.current_index / self.total_count * 100, 1) if self.total_count > 0 else 0,
            'status': self.status,
            'error_message': self.error_message,
            'created_at': self.created_at.strftime('%Y-%m-%d %H:%M:%S'),
            'started_at': self.started_at.strftime('%Y-%m-%d %H:%M:%S') if self.started_at else None,
            'completed_at': self.completed_at.strftime('%Y-%m-%d %H:%M:%S') if self.completed_at else None
        }


# ============== 工具函数 ==============
def validate_email(email):
    """验证邮箱格式"""
    pattern = r'^[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}$'
    return re.match(pattern, str(email)) is not None


def replace_placeholders(text, data):
    """替换模板中的 {{key}} 占位符"""
    if not text:
        return text
    for key, value in data.items():
        placeholder = '{{' + str(key) + '}}'
        text = text.replace(placeholder, str(value) if value else '')
    # 清理未替换的占位符
    text = re.sub(r'\{\{[^}]+\}\}', '', text)
    return text


def get_smtp_connection(account):
    """获取SMTP连接"""
    if account.use_ssl:
        server = smtplib.SMTP_SSL(account.smtp_server, account.smtp_port, timeout=30)
    else:
        server = smtplib.SMTP(account.smtp_server, account.smtp_port, timeout=30)
        server.starttls()
    server.login(account.username, account.password)
    return server


def send_email_core(account, to_email, subject, body, body_type='plain', cc=None):
    """核心邮件发送函数"""
    try:
        msg = MIMEMultipart()
        msg['From'] = f"{account.name} <{account.email}>"
        msg['To'] = to_email
        msg['Subject'] = Header(subject, 'utf-8')
        
        if cc:
            msg['Cc'] = ', '.join(cc) if isinstance(cc, list) else cc
        
        msg.attach(MIMEText(body, body_type, 'utf-8'))
        
        server = get_smtp_connection(account)
        recipients = [to_email]
        if cc:
            recipients.extend(cc if isinstance(cc, list) else [c.strip() for c in cc.split(',')])
        
        server.sendmail(account.email, recipients, msg.as_string())
        server.quit()
        return True, "发送成功"
        
    except smtplib.SMTPAuthenticationError:
        return False, "SMTP认证失败"
    except smtplib.SMTPRecipientsRefused:
        return False, f"收件人被拒绝: {to_email}"
    except smtplib.SMTPException as e:
        return False, f"SMTP错误: {str(e)}"
    except Exception as e:
        return False, f"发送失败: {str(e)}"


def process_batch_async(task_id):
    """异步处理批量发送"""
    with app.app_context():
        task = BatchTask.query.get(task_id)
        if not task:
            return
        
        task.status = 'running'
        task.started_at = datetime.now()
        db.session.commit()
        
        account = SmtpAccount.query.filter_by(key=task.sender_key, is_active=True).first()
        template = EmailTemplate.query.get(task.template_id)
        
        if not account or not template:
            task.status = 'failed'
            task.error_message = '账户或模板不存在'
            db.session.commit()
            return
        
        try:
            recipients = json.loads(task.recipients_data)
        except:
            task.status = 'failed'
            task.error_message = '收件人数据解析失败'
            db.session.commit()
            return
        
        for i, r in enumerate(recipients):
            db.session.refresh(task)
            if task.status == 'cancelled':
                break
            
            email = r.get('email', '').strip()
            if not email or not validate_email(email):
                task.failed_count += 1
                task.current_index = i + 1
                db.session.add(SendHistory(
                    type='batch', sender_key=account.key, sender_email=account.email,
                    to_email=email, subject=template.subject, template_id=template.id,
                    status='failed', error_message='邮箱无效', batch_id=task.uuid
                ))
                db.session.commit()
                continue
            
            placeholders = {
                'nickname': r.get('nickname', r.get('name', '')),
                'name': r.get('name', ''),
                'company': r.get('company', ''),
                'email': email,
                'date': datetime.now().strftime('%Y-%m-%d')
            }
            
            subject = replace_placeholders(template.subject, placeholders)
            body = replace_placeholders(template.body, placeholders)
            
            success, message = send_email_core(account, email, subject, body, template.body_type)
            
            if success:
                task.success_count += 1
            else:
                task.failed_count += 1
            
            task.current_index = i + 1
            db.session.add(SendHistory(
                type='batch', sender_key=account.key, sender_email=account.email,
                to_email=email, subject=subject, template_id=template.id,
                status='success' if success else 'failed',
                error_message=None if success else message, batch_id=task.uuid
            ))
            db.session.commit()
            
            if i < len(recipients) - 1:
                time.sleep(3)  # 间隔发送
        
        if task.status != 'cancelled':
            task.status = 'completed'
        task.completed_at = datetime.now()
        template.use_count += task.success_count
        db.session.commit()


# ============== API 路由 ==============

# ----- 发件账户 -----
@app.route('/api/email/senders', methods=['GET'])
def get_senders():
    accounts = SmtpAccount.query.filter_by(is_active=True).all()
    return jsonify({'success': True, 'data': [a.to_dict() for a in accounts]})


@app.route('/api/email/senders', methods=['POST'])
def create_sender():
    data = request.json
    required = ['key', 'name', 'email', 'smtp_server', 'username', 'password']
    for f in required:
        if not data.get(f):
            return jsonify({'success': False, 'message': f'缺少: {f}'}), 400
    
    if SmtpAccount.query.filter_by(key=data['key']).first():
        return jsonify({'success': False, 'message': '账户标识已存在'}), 400
    
    account = SmtpAccount(
        key=data['key'], name=data['name'], email=data['email'],
        smtp_server=data['smtp_server'], smtp_port=data.get('smtp_port', 465),
        username=data['username'], password=data['password'],
        use_ssl=data.get('use_ssl', True), daily_limit=data.get('daily_limit', 500)
    )
    db.session.add(account)
    db.session.commit()
    return jsonify({'success': True, 'data': account.to_dict()})


@app.route('/api/email/senders/<key>/test', methods=['POST'])
def test_sender(key):
    account = SmtpAccount.query.filter_by(key=key).first()
    if not account:
        return jsonify({'success': False, 'message': '账户不存在'}), 404
    try:
        server = get_smtp_connection(account)
        server.quit()
        return jsonify({'success': True, 'message': 'SMTP连接成功'})
    except Exception as e:
        return jsonify({'success': False, 'message': str(e)}), 400


# ----- 邮件模板 -----
@app.route('/api/email/templates', methods=['GET'])
def get_templates():
    templates = EmailTemplate.query.filter_by(is_active=True).order_by(EmailTemplate.updated_at.desc()).all()
    return jsonify({'success': True, 'data': [t.to_dict() for t in templates]})


@app.route('/api/email/templates/<int:tid>', methods=['GET'])
def get_template(tid):
    t = EmailTemplate.query.get(tid)
    if not t:
        return jsonify({'success': False, 'message': '模板不存在'}), 404
    return jsonify({'success': True, 'data': t.to_dict()})


@app.route('/api/email/templates', methods=['POST'])
def create_template():
    data = request.json
    if not all([data.get('name'), data.get('subject'), data.get('body')]):
        return jsonify({'success': False, 'message': '名称、主题、正文必填'}), 400
    
    t = EmailTemplate(name=data['name'], subject=data['subject'], body=data['body'],
                      body_type=data.get('body_type', 'plain'))
    db.session.add(t)
    db.session.commit()
    return jsonify({'success': True, 'data': t.to_dict()})


@app.route('/api/email/templates/<int:tid>', methods=['PUT'])
def update_template(tid):
    t = EmailTemplate.query.get(tid)
    if not t:
        return jsonify({'success': False, 'message': '模板不存在'}), 404
    
    data = request.json
    if data.get('name'): t.name = data['name']
    if data.get('subject'): t.subject = data['subject']
    if data.get('body'): t.body = data['body']
    if data.get('body_type'): t.body_type = data['body_type']
    db.session.commit()
    return jsonify({'success': True, 'data': t.to_dict()})


@app.route('/api/email/templates/<int:tid>', methods=['DELETE'])
def delete_template(tid):
    t = EmailTemplate.query.get(tid)
    if not t:
        return jsonify({'success': False, 'message': '模板不存在'}), 404
    t.is_active = False
    db.session.commit()
    return jsonify({'success': True, 'message': '删除成功'})


# ----- 单封发送 -----
@app.route('/api/email/send', methods=['POST'])
def send_single():
    data = request.json
    required = ['sender', 'to_email', 'subject', 'body']
    for f in required:
        if not data.get(f):
            return jsonify({'success': False, 'message': f'缺少: {f}'}), 400
    
    if not validate_email(data['to_email']):
        return jsonify({'success': False, 'message': '邮箱格式无效'}), 400
    
    account = SmtpAccount.query.filter_by(key=data['sender'], is_active=True).first()
    if not account:
        return jsonify({'success': False, 'message': '发件账户不存在'}), 400
    
    placeholders = {
        'nickname': data.get('nickname', ''),
        'company': data.get('company', ''),
        'email': data['to_email'],
        'date': datetime.now().strftime('%Y-%m-%d')
    }
    subject = replace_placeholders(data['subject'], placeholders)
    body = replace_placeholders(data['body'], placeholders)
    
    cc = [c.strip() for c in data.get('cc', '').split(',') if c.strip()] or None
    
    success, message = send_email_core(account, data['to_email'], subject, body,
                                        data.get('body_type', 'plain'), cc)
    
    history = SendHistory(
        type='single', sender_key=account.key, sender_email=account.email,
        to_email=data['to_email'], cc=data.get('cc'), subject=subject,
        template_id=data.get('template_id'),
        status='success' if success else 'failed',
        error_message=None if success else message
    )
    db.session.add(history)
    db.session.commit()
    
    if success:
        return jsonify({'success': True, 'message': message, 'data': history.to_dict()})
    return jsonify({'success': False, 'message': message}), 500


# ----- 批量发送 -----
@app.route('/api/email/batch/upload', methods=['POST'])
def upload_recipients():
    if 'file' not in request.files:
        return jsonify({'success': False, 'message': '没有上传文件'}), 400
    
    file = request.files['file']
    if not file.filename.lower().endswith(('.xlsx', '.xls')):
        return jsonify({'success': False, 'message': '请上传Excel文件'}), 400
    
    try:
        df = pd.read_excel(file)
        
        # 查找email列
        email_col = None
        for col in ['email', 'Email', 'EMAIL', '邮箱', '邮件']:
            if col in df.columns:
                email_col = col
                break
        
        if not email_col:
            return jsonify({'success': False, 'message': '文件必须包含email列'}), 400
        
        # 重命名列
        col_map = {email_col: 'email'}
        for col in ['name', 'Name', '姓名', 'nickname', '昵称']:
            if col in df.columns:
                col_map[col] = 'nickname'
                break
        for col in ['company', 'Company', '公司']:
            if col in df.columns:
                col_map[col] = 'company'
                break
        
        df = df.rename(columns=col_map)
        df = df[df['email'].notna() & (df['email'] != '')]
        df['email'] = df['email'].astype(str).str.strip()
        
        valid_df = df[df['email'].apply(validate_email)]
        recipients = valid_df.fillna('').to_dict('records')
        
        return jsonify({
            'success': True,
            'data': {
                'total': len(recipients),
                'invalid_count': len(df) - len(valid_df),
                'preview': recipients[:10],
                'recipients': recipients
            }
        })
    except Exception as e:
        return jsonify({'success': False, 'message': f'解析失败: {str(e)}'}), 500


@app.route('/api/email/batch/start', methods=['POST'])
def start_batch():
    data = request.json
    required = ['sender', 'template_id', 'recipients']
    for f in required:
        if not data.get(f):
            return jsonify({'success': False, 'message': f'缺少: {f}'}), 400
    
    account = SmtpAccount.query.filter_by(key=data['sender'], is_active=True).first()
    template = EmailTemplate.query.get(data['template_id'])
    
    if not account:
        return jsonify({'success': False, 'message': '发件账户不存在'}), 400
    if not template:
        return jsonify({'success': False, 'message': '模板不存在'}), 400
    if not data['recipients']:
        return jsonify({'success': False, 'message': '收件人为空'}), 400
    
    task = BatchTask(
        batch_name=data.get('batch_name', f"批量发送 {datetime.now().strftime('%Y/%m/%d %H:%M')}"),
        sender_key=data['sender'],
        template_id=data['template_id'],
        total_count=len(data['recipients']),
        recipients_data=json.dumps(data['recipients'], ensure_ascii=False)
    )
    db.session.add(task)
    db.session.commit()
    
    thread = threading.Thread(target=process_batch_async, args=(task.id,))
    thread.daemon = True
    thread.start()
    
    return jsonify({'success': True, 'message': '任务已启动', 'data': task.to_dict()})


@app.route('/api/email/batch/test', methods=['POST'])
def test_batch():
    data = request.json
    if not all([data.get('sender'), data.get('template_id'), data.get('recipients')]):
        return jsonify({'success': False, 'message': '缺少必要参数'}), 400
    
    account = SmtpAccount.query.filter_by(key=data['sender'], is_active=True).first()
    template = EmailTemplate.query.get(data['template_id'])
    
    if not account or not template:
        return jsonify({'success': False, 'message': '账户或模板不存在'}), 400
    
    r = data['recipients'][0]
    email = r.get('email', '').strip()
    
    if not validate_email(email):
        return jsonify({'success': False, 'message': f'邮箱无效: {email}'}), 400
    
    placeholders = {
        'nickname': r.get('nickname', r.get('name', '')),
        'company': r.get('company', ''),
        'email': email,
        'date': datetime.now().strftime('%Y-%m-%d')
    }
    subject = replace_placeholders(template.subject, placeholders)
    body = replace_placeholders(template.body, placeholders)
    
    success, message = send_email_core(account, email, subject, body, template.body_type)
    return jsonify({'success': success, 'message': message, 'data': {'email': email, 'subject': subject}})


@app.route('/api/email/batch/<task_uuid>/status', methods=['GET'])
def get_batch_status(task_uuid):
    task = BatchTask.query.filter_by(uuid=task_uuid).first()
    if not task:
        return jsonify({'success': False, 'message': '任务不存在'}), 404
    return jsonify({'success': True, 'data': task.to_dict()})


@app.route('/api/email/batch/<task_uuid>/cancel', methods=['POST'])
def cancel_batch(task_uuid):
    task = BatchTask.query.filter_by(uuid=task_uuid).first()
    if not task:
        return jsonify({'success': False, 'message': '任务不存在'}), 404
    if task.status not in ['pending', 'running']:
        return jsonify({'success': False, 'message': '任务已完成'}), 400
    task.status = 'cancelled'
    db.session.commit()
    return jsonify({'success': True, 'message': '已取消'})


@app.route('/api/email/batch/<task_uuid>/results', methods=['GET'])
def get_batch_results(task_uuid):
    task = BatchTask.query.filter_by(uuid=task_uuid).first()
    if not task:
        return jsonify({'success': False, 'message': '任务不存在'}), 404
    
    history = SendHistory.query.filter_by(batch_id=task_uuid).order_by(SendHistory.created_at).all()
    return jsonify({'success': True, 'data': {'task': task.to_dict(), 'results': [h.to_dict() for h in history]}})


@app.route('/api/email/batch/<task_uuid>/retry-failed', methods=['POST'])
def retry_failed(task_uuid):
    task = BatchTask.query.filter_by(uuid=task_uuid).first()
    if not task or task.status != 'completed':
        return jsonify({'success': False, 'message': '任务不存在或未完成'}), 400
    
    failed = SendHistory.query.filter_by(batch_id=task_uuid, status='failed').all()
    if not failed:
        return jsonify({'success': False, 'message': '没有失败的邮件'}), 400
    
    recipients = [{'email': h.to_email} for h in failed]
    new_task = BatchTask(
        batch_name=f"{task.batch_name} (重试)",
        sender_key=task.sender_key,
        template_id=task.template_id,
        total_count=len(recipients),
        recipients_data=json.dumps(recipients, ensure_ascii=False)
    )
    db.session.add(new_task)
    db.session.commit()
    
    thread = threading.Thread(target=process_batch_async, args=(new_task.id,))
    thread.daemon = True
    thread.start()
    
    return jsonify({'success': True, 'message': '重试已启动', 'data': new_task.to_dict()})


# ----- 历史与统计 -----
@app.route('/api/email/history', methods=['GET'])
def get_history():
    page = request.args.get('page', 1, type=int)
    per_page = request.args.get('per_page', 20, type=int)
    
    query = SendHistory.query.order_by(SendHistory.created_at.desc())
    
    if request.args.get('type'):
        query = query.filter_by(type=request.args.get('type'))
    if request.args.get('status'):
        query = query.filter_by(status=request.args.get('status'))
    
    pagination = query.paginate(page=page, per_page=per_page, error_out=False)
    
    return jsonify({
        'success': True,
        'data': {
            'items': [h.to_dict() for h in pagination.items],
            'total': pagination.total,
            'page': page,
            'per_page': per_page,
            'total_pages': pagination.pages
        }
    })


@app.route('/api/email/batch/tasks', methods=['GET'])
def get_tasks():
    tasks = BatchTask.query.order_by(BatchTask.created_at.desc()).limit(50).all()
    return jsonify({'success': True, 'data': [t.to_dict() for t in tasks]})


@app.route('/api/email/stats', methods=['GET'])
def get_stats():
    total = SendHistory.query.count()
    success = SendHistory.query.filter_by(status='success').count()
    failed = SendHistory.query.filter_by(status='failed').count()
    
    today = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)
    today_total = SendHistory.query.filter(SendHistory.created_at >= today).count()
    today_success = SendHistory.query.filter(SendHistory.created_at >= today, SendHistory.status == 'success').count()
    
    return jsonify({
        'success': True,
        'data': {
            'total_sent': total,
            'total_success': success,
            'total_failed': failed,
            'success_rate': round(success / total * 100, 1) if total > 0 else 0,
            'today_sent': today_total,
            'today_success': today_success,
            'templates_count': EmailTemplate.query.filter_by(is_active=True).count(),
            'pending_tasks': BatchTask.query.filter(BatchTask.status.in_(['pending', 'running'])).count()
        }
    })


@app.route('/api/email/preview', methods=['POST'])
def preview_email():
    data = request.json
    placeholders = {
        'nickname': data.get('nickname', 'John'),
        'company': data.get('company', 'ABC Company'),
        'email': data.get('email', 'john@example.com'),
        'date': datetime.now().strftime('%Y-%m-%d')
    }
    return jsonify({
        'success': True,
        'data': {
            'subject': replace_placeholders(data.get('subject', ''), placeholders),
            'body': replace_placeholders(data.get('body', ''), placeholders)
        }
    })


@app.route('/api/email/batch/download-template', methods=['GET'])
def download_template():
    df = pd.DataFrame({
        'email': ['john@example.com', 'jane@company.com'],
        'nickname': ['John', 'Jane'],
        'company': ['ABC Inc', 'XYZ Corp']
    })
    filepath = os.path.join(app.config['UPLOAD_FOLDER'], 'template.xlsx')
    df.to_excel(filepath, index=False)
    return send_file(filepath, as_attachment=True, download_name='收件人名单模板.xlsx')


# ============== 初始化 ==============
def init_db():
    db.create_all()
    
    if SmtpAccount.query.count() == 0:
        account = SmtpAccount(
            key='sean', name='Sean', email='sales@eztrackgps.com',
            smtp_server='smtp.exmail.qq.com', smtp_port=465,
            username='sales@eztrackgps.com',
            password=os.environ.get('SMTP_PASSWORD', 'your_password'),
            use_ssl=True
        )
        db.session.add(account)
    
    if EmailTemplate.query.count() == 0:
        templates = [
            EmailTemplate(
                name='初次联系模板',
                subject='Partnership Opportunity - {{company}}',
                body='Dear {{nickname}},\n\nI hope this email finds you well. I came across {{company}} and was impressed by your work.\n\nWould you be available for a brief call?\n\nBest regards,\nSean'
            ),
            EmailTemplate(
                name='跟进邮件模板',
                subject='Following up - {{company}}',
                body='Hi {{nickname}},\n\nI wanted to follow up on my previous email.\n\nBest regards,\nSean'
            ),
            EmailTemplate(
                name='促销活动通知',
                subject='Special Offer for {{company}}',
                body='Dear {{nickname}},\n\n🎉 Get 20% off this month!\n\nBest regards,\nSean'
            )
        ]
        for t in templates:
            db.session.add(t)
    
    db.session.commit()


if __name__ == '__main__':
    with app.app_context():
        init_db()
    
    print("""
╔═══════════════════════════════════════════════════════════════╗
║              智能客获系统 - 邮件发送服务                         ║
╠═══════════════════════════════════════════════════════════════╣
║  发件账户: GET/POST /api/email/senders                         ║
║  邮件模板: GET/POST/PUT/DELETE /api/email/templates            ║
║  单封发送: POST /api/email/send                                ║
║  批量上传: POST /api/email/batch/upload                        ║
║  批量发送: POST /api/email/batch/start                         ║
║  测试发送: POST /api/email/batch/test                          ║
║  任务状态: GET /api/email/batch/<uuid>/status                  ║
║  发送历史: GET /api/email/history                              ║
║  统计数据: GET /api/email/stats                                ║
╚═══════════════════════════════════════════════════════════════╝
    """)
    
    app.run(host='0.0.0.0', port=5000, debug=True)

# models.py
# 数据库模型定义

from datetime import datetime
from flask_sqlalchemy import SQLAlchemy
from werkzeug.security import generate_password_hash, check_password_hash

db = SQLAlchemy()

class ImportBatch(db.Model):
    __tablename__ = 'import_batches'
    id = db.Column(db.Integer, primary_key=True)
    batch_code = db.Column(db.String(50), nullable=False)
    source_type = db.Column(db.String(50))
    total_count = db.Column(db.Integer, default=0)
    success_count = db.Column(db.Integer, default=0)
    skip_count = db.Column(db.Integer, default=0)
    review_count = db.Column(db.Integer, default=0)
    file_name = db.Column(db.String(255))
    created_at = db.Column(db.DateTime, default=datetime.now)
    operator_id = db.Column(db.Integer, nullable=True)
    operator_name = db.Column(db.String(100), nullable=True)
    # import_mode = db.Column(db.String(20), default='standard', comment='导入模式: standard/new_only/all')
    # new_count = db.Column(db.Integer, default=0, comment='新增数量')
    # update_count = db.Column(db.Integer, default=0, comment='更新数量')
    # duplicate_count = db.Column(db.Integer, default=0, comment='重复数量')
    # error_count = db.Column(db.Integer, default=0, comment='错误数量')



class Contact(db.Model):
    """客户表（正式客户）"""
    __tablename__ = 'contacts'

    id = db.Column(db.Integer, primary_key=True)
    email = db.Column(db.String(255), nullable=True, index=True, comment='邮箱')
    name = db.Column(db.String(100), nullable=True, comment='联系人姓名')
    nickname = db.Column(db.String(100), nullable=True, comment='昵称')
    company = db.Column(db.String(200), nullable=True, comment='公司名称')
    title = db.Column(db.String(100), nullable=True, comment='职位')
    country = db.Column(db.String(100), nullable=True, comment='国家')
    address = db.Column(db.String(500), nullable=True, comment='地址')
    phone = db.Column(db.String(50), nullable=True, comment='电话')
    mobile = db.Column(db.String(50), nullable=True, comment='手机')
    whatsapp = db.Column(db.String(50), nullable=True, comment='WhatsApp')
    website = db.Column(db.String(255), nullable=True, comment='网站')
    fax = db.Column(db.String(50), nullable=True, comment='传真')
    industry = db.Column(db.String(100), nullable=True, comment='行业')
    product = db.Column(db.String(255), nullable=True, comment='产品')
    channel = db.Column(db.String(50), nullable=True, comment='渠道来源')
    tags = db.Column(db.String(500), nullable=True, comment='标签')
    notes = db.Column(db.Text, nullable=True, comment='备注')
    status = db.Column(db.String(20), default='新线索', comment='状态')
    source = db.Column(db.String(100), nullable=True, comment='来源')
    email_valid = db.Column(db.Boolean, default=False, comment='邮箱是否有效')
    is_blacklisted = db.Column(db.Boolean, default=False, comment='是否黑名单')
    needs_review = db.Column(db.Boolean, default=False, comment='是否需要审核')
    import_batch_id = db.Column(db.Integer, nullable=True, comment='导入批次ID')
    next_follow_date = db.Column(db.Date, nullable=True, comment='下次跟进日期')
    data_quality = db.Column(db.Integer, nullable=True, comment='数据质量评分')
    owner_id = db.Column(db.Integer, nullable=True, comment='负责人ID')
    created_by = db.Column(db.Integer, nullable=True, comment='创建人ID')
    birthday = db.Column(db.Date, nullable=True, comment='生日')
    twitter = db.Column(db.String(50), nullable=True, comment='Twitter')
    linkedin = db.Column(db.String(50), nullable=True, comment='LinkedIn')
    facebook = db.Column(db.String(50), nullable=True, comment='Facebook')
    instagram = db.Column(db.String(50), nullable=True, comment='Instagram')
    created_at = db.Column(db.DateTime, default=datetime.utcnow, comment='创建时间')
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, comment='更新时间')
    
    def to_dict(self):
        return {
            'id': self.id,
            'email': self.email or '',
            'name': self.name or '',
            'nickname': self.nickname or '',
            'company': self.company or '',
            'title': self.title or '',
            'country': self.country or '',
            'address': self.address or '',
            'phone': self.phone or '',
            'mobile': self.mobile or '',
            'whatsapp': self.whatsapp or '',
            'website': self.website or '',
            'fax': self.fax or '',
            'industry': self.industry or '',
            'product': self.product or '',
            'channel': self.channel or '',
            'tags': self.tags or '',
            'notes': self.notes or '',
            'status': self.status or '新线索',
            'source': self.source or '',
            'birthday': self.birthday.strftime('%Y-%m-%d') if self.birthday else '',
            'twitter': self.twitter or '',
            'linkedin': self.linkedin or '',
            'facebook': self.facebook or '',
            'instagram': self.instagram or '',
            'created_at': self.created_at.strftime('%Y-%m-%d %H:%M:%S') if self.created_at else '',
            'updated_at': self.updated_at.strftime('%Y-%m-%d %H:%M:%S') if self.updated_at else ''
        }
    
class Lead(db.Model):
    __tablename__ = 'leads'
    
    id = db.Column(db.Integer, primary_key=True)
    company = db.Column(db.String(200), nullable=True, comment='公司名称')
    name = db.Column(db.String(100), nullable=True, comment='联系人姓名')
    title = db.Column(db.String(100), nullable=True, comment='职务')
    email = db.Column(db.String(200), nullable=True, index=True, comment='邮箱')
    phone = db.Column(db.String(50), nullable=True, comment='电话')
    mobile = db.Column(db.String(50), nullable=True, comment='手机')
    website = db.Column(db.String(200), nullable=True, comment='网站')
    country = db.Column(db.String(100), nullable=True, comment='国家')
    city = db.Column(db.String(100), nullable=True, comment='城市')
    address = db.Column(db.String(300), nullable=True, comment='地址')
    industry = db.Column(db.String(100), nullable=True, comment='行业')
    channel = db.Column(db.String(100), nullable=True, comment='渠道来源')
    tags = db.Column(db.String(200), nullable=True, comment='标签')
    product = db.Column(db.String(200), nullable=True, comment='产品')
    notes = db.Column(db.Text, nullable=True, comment='备注')
    
    email_status = db.Column(db.String(20), default='pending', comment='邮箱状态: pending/valid/invalid')
    data_quality = db.Column(db.String(100), nullable=True, comment='数据质量问题标记')
    status = db.Column(db.String(20), default='new', index=True, comment='线索状态: new/verified/converted/rejected')
    import_batch = db.Column(db.String(50), nullable=True, index=True, comment='导入批次ID')
    
    created_at = db.Column(db.DateTime, default=datetime.utcnow, comment='创建时间')
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, comment='更新时间')
    converted_at = db.Column(db.DateTime, nullable=True, comment='转化时间')
    email_verify_status = db.Column(db.String(20))
    whatsapp_verify_status = db.Column(db.String(20))
    is_duplicate = db.Column(db.Boolean, default=False)
    review_status = db.Column(db.String(20))
    review_reason = db.Column(db.String(500))
    whatsapp_source = db.Column(db.String(1), default='o')  # o=原始, f=填充
    whatsapp = db.Column(db.String(255), nullable=True, comment='WhatsApp')  # 加这行
    linkedin = db.Column(db.String(255), nullable=True, comment='LinkedIn')
    facebook = db.Column(db.String(255), nullable=True, comment='Facebook')
    twitter = db.Column(db.String(255), nullable=True, comment='Twitter')
    instagram = db.Column(db.String(255), nullable=True, comment='Instagram')
    birthday = db.Column(db.String(50), nullable=True, comment='生日')
    nickname = db.Column(db.String(100), nullable=True, comment='昵称')
    owner_id = db.Column(db.Integer, nullable=True, index=True)
    source_type = db.Column(db.String(50), nullable=True, index=True, comment='录入方式: manual/excel/instagram/customs')
            
    def to_dict(self):
        return {
            'id': self.id,
            'company': self.company or '',
            'name': self.name or '',
            'nickname': self.nickname or '',
            'title': self.title or '',
            'email': self.email or '',
            'phone': self.phone or '',
            'mobile': self.mobile or '',
            'whatsapp': self.whatsapp or '',
            'whatsapp_source': self.whatsapp_source or 'o',
            'website': self.website or '',
            'country': self.country or '',
            'city': self.city or '',
            'address': self.address or '',
            'industry': self.industry or '',
            'channel': self.channel or '',
            'tags': self.tags or '',
            'product': self.product or '',
            'notes': self.notes or '',
            'linkedin': self.linkedin or '',
            'facebook': self.facebook or '',
            'twitter': self.twitter or '',
            'instagram': self.instagram or '',
            'birthday': self.birthday or '',
            'email_status': self.email_status or 'pending',
            'email_verify_status': self.email_verify_status or '',
            'whatsapp_verify_status': self.whatsapp_verify_status or '',
            'is_duplicate': self.is_duplicate or False,
            'review_status': self.review_status or 'pending',
            'review_reason': self.review_reason or '',
            'data_quality': self.data_quality or '',
            'status': self.status or 'new',
            'import_batch': self.import_batch or '',
            'created_at': self.created_at.strftime('%Y-%m-%d %H:%M:%S') if self.created_at else '',
            'updated_at': self.updated_at.strftime('%Y-%m-%d %H:%M:%S') if self.updated_at else '',
            'converted_at': self.converted_at.strftime('%Y-%m-%d %H:%M:%S') if self.converted_at else '',
            'source_type': self.source_type or ''
        }


class ImportLogDetail(db.Model):
    """导入记录行详情"""
    __tablename__ = 'import_log_details'
    
    id = db.Column(db.Integer, primary_key=True)
    batch_code = db.Column(db.String(50), index=True)
    row_num = db.Column(db.Integer, comment='行号')
    status = db.Column(db.String(20), comment='状态')
    error_message = db.Column(db.String(500), comment='错误信息')
    company = db.Column(db.String(200))
    name = db.Column(db.String(100))
    nickname = db.Column(db.String(100))
    title = db.Column(db.String(100))
    email = db.Column(db.String(200))
    phone = db.Column(db.String(50))
    mobile = db.Column(db.String(50))
    whatsapp = db.Column(db.String(100))  # 加这行
    fax = db.Column(db.String(50))
    website = db.Column(db.String(300))
    country = db.Column(db.String(100))
    city = db.Column(db.String(100))
    address = db.Column(db.String(500))
    industry = db.Column(db.String(100))
    channel = db.Column(db.String(50))
    tags = db.Column(db.String(200))
    product = db.Column(db.String(200))
    notes = db.Column(db.Text)
    filename = db.Column(db.String(255))
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    birthday = db.Column(db.String(50))
    linkedin = db.Column(db.String(255))
    facebook = db.Column(db.String(255))
    twitter = db.Column(db.String(255))
    instagram = db.Column(db.String(255))
    
    # # 关联
    # batch = db.relationship('ImportBatch', backref=db.backref('details', lazy='dynamic'))
    
    def to_dict(self):
        return {
            'id': self.id,
            'row_number': self.row_number,
            'status': self.status or 'imported',
            'name': self.name or '',
            'email': self.email or '',
            'error_message': self.error_message or ''
        }
    
class ApiConfig(db.Model):
    __tablename__ = 'api_configs'
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(100))
    provider = db.Column(db.String(50))
    api_key = db.Column(db.String(500))
    api_secret = db.Column(db.String(500))
    note = db.Column(db.String(200))
    expires_at = db.Column(db.Date)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    def to_dict(self):
        key = self.api_key or ''
        masked = key[:4] + '••••••••' + key[-4:] if len(key) > 8 else '••••••••'
        return {
            'id': self.id,
            'name': self.name,
            'provider': self.provider,
            'api_key_masked': masked,
            'note': self.note,
            'expires_at': self.expires_at.strftime('%Y-%m-%d') if self.expires_at else ''
        }
    

class User(db.Model):
    __tablename__ = 'users'
    id = db.Column(db.Integer, primary_key=True)
    nickname = db.Column(db.String(50), nullable=False)
    name = db.Column(db.String(100))
    email = db.Column(db.String(200), unique=True, nullable=False)
    password = db.Column(db.String(255), nullable=False)
    role = db.Column(db.String(20), default='operator')
    status = db.Column(db.String(10), default='active')
    last_login_at = db.Column(db.DateTime)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    def to_dict(self):
        return {
            'id': self.id,
            'nickname': self.nickname,
            'name': self.name or '',
            'email': self.email,
            'role': self.role,
            'status': self.status,
            'last_login_at': self.last_login_at.strftime('%Y-%m-%d %H:%M') if self.last_login_at else '-',
            'created_at': self.created_at.strftime('%Y-%m-%d %H:%M') if self.created_at else ''
        }

    def check_password(self, password):
        return check_password_hash(self.password, password)


class LoginLog(db.Model):
    __tablename__ = 'login_logs'
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer)
    user_email = db.Column(db.String(200))
    user_nickname = db.Column(db.String(50))
    ip = db.Column(db.String(50))
    device = db.Column(db.String(200))
    status = db.Column(db.String(10))
    fail_reason = db.Column(db.String(200))
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    def to_dict(self):
        return {
            'id': self.id,
            'user_nickname': self.user_nickname or '',
            'user_email': self.user_email or '',
            'ip': self.ip or '',
            'device': self.device or '',
            'status': self.status,
            'fail_reason': self.fail_reason or '',
            'created_at': self.created_at.strftime('%Y-%m-%d %H:%M') if self.created_at else ''
        }


# ════════════════════════════════════════════
# 清洗历史
# ════════════════════════════════════════════
class CleanHistory(db.Model):
    """清洗历史记录"""
    __tablename__ = 'clean_history'
    
    id = db.Column(db.Integer, primary_key=True)
    lead_id = db.Column(db.Integer, nullable=False, index=True)
    field_name = db.Column(db.String(50), nullable=False)
    old_value = db.Column(db.String(500))
    new_value = db.Column(db.String(500))
    clean_type = db.Column(db.String(50))  # verify, format, fill, dedupe
    clean_result = db.Column(db.String(20))  # valid, invalid, cleaned, duplicate
    error_msg = db.Column(db.String(200))
    created_at = db.Column(db.DateTime, default=datetime.utcnow, index=True)
    operator_id = db.Column(db.Integer, nullable=True)
    operator_name = db.Column(db.String(100), nullable=True)
    
    def to_dict(self):
        return {
            'id': self.id,
            'lead_id': self.lead_id,
            'field_name': self.field_name,
            'old_value': self.old_value or '',
            'new_value': self.new_value or '',
            'clean_type': self.clean_type or '',
            'clean_result': self.clean_result or '',
            'error_msg': self.error_msg or '',
            'operator_id': self.operator_id,
            'operator_name': self.operator_name or '',
            'created_at': self.created_at.strftime('%Y-%m-%d %H:%M:%S') if self.created_at else ''
        }
    
class EmailQueue(db.Model):
    """邮件发送队列"""
    __tablename__ = 'email_queue'
    
    id = db.Column(db.Integer, primary_key=True)
    sender = db.Column(db.String(100), nullable=False)
    recipient = db.Column(db.String(100))
    cc = db.Column(db.String(500))
    subject = db.Column(db.String(500))
    body = db.Column(db.Text)
    nickname = db.Column(db.String(100))
    batch_name = db.Column(db.String(200))
    batch_id = db.Column(db.Integer)
    schedule_time = db.Column(db.DateTime)
    status = db.Column(db.String(20), default='pending')  # pending, sent, failed
    error_msg = db.Column(db.String(500))
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    sent_at = db.Column(db.DateTime)
    sender_name = db.Column(db.String(100), nullable=True)
    tracking_id = db.Column(db.String(64), nullable=True)
    follow_up_date = db.Column(db.Date, nullable=True)
    follow_up_done = db.Column(db.Boolean, default=False)
    template_id = db.Column(db.Integer, nullable=True)
    operator_id = db.Column(db.Integer, nullable=True)
    operator_name = db.Column(db.String(100), nullable=True)
    
    def to_dict(self):
        return {
            'id': self.id,
            'sender': self.sender,
            'recipient': self.recipient,
            'cc': self.cc,
            'subject': self.subject,
            'body': self.body,
            'nickname': self.nickname,
            'batch_name': self.batch_name,
            'schedule_time': self.schedule_time.strftime('%Y-%m-%d %H:%M') if self.schedule_time else None,
            'status': self.status,
            'error_msg': self.error_msg,
            'created_at': self.created_at.strftime('%Y-%m-%d %H:%M') if self.created_at else None,
            'sender_name': self.sender_name or '',
            'tracking_id': self.tracking_id or '',
            'follow_up_date': self.follow_up_date.strftime('%Y-%m-%d') if self.follow_up_date else '',
            'follow_up_done': bool(self.follow_up_done),
            'template_id': self.template_id,
            'operator_id': self.operator_id,
            'operator_name': self.operator_name or '',
            'sent_at': self.sent_at.strftime('%Y-%m-%d %H:%M') if self.sent_at else None
        }
    
class EmailTracking(db.Model):
    __tablename__ = 'email_tracking'
    id = db.Column(db.Integer, primary_key=True)
    tracking_id = db.Column(db.String(64), nullable=False, index=True)
    event_type = db.Column(db.String(20), nullable=False)  # click, open
    target_url = db.Column(db.String(500))
    ip_address = db.Column(db.String(50))
    user_agent = db.Column(db.String(500))
    event_time = db.Column(db.DateTime, default=datetime.utcnow)

class ConvertHistory(db.Model):
    __tablename__ = 'convert_history'
    id = db.Column(db.Integer, primary_key=True)
    lead_id = db.Column(db.Integer, nullable=False, index=True)
    contact_id = db.Column(db.Integer)
    email = db.Column(db.String(200))
    name = db.Column(db.String(100))
    company = db.Column(db.String(200))
    convert_result = db.Column(db.String(20))  # success / skipped / failed
    error_msg = db.Column(db.String(200))
    created_at = db.Column(db.DateTime, default=datetime.utcnow, index=True)
    operator_id = db.Column(db.Integer, nullable=True)
    operator_name = db.Column(db.String(100), nullable=True)
    
    def to_dict(self):
        return {
            'id': self.id,
            'lead_id': self.lead_id,
            'contact_id': self.contact_id,
            'email': self.email or '',
            'name': self.name or '',
            'company': self.company or '',
            'convert_result': self.convert_result or '',
            'error_msg': self.error_msg or '',
            'created_at': self.created_at.strftime('%Y-%m-%d %H:%M:%S') if self.created_at else '',
            'operator_id': self.operator_id,
            'operator_name': self.operator_name or ''
        }
    
class OperationLog(db.Model):
    __tablename__ = 'operation_logs'
    
    id = db.Column(db.Integer, primary_key=True)
    entity_type = db.Column(db.String(20), nullable=False, default='lead', comment='lead/contact')
    entity_id = db.Column(db.Integer, nullable=False, index=True, comment='实体ID')
    entity_company = db.Column(db.String(200), nullable=True, comment='实体的公司名（冗余）')
    operation = db.Column(db.String(20), nullable=False, index=True, comment='create/update/delete')
    operator_id = db.Column(db.Integer, nullable=True, index=True)
    operator_name = db.Column(db.String(100), nullable=True)
    snapshot = db.Column(db.JSON, nullable=True)
    changes = db.Column(db.JSON, nullable=True)
    source = db.Column(db.String(50), nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, index=True)
    
    # 不同实体的快照字段白名单
    SNAPSHOT_FIELDS = {
        'lead': ['company', 'name', 'nickname', 'email', 'phone', 'mobile',
                 'country', 'city', 'industry', 'product', 'status',
                 'source_type', 'tags', 'notes', 'channel', 'review_status'],
        'contact': ['company', 'name', 'nickname', 'title', 'email', 'phone', 'mobile',
            'whatsapp', 'country', 'city', 'address', 'industry', 'product',
            'status', 'tags', 'notes', 'channel', 'source', 'website',
            'twitter', 'linkedin', 'facebook', 'instagram'],
        'email_template': ['name', 'subject', 'body', 'category_id', 'lang', 'is_active', 'is_default'],
        'template_category': ['name', 'parent_id'],
    }
    
    @classmethod
    def make_snapshot(cls, entity, entity_type='lead'):
        if not entity:
            return None
        fields = cls.SNAPSHOT_FIELDS.get(entity_type, [])
        return {f: getattr(entity, f, None) or '' for f in fields}
    
    def to_dict(self):
        return {
            'id': self.id,
            'entity_type': self.entity_type,
            'entity_id': self.entity_id,
            'entity_company': self.entity_company or '',
            'operation': self.operation,
            'operator_id': self.operator_id,
            'operator_name': self.operator_name or '',
            'snapshot': self.snapshot,
            'changes': self.changes,
            'source': self.source or '',
            'created_at': self.created_at.strftime('%Y-%m-%d %H:%M:%S') if self.created_at else '',
        }
    
class SystemConfig(db.Model):
    __tablename__ = 'system_configs'
    
    id = db.Column(db.Integer, primary_key=True)
    config_key = db.Column(db.String(100), nullable=False, unique=True, index=True)
    config_value = db.Column(db.Text, nullable=True)
    description = db.Column(db.String(500), nullable=True)
    is_protected = db.Column(db.SmallInteger, default=0)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
    
    def to_dict(self):
        return {
            'id': self.id,
            'config_key': self.config_key,
            'config_value': self.config_value or '',
            'description': self.description or '',
            'is_protected': bool(self.is_protected),
            'updated_at': self.updated_at.strftime('%Y-%m-%d %H:%M:%S') if self.updated_at else '',
        }
    

class Todo(db.Model):
    __tablename__ = 'todos'
    
    id = db.Column(db.Integer, primary_key=True)
    title = db.Column(db.String(200), nullable=False)
    description = db.Column(db.Text)
    priority = db.Column(db.String(20), default='medium')  # high/medium/low
    due_date = db.Column(db.Date)
    status = db.Column(db.String(20), default='pending')   # pending/done
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    completed_at = db.Column(db.DateTime)
    operator_id = db.Column(db.Integer)
    operator_name = db.Column(db.String(50))

class ReminderDismissed(db.Model):
    __tablename__ = 'reminder_dismissed'
    
    id = db.Column(db.Integer, primary_key=True)
    reminder_id = db.Column(db.String(100), nullable=False, unique=True)
    reminder_type = db.Column(db.String(20), nullable=False)  # birthday/unreply
    contact_id = db.Column(db.Integer)
    title = db.Column(db.String(200))
    description = db.Column(db.String(500))
    dismissed_at = db.Column(db.DateTime, default=datetime.utcnow)
    operator_id = db.Column(db.Integer)
    operator_name = db.Column(db.String(50))

# ============================================================
# 关键词搜索功能 - 追加到 models.py 末尾
# ============================================================

class SearchTask(db.Model):
    """关键词搜索任务"""
    __tablename__ = 'search_tasks'

    id = db.Column(db.Integer, primary_key=True)
    task_name = db.Column(db.String(200), nullable=False, comment='任务名称')
    keyword = db.Column(db.String(200), nullable=False, comment='搜索关键词')
    countries = db.Column(db.String(500), nullable=True, comment='国家 ISO 代码 JSON 数组,如 ["DE","FR"]')
    max_results = db.Column(db.Integer, default=50, comment='结果上限')

    # 状态: pending / running / completed / failed
    status = db.Column(db.String(20), default='pending', index=True, comment='任务状态')
    error_code = db.Column(db.String(50), nullable=True, comment='失败原因代码')
    error_message = db.Column(db.String(500), nullable=True, comment='失败详细信息')

    # 进度
    fetched_count = db.Column(db.Integer, default=0, comment='已获取条数')

    # 数据源
    provider = db.Column(db.String(20), nullable=True, comment='使用的数据源: serper / duckduckgo')

    # 时间
    created_at = db.Column(db.DateTime, default=datetime.now, comment='创建时间')
    started_at = db.Column(db.DateTime, nullable=True, comment='开始执行时间')
    completed_at = db.Column(db.DateTime, nullable=True, comment='完成时间')

    # 操作人
    operator_id = db.Column(db.Integer, nullable=True)
    operator_name = db.Column(db.String(100), nullable=True)

    def to_dict(self):
        import json
        countries_list = []
        if self.countries:
            try:
                countries_list = json.loads(self.countries)
            except Exception:
                countries_list = []
        return {
            'id': self.id,
            'task_name': self.task_name,
            'keyword': self.keyword,
            'countries': countries_list,
            'max_results': self.max_results,
            'status': self.status,
            'error_code': self.error_code,
            'error_message': self.error_message,
            'fetched_count': self.fetched_count,
            'provider': self.provider,
            'created_at': self.created_at.strftime('%Y-%m-%d %H:%M:%S') if self.created_at else None,
            'started_at': self.started_at.strftime('%Y-%m-%d %H:%M:%S') if self.started_at else None,
            'completed_at': self.completed_at.strftime('%Y-%m-%d %H:%M:%S') if self.completed_at else None,
            'operator_name': self.operator_name or '',
        }


class SearchResult(db.Model):
    """搜索任务抓取的客户结果。永久保留作为历史记录,不删除。"""
    __tablename__ = 'search_results'

    id = db.Column(db.Integer, primary_key=True)
    task_id = db.Column(db.Integer, index=True, nullable=False, comment='所属搜索任务ID')

    # 客户字段(对齐 Lead 表)
    company = db.Column(db.String(200), nullable=True, comment='公司')
    name = db.Column(db.String(100), nullable=True, comment='联系人姓名')
    title = db.Column(db.String(100), nullable=True, comment='职位')
    email = db.Column(db.String(200), nullable=True, index=True, comment='邮箱(小写存储)')
    phone = db.Column(db.String(50), nullable=True, comment='电话')
    whatsapp = db.Column(db.String(100), nullable=True, comment='WhatsApp')
    website = db.Column(db.String(200), nullable=True, comment='网站')
    country = db.Column(db.String(100), nullable=True, comment='国家')
    city = db.Column(db.String(100), nullable=True, comment='城市')
    address = db.Column(db.String(300), nullable=True, comment='地址')

    # 来源信息
    source_url = db.Column(db.String(500), nullable=True, comment='抓取的来源URL')
    source_snippet = db.Column(db.Text, nullable=True, comment='来源原始摘要')

    # 导入状态
    imported_at = db.Column(db.DateTime, nullable=True, comment='导入时间')
    imported_lead_id = db.Column(db.Integer, nullable=True, comment='导入后对应的lead.id')
    imported_batch_code = db.Column(db.String(50), nullable=True, index=True, comment='关联到import_batches')

    created_at = db.Column(db.DateTime, default=datetime.now, comment='创建时间')

    def to_dict(self):
        return {
            'id': self.id,
            'task_id': self.task_id,
            'company': self.company or '',
            'name': self.name or '',
            'title': self.title or '',
            'email': self.email or '',
            'phone': self.phone or '',
            'whatsapp': self.whatsapp or '',
            'website': self.website or '',
            'country': self.country or '',
            'city': self.city or '',
            'address': self.address or '',
            'source_url': self.source_url or '',
            'source_snippet': self.source_snippet or '',
            'imported': self.imported_at is not None,
            'imported_at': self.imported_at.strftime('%Y-%m-%d %H:%M:%S') if self.imported_at else None,
            'imported_lead_id': self.imported_lead_id,
            'imported_batch_code': self.imported_batch_code or '',
            'created_at': self.created_at.strftime('%Y-%m-%d %H:%M:%S') if self.created_at else None,
        }
    
# ============================================================
# URL 抓取功能 - 追加到 models.py 末尾
# ============================================================

class UrlFetchTask(db.Model):
    """URL 抓取任务"""
    __tablename__ = 'url_fetch_tasks'

    id = db.Column(db.Integer, primary_key=True)
    task_name = db.Column(db.String(200), nullable=False)
    urls = db.Column(db.Text, nullable=False, comment='URL 列表 JSON 数组')
    url_count = db.Column(db.Integer, default=0)
    depth = db.Column(db.String(20), default='home', comment='home / deep')

    status = db.Column(db.String(20), default='pending', index=True)
    error_code = db.Column(db.String(50), nullable=True)
    error_message = db.Column(db.String(500), nullable=True)

    fetched_count = db.Column(db.Integer, default=0, comment='已成功提取的客户条数')
    processed_url_count = db.Column(db.Integer, default=0, comment='已处理 URL 数')

    created_at = db.Column(db.DateTime, default=datetime.now)
    started_at = db.Column(db.DateTime, nullable=True)
    completed_at = db.Column(db.DateTime, nullable=True)
    operator_id = db.Column(db.Integer, nullable=True)
    operator_name = db.Column(db.String(100), nullable=True)

    def to_dict(self):
        import json
        urls_list = []
        if self.urls:
            try:
                urls_list = json.loads(self.urls)
            except Exception:
                urls_list = []
        return {
            'id': self.id,
            'task_name': self.task_name,
            'urls': urls_list,
            'url_count': self.url_count or len(urls_list),
            'depth': self.depth,
            'status': self.status,
            'error_code': self.error_code,
            'error_message': self.error_message,
            'fetched_count': self.fetched_count or 0,
            'processed_url_count': self.processed_url_count or 0,
            'created_at': self.created_at.strftime('%Y-%m-%d %H:%M:%S') if self.created_at else None,
            'started_at': self.started_at.strftime('%Y-%m-%d %H:%M:%S') if self.started_at else None,
            'completed_at': self.completed_at.strftime('%Y-%m-%d %H:%M:%S') if self.completed_at else None,
            'operator_name': self.operator_name or '',
        }


class UrlFetchResult(db.Model):
    """URL 抓取结果"""
    __tablename__ = 'url_fetch_results'

    id = db.Column(db.Integer, primary_key=True)
    task_id = db.Column(db.Integer, index=True, nullable=False)

    source_url = db.Column(db.String(500), nullable=False, comment='原始输入URL')
    fetch_status = db.Column(db.String(20), default='pending', comment='success/failed/no_data')
    fetch_error = db.Column(db.String(500), nullable=True)
    pages_fetched = db.Column(db.Integer, default=0)

    # 客户字段
    company = db.Column(db.String(200), nullable=True)
    name = db.Column(db.String(100), nullable=True)
    title = db.Column(db.String(100), nullable=True)
    email = db.Column(db.String(200), nullable=True, index=True)
    phone = db.Column(db.String(50), nullable=True)
    whatsapp = db.Column(db.String(100), nullable=True)
    website = db.Column(db.String(200), nullable=True)
    country = db.Column(db.String(100), nullable=True)
    city = db.Column(db.String(100), nullable=True)
    address = db.Column(db.String(300), nullable=True)

    imported_at = db.Column(db.DateTime, nullable=True)
    imported_lead_id = db.Column(db.Integer, nullable=True)
    imported_batch_code = db.Column(db.String(50), nullable=True, index=True)

    created_at = db.Column(db.DateTime, default=datetime.now)

    def to_dict(self):
        return {
            'id': self.id,
            'task_id': self.task_id,
            'source_url': self.source_url or '',
            'fetch_status': self.fetch_status,
            'fetch_error': self.fetch_error or '',
            'pages_fetched': self.pages_fetched or 0,
            'company': self.company or '',
            'name': self.name or '',
            'title': self.title or '',
            'email': self.email or '',
            'phone': self.phone or '',
            'whatsapp': self.whatsapp or '',
            'website': self.website or '',
            'country': self.country or '',
            'city': self.city or '',
            'address': self.address or '',
            'imported': self.imported_at is not None,
            'imported_at': self.imported_at.strftime('%Y-%m-%d %H:%M:%S') if self.imported_at else None,
            'imported_lead_id': self.imported_lead_id,
            'imported_batch_code': self.imported_batch_code or '',
            'created_at': self.created_at.strftime('%Y-%m-%d %H:%M:%S') if self.created_at else None,
        }


# ════════════════════════════════════════════════════════════
# WhatsApp 营销相关模型 - 追加到 models.py 末尾
# ════════════════════════════════════════════════════════════


class WhatsAppAccount(db.Model):
    """WhatsApp 发送账号"""
    __tablename__ = 'whatsapp_accounts'
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(100), nullable=False, comment='账号名称,如:主营销号')
    display_name = db.Column(db.String(100), comment='显示名')
    phone = db.Column(db.String(50), nullable=False, comment='手机号(含国际区号)')
    waba_id = db.Column(db.String(100), comment='WhatsApp Business Account ID')
    phone_number_id = db.Column(db.String(100), comment='Meta Phone Number ID')
    access_token = db.Column(db.Text, comment='Meta Access Token')
    status = db.Column(db.String(20), default='offline', comment='online/offline')
    is_default = db.Column(db.SmallInteger, default=0)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    def to_dict(self):
        return {
            'id': self.id,
            'name': self.name or '',
            'display_name': self.display_name or '',
            'phone': self.phone or '',
            'status': self.status or 'offline',
            'is_default': self.is_default or 0,
        }


class WhatsAppTemplate(db.Model):
    """WhatsApp 消息模板"""
    __tablename__ = 'whatsapp_templates'
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(100), nullable=False, comment='模板名称')
    template_type = db.Column(db.String(20), default='marketing', comment='marketing/utility/authentication')
    content = db.Column(db.Text, nullable=False, comment='模板内容(含 {{变量}})')
    variables = db.Column(db.String(500), comment='检测到的变量列表,JSON 数组')
    media_type = db.Column(db.String(20), default='none', comment='none/image/document/video')
    status = db.Column(db.String(20), default='pending', comment='pending/approved/rejected')
    reject_reason = db.Column(db.Text, comment='拒绝原因')
    meta_template_id = db.Column(db.String(100), comment='Meta 返回的模板 ID')
    use_count = db.Column(db.Integer, default=0, comment='使用次数')
    account_id = db.Column(db.Integer, comment='关联 whatsapp_accounts.id')
    created_by = db.Column(db.Integer, comment='创建人 user_id')
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    def to_dict(self):
        import json as _json
        try:
            vars_list = _json.loads(self.variables) if self.variables else []
        except Exception:
            vars_list = []
        return {
            'id': self.id,
            'name': self.name or '',
            'template_type': self.template_type or 'marketing',
            'content': self.content or '',
            'variables': vars_list,
            'media_type': self.media_type or 'none',
            'status': self.status or 'pending',
            'reject_reason': self.reject_reason or '',
            'use_count': self.use_count or 0,
            'created_at': self.created_at.strftime('%Y-%m-%d %H:%M') if self.created_at else '',
            'updated_at': self.updated_at.strftime('%Y-%m-%d %H:%M') if self.updated_at else '',
        }


class WhatsAppCampaign(db.Model):
    """WhatsApp 群发任务"""
    __tablename__ = 'whatsapp_campaigns'
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(200), nullable=False, comment='任务名称')
    account_id = db.Column(db.Integer, nullable=False, comment='使用的 WhatsApp 账号')
    template_id = db.Column(db.Integer, nullable=False, comment='使用的模板')
    contact_count = db.Column(db.Integer, default=0, comment='联系人数量')
    status = db.Column(db.String(20), default='draft', comment='draft/pending/sending/completed/cancelled')
    send_time = db.Column(db.DateTime, comment='发送时间(NULL=立即)')
    send_interval = db.Column(db.Integer, default=5, comment='发送间隔(秒)')
    sent_count = db.Column(db.Integer, default=0)
    success_count = db.Column(db.Integer, default=0)
    fail_count = db.Column(db.Integer, default=0)
    operator_id = db.Column(db.Integer)
    operator_name = db.Column(db.String(100))
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    def to_dict(self):
        return {
            'id': self.id,
            'name': self.name or '',
            'account_id': self.account_id,
            'template_id': self.template_id,
            'contact_count': self.contact_count or 0,
            'status': self.status or 'draft',
            'send_time': self.send_time.strftime('%Y-%m-%d %H:%M') if self.send_time else None,
            'send_interval': self.send_interval or 5,
            'sent_count': self.sent_count or 0,
            'success_count': self.success_count or 0,
            'fail_count': self.fail_count or 0,
            'created_at': self.created_at.strftime('%Y-%m-%d %H:%M') if self.created_at else '',
        }


class WhatsAppCampaignContact(db.Model):
    """群发任务联系人明细"""
    __tablename__ = 'whatsapp_campaign_contacts'
    id = db.Column(db.Integer, primary_key=True)
    campaign_id = db.Column(db.Integer, nullable=False, index=True)
    contact_id = db.Column(db.Integer, nullable=False, index=True)
    phone = db.Column(db.String(50))
    status = db.Column(db.String(20), default='pending', index=True, comment='pending/sent/delivered/read/failed')
    fail_reason = db.Column(db.String(200))
    sent_at = db.Column(db.DateTime)
    delivered_at = db.Column(db.DateTime)
    read_at = db.Column(db.DateTime)


class WhatsAppLog(db.Model):
    """WhatsApp 发送记录"""
    __tablename__ = 'whatsapp_logs'
    id = db.Column(db.Integer, primary_key=True)
    campaign_id = db.Column(db.Integer, index=True)
    contact_id = db.Column(db.Integer, index=True)
    account_id = db.Column(db.Integer)
    template_id = db.Column(db.Integer)
    phone = db.Column(db.String(50))
    message = db.Column(db.Text, comment='实际发送内容')
    status = db.Column(db.String(20), default='pending', index=True)
    fail_reason = db.Column(db.String(200))
    meta_msg_id = db.Column(db.String(100))
    sent_at = db.Column(db.DateTime, default=datetime.utcnow, index=True)
    delivered_at = db.Column(db.DateTime)
    read_at = db.Column(db.DateTime)



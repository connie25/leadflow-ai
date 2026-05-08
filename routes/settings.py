# routes/settings.py
# 系统设置相关 API：API配置、邮件配置、账户设置、数据库设置、登陆页面

import sys, os,re
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import traceback
from flask import Blueprint, request, jsonify, session
from werkzeug.security import generate_password_hash, check_password_hash
import user_agents
from models import db, Lead, ImportBatch, ImportLogDetail, User, LoginLog, ApiConfig,SystemConfig
from sqlalchemy import case
from werkzeug.security import check_password_hash
from flask import session
import datetime
import bcrypt
from cryptography.fernet import Fernet
from .utils import _refresh_system_configs

settings_bp = Blueprint("settings", __name__)

# ════════════════════════════════════════════
# 加密存储
# ════════════════════════════════════════════

def get_fernet():
    key = os.getenv('ENCRYPT_KEY')
    if not key:
        raise ValueError("ENCRYPT_KEY 未配置")
    return Fernet(key.encode())

def encrypt_val(val):
    if not val:
        return val
    return get_fernet().encrypt(val.encode()).decode()

def decrypt_val(val):
    if not val:
        return val
    try:
        return get_fernet().decrypt(val.encode()).decode()
    except Exception:
        return val  # 解密失败返回原值（兼容旧数据）

# ════════════════════════════════════════════
# API 配置（AI Key、邮件验证服务、第三方接口等）
# 使用数据库动态存储，key-value 结构 增删改查
# ════════════════════════════════════════════

@settings_bp.route('/api/settings/api-configs/<int:config_id>/reveal', methods=['GET'])
def reveal_api_config(config_id):
    row = db.session.execute(
        db.text("SELECT api_key, api_secret FROM api_configs WHERE id = :id"),
        {'id': config_id}
    ).fetchone()
    if not row:
        return jsonify({'success': False, 'error': '不存在'}), 404
    return jsonify({'success': True, 'api_key': row.api_key or '', 'api_secret': row.api_secret or ''})

@settings_bp.route('/api/settings/api-configs', methods=['GET'])
def get_api_configs():
    rows = db.session.execute(
        db.text("SELECT id, name, provider, api_key, api_secret, note, expires_at, created_at FROM api_configs ORDER BY id ASC")
    ).fetchall()
    return jsonify({
        'success': True,
        'configs': [{
            'id':         r.id,
            'name':       r.name or '',
            'provider':   r.provider or '',
            'api_key_masked': (r.api_key[:4] + '****' + r.api_key[-4:]) if r.api_key and len(r.api_key) > 8 else ('****' if r.api_key else ''),
            'api_secret_masked': (r.api_secret[:4] + '****' + r.api_secret[-4:]) if r.api_secret and len(r.api_secret) > 8 else ('****' if r.api_secret else ''),
            'note':       r.note or '',
            'expires_at': str(r.expires_at) if r.expires_at else '',
            'created_at': str(r.created_at) if r.created_at else '',
        } for r in rows]
    })


@settings_bp.route('/api/settings/api-configs', methods=['POST'])
def add_api_config():
    """新增一条 API 配置"""
    try:
        d = request.json or {}
        db.session.execute(db.text("""
            INSERT INTO api_configs (name, provider, api_key, api_secret, note, expires_at)
            VALUES (:name, :provider, :api_key, :api_secret, :note, :expires_at)
        """), {
            'name':       d.get('name', ''),
            'provider':   d.get('provider', ''),
            'api_key':    d.get('api_key', ''),
            'api_secret': d.get('api_secret', ''),
            'note':       d.get('note', ''),
            'expires_at': d.get('expires_at') or None
        })
        db.session.commit()
        return jsonify({'success': True, 'message': '添加成功'})
    except Exception as e:
        traceback.print_exc()
        return jsonify({'success': False, 'error': str(e)}), 500


@settings_bp.route('/api/settings/api-configs/<int:config_id>', methods=['PUT'])
def update_api_config(config_id):
    """修改一条 API 配置"""
    try:
        d = request.json or {}
        db.session.execute(db.text("""
            UPDATE api_configs
            SET name=:name, provider=:provider, api_key=:api_key,
                api_secret=:api_secret, note=:note, expires_at=:expires_at,
                updated_at=NOW()
            WHERE id=:id
        """), {
            'id':         config_id,
            'name':       d.get('name', ''),
            'provider':   d.get('provider', ''),
            'api_key':    d.get('api_key', ''),
            'api_secret': d.get('api_secret', ''),
            'note':       d.get('note', ''),
            'expires_at': d.get('expires_at') or None
        })
        db.session.commit()
        return jsonify({'success': True, 'message': '更新成功'})
    except Exception as e:
        traceback.print_exc()
        return jsonify({'success': False, 'error': str(e)}), 500


@settings_bp.route('/api/settings/api-configs/<int:config_id>', methods=['DELETE'])
def delete_api_config(config_id):
    """删除一条 API 配置"""
    try:
        db.session.execute(
            db.text("DELETE FROM api_configs WHERE id = :id"),
            {'id': config_id}
        )
        db.session.commit()
        return jsonify({'success': True, 'message': '删除成功'})
    except Exception as e:
        return jsonify({'success': False, 'error': str(e)}), 500

    
# ════════════════════════════════════════════
# 邮件账户配置（SMTP / IMAP）
# ════════════════════════════════════════════

@settings_bp.route('/api/settings/email-accounts', methods=['GET'])
def get_email_accounts():
    """获取邮件账户配置列表"""
    try:
        _ensure_email_accounts_table()
        rows = db.session.execute(
            db.text("SELECT id, email, smtp_host, smtp_port, imap_host, imap_port, display_name, is_default, status FROM email_accounts ORDER BY id")
        ).fetchall()
        accounts = [{
            'id': r.id, 'email': r.email,
            'smtp_host': r.smtp_host or '', 'smtp_port': r.smtp_port or 465,
            'imap_host': r.imap_host or '', 'imap_port': r.imap_port or 993,
            'display_name': r.display_name or '',
            'is_default': bool(r.is_default), 'status': r.status or 'active'
        } for r in rows]
        return jsonify({'success': True, 'accounts': accounts})
    except Exception as e:
        traceback.print_exc()
        return jsonify({'success': False, 'error': str(e)}), 500


@settings_bp.route('/api/settings/email-accounts', methods=['POST'])
def add_email_account():
    """新增邮件账户"""
    try:
        _ensure_email_accounts_table()
        d = request.json or {}
        db.session.execute(
            db.text("""
                INSERT INTO email_accounts
                (email, password, smtp_host, smtp_port, imap_host, imap_port, display_name, is_default)
                VALUES (:email, :password, :smtp_host, :smtp_port, :imap_host, :imap_port, :display_name, :is_default)
            """),
            {
                'email': d.get('email', ''),
                'password': d.get('password', ''),
                'smtp_host': d.get('smtp_host', ''),
                'smtp_port': int(d.get('smtp_port', 465)),
                'imap_host': d.get('imap_host', ''),
                'imap_port': int(d.get('imap_port', 993)),
                'display_name': d.get('display_name', ''),
                'is_default': 1 if d.get('is_default') else 0
            }
        )
        db.session.commit()
        return jsonify({'success': True, 'message': '邮件账户添加成功'})
    except Exception as e:
        traceback.print_exc()
        return jsonify({'success': False, 'error': str(e)}), 500


@settings_bp.route('/api/settings/email-accounts/<int:account_id>', methods=['DELETE'])
def delete_email_account(account_id):
    """删除邮件账户"""
    try:
        db.session.execute(
            db.text("DELETE FROM email_accounts WHERE id = :id"),
            {'id': account_id}
        )
        db.session.commit()
        return jsonify({'success': True, 'message': '删除成功'})
    except Exception as e:
        return jsonify({'success': False, 'error': str(e)}), 500


# ════════════════════════════════════════════
# 账户/个人信息设置
# ════════════════════════════════════════════

@settings_bp.route('/api/settings/account', methods=['GET'])
def get_account_settings():
    """获取当前账户基本信息"""
    # 实际项目中从 session 取 user_id 再查用户表
    return jsonify({
        'success': True,
        'account': {
            'username': 'hehe_25@163.com',
            'display_name': '',
            'company': '',
            'timezone': 'Asia/Shanghai',
            'language': 'zh-CN'
        }
    })


@settings_bp.route('/api/settings/account', methods=['POST'])
def save_account_settings():
    """保存账户基本信息"""
    try:
        # 实际项目中写入 users 表
        return jsonify({'success': True, 'message': '账户信息已保存'})
    except Exception as e:
        return jsonify({'success': False, 'error': str(e)}), 500


@settings_bp.route('/api/settings/account/password', methods=['POST'])
def change_account_password():
    try:
        from werkzeug.security import generate_password_hash, check_password_hash
        
        user_id = session.get('user_id')
        if not user_id:
            return jsonify({'success': False, 'error': '请先登录'}), 401
        
        d = request.json or {}
        new_pwd = d.get('new_password', '')
        old_pwd = d.get('old_password', '')
        
        if not new_pwd:
            return jsonify({'success': False, 'error': '请输入新密码'}), 400
        if len(new_pwd) < 6:
            return jsonify({'success': False, 'error': '密码至少6位'}), 400
        
        # 校验旧密码
        if old_pwd:
            row = db.session.execute(
                db.text("SELECT password FROM users WHERE id=:id"),
                {'id': user_id}
            ).fetchone()
            if not row:
                return jsonify({'success': False, 'error': '用户不存在'}), 404
            if not check_password_hash(row[0], old_pwd):
                return jsonify({'success': False, 'error': '旧密码错误'}), 400
        
        # 用 werkzeug 加密(跟登录接口保持一致)
        hashed = generate_password_hash(new_pwd)
        db.session.execute(
            db.text("UPDATE users SET password=:pwd WHERE id=:id"),
            {'pwd': hashed, 'id': user_id}
        )
        db.session.commit()
        return jsonify({'success': True, 'message': '密码修改成功'})
    except Exception as e:
        import traceback
        traceback.print_exc()
        return jsonify({'success': False, 'error': str(e)}), 500
    

# ════════════════════════════════════════════
# 数据库连接测试
# ════════════════════════════════════════════

@settings_bp.route('/api/settings/database/test', methods=['POST'])
def test_database():
    """测试当前数据库连接是否正常"""
    try:
        db.session.execute(db.text("SELECT 1"))
        return jsonify({'success': True, 'message': '数据库连接正常'})
    except Exception as e:
        return jsonify({'success': False, 'error': f'连接失败: {str(e)}'}), 500


@settings_bp.route('/api/settings/database/stats', methods=['GET'])
def get_database_stats():
    """获取数据库基本统计"""
    try:
        leads_count = db.session.execute(db.text("SELECT COUNT(*) FROM leads")).scalar()
        contacts_count = db.session.execute(db.text("SELECT COUNT(*) FROM contacts")).scalar()
        batches_count = db.session.execute(db.text("SELECT COUNT(*) FROM import_batches")).scalar()
        return jsonify({
            'success': True,
            'stats': {
                'leads': leads_count,
                'contacts': contacts_count,
                'import_batches': batches_count
            }
        })
    except Exception as e:
        return jsonify({'success': False, 'error': str(e)}), 500


# ════════════════════════════════════════════
# 内部辅助
# ════════════════════════════════════════════

def _default_api_configs():
    """表为空时返回默认配置结构，前端可直接渲染表单"""
    return {
        'openai_api_key':      {'value': '', 'type': 'password', 'label': 'OpenAI API Key',      'group': 'ai'},
        'openai_model':        {'value': 'gpt-4o-mini', 'type': 'text', 'label': 'OpenAI 模型',  'group': 'ai'},
        'anthropic_api_key':   {'value': '', 'type': 'password', 'label': 'Anthropic API Key',   'group': 'ai'},
        'email_verify_key':    {'value': '', 'type': 'password', 'label': '邮箱验证服务 Key',     'group': 'verify'},
        'email_verify_url':    {'value': '', 'type': 'text',     'label': '邮箱验证接口地址',     'group': 'verify'},
        'proxy_host':          {'value': '', 'type': 'text',     'label': '代理地址',             'group': 'network'},
        'proxy_port':          {'value': '', 'type': 'text',     'label': '代理端口',             'group': 'network'},
    }


def _ensure_email_accounts_table():
    db.session.execute(db.text("""
        CREATE TABLE IF NOT EXISTS email_accounts (
            `id`           INT AUTO_INCREMENT PRIMARY KEY,
            `email`        VARCHAR(200) NOT NULL,
            `password`     VARCHAR(200),
            `smtp_host`    VARCHAR(200),
            `smtp_port`    INT DEFAULT 465,
            `imap_host`    VARCHAR(200),
            `imap_port`    INT DEFAULT 993,
            `display_name` VARCHAR(100),
            `is_default`   TINYINT DEFAULT 0,
            `status`       VARCHAR(20) DEFAULT 'active',
            `created_at`   DATETIME DEFAULT CURRENT_TIMESTAMP
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
    """))
    db.session.commit()


# ════════════════════════════════════════════
# 邮件服务配置
# ════════════════════════════════════════════

@settings_bp.route('/api/settings/email-services', methods=['GET'])
def get_email_services():
    """获取左侧服务列表"""
    try:
        rows = db.session.execute(
            db.text("SELECT id, name, provider, daily_limit, is_default, status FROM email_services ORDER BY id")
        ).fetchall()
        return jsonify({'success': True, 'services': [{
            'id': r.id, 'name': r.name, 'provider': r.provider,
            'daily_limit': r.daily_limit, 'is_default': bool(r.is_default), 'status': r.status
        } for r in rows]})
    except Exception as e:
        return jsonify({'success': False, 'error': str(e)}), 500


@settings_bp.route('/api/settings/email-services', methods=['POST'])
def add_email_service():
    """新增服务"""
    try:
        d = request.json or {}
        db.session.execute(db.text("""
            INSERT INTO email_services (name, provider, daily_limit, is_default)
            VALUES (:name, :provider, :daily_limit, :is_default)
        """), {
            'name': d.get('name', ''), 'provider': d.get('provider', ''),
            'daily_limit': d.get('daily_limit', 200), 'is_default': 1 if d.get('is_default') else 0
        })
        db.session.commit()
        return jsonify({'success': True, 'message': '添加成功'})
    except Exception as e:
        return jsonify({'success': False, 'error': str(e)}), 500


@settings_bp.route('/api/settings/email-services/<int:service_id>', methods=['DELETE'])
def delete_email_service(service_id):
    try:
        db.session.execute(db.text("DELETE FROM email_services WHERE id = :id"), {'id': service_id})
        db.session.commit()
        return jsonify({'success': True})
    except Exception as e:
        return jsonify({'success': False, 'error': str(e)}), 500


@settings_bp.route('/api/settings/email-services/<int:service_id>/configs', methods=['GET'])
def get_service_configs(service_id):
    """获取某个服务的所有配置字段"""
    try:
        rows = db.session.execute(
            db.text("SELECT id, config_key, config_value, is_custom FROM email_service_configs WHERE service_id = :sid ORDER BY id"),
            {'sid': service_id}
        ).fetchall()
        return jsonify({'success': True, 'configs': [{
            'id': r.id, 'key': r.config_key,
            'value': r.config_value or '', 'is_custom': bool(r.is_custom)
        } for r in rows]})
    except Exception as e:
        return jsonify({'success': False, 'error': str(e)}), 500


@settings_bp.route('/api/settings/email-services/<int:service_id>/configs', methods=['POST'])
def save_service_configs(service_id):
    """保存配置（批量 upsert），保存时自动设为生效"""
    try:
        d = request.json or {}
        configs = d.get('configs', {})
        is_custom = d.get('is_custom', 0)
        
        # 先把该服务的同类型配置设为无效
        db.session.execute(db.text("""
            UPDATE email_service_configs SET is_valid = 'N' WHERE service_id = :sid AND is_custom = :ic
        """), {'sid': service_id, 'ic': is_custom})
        
        # 保存新配置，设为有效
        for key, value in configs.items():
            db.session.execute(db.text("""
                INSERT INTO email_service_configs (service_id, config_key, config_value, is_custom, is_valid)
                VALUES (:sid, :k, :v, :ic, 'Y')
                ON DUPLICATE KEY UPDATE config_value = :v, is_valid = 'Y'
            """), {'sid': service_id, 'k': key, 'v': value or '', 'ic': is_custom})
        
        db.session.commit()
        return jsonify({'success': True, 'message': '保存成功'})
    except Exception as e:
        traceback.print_exc()
        return jsonify({'success': False, 'error': str(e)}), 500


@settings_bp.route('/api/settings/email-services/<int:service_id>/configs/<int:config_id>', methods=['DELETE'])
def delete_service_config(service_id, config_id):
    """删除自定义字段"""
    try:
        db.session.execute(
            db.text("DELETE FROM email_service_configs WHERE id = :id AND service_id = :sid AND is_custom = 1"),
            {'id': config_id, 'sid': service_id}
        )
        db.session.commit()
        return jsonify({'success': True})
    except Exception as e:
        return jsonify({'success': False, 'error': str(e)}), 500
    

    
@settings_bp.route('/api/settings/email-services/<int:service_id>', methods=['PUT'])
def update_email_service(service_id):
    '''编辑邮件配置服务名称'''
    try:
        d = request.json or {}
        db.session.execute(db.text("""
            UPDATE email_services SET name=:name, provider=:provider, updated_at=NOW()
            WHERE id=:id
        """), {'id': service_id, 'name': d.get('name',''), 'provider': d.get('provider','')})
        db.session.commit()
        return jsonify({'success': True})
    except Exception as e:
        return jsonify({'success': False, 'error': str(e)}), 500
    

# ════════════════════════════════════════════
# 数据库配置
# ════════════════════════════════════════════

@settings_bp.route('/api/settings/db-configs', methods=['GET'])
def get_db_configs():
    try:
        rows = db.session.execute(
            db.text("SELECT id, name, db_type, host, port, db_name, username FROM db_configs ORDER BY id")
        ).fetchall()
        return jsonify({'success': True, 'configs': [{
            'id': r.id, 'name': r.name, 'db_type': r.db_type,
            'host': r.host, 'port': r.port,
            'db_name': r.db_name, 'username': r.username
        } for r in rows]})
    except Exception as e:
        return jsonify({'success': False, 'error': str(e)}), 500


@settings_bp.route('/api/settings/db-configs', methods=['POST'])
def add_db_config():
    try:
        d = request.json or {}
        db.session.execute(db.text("""
            INSERT INTO db_configs (name, db_type, host, port, db_name, username, password)
            VALUES (:name, :db_type, :host, :port, :db_name, :username, :password)
        """), {
            'name': d.get('name', ''), 'db_type': d.get('db_type', 'MySQL'),
            'host': d.get('host', ''), 'port': int(d.get('port', 3306)),
            'db_name': d.get('db_name', ''), 'username': d.get('username', ''),
            'password': d.get('password', '')
        })
        db.session.commit()
        return jsonify({'success': True, 'message': '添加成功'})
    except Exception as e:
        return jsonify({'success': False, 'error': str(e)}), 500


@settings_bp.route('/api/settings/db-configs/<int:config_id>', methods=['PUT'])
def update_db_config(config_id):
    try:
        d = request.json or {}
        db.session.execute(db.text("""
            UPDATE db_configs SET name=:name, db_type=:db_type, host=:host,
            port=:port, db_name=:db_name, username=:username,
            password=CASE WHEN :password='' THEN password ELSE :password END,
            updated_at=NOW() WHERE id=:id
        """), {
            'id': config_id, 'name': d.get('name', ''), 'db_type': d.get('db_type', 'MySQL'),
            'host': d.get('host', ''), 'port': int(d.get('port', 3306)),
            'db_name': d.get('db_name', ''), 'username': d.get('username', ''),
            'password': d.get('password', '')
        })
        db.session.commit()
        return jsonify({'success': True, 'message': '更新成功'})
    except Exception as e:
        return jsonify({'success': False, 'error': str(e)}), 500


@settings_bp.route('/api/settings/db-configs/<int:config_id>', methods=['DELETE'])
def delete_db_config(config_id):
    try:
        db.session.execute(db.text("DELETE FROM db_configs WHERE id=:id"), {'id': config_id})
        db.session.commit()
        return jsonify({'success': True})
    except Exception as e:
        return jsonify({'success': False, 'error': str(e)}), 500


@settings_bp.route('/api/settings/db-configs/<int:config_id>/test', methods=['POST'])
def test_db_config(config_id):
    try:
        row = db.session.execute(
            db.text("SELECT host, port, db_name, username, password, db_type FROM db_configs WHERE id=:id"),
            {'id': config_id}
        ).fetchone()
        if not row:
            return jsonify({'success': False, 'error': '配置不存在'}), 404
        import pymysql
        conn = pymysql.connect(host=row.host, port=row.port, database=row.db_name,
                               user=row.username, password=row.password, connect_timeout=5)
        conn.close()
        return jsonify({'success': True, 'message': '连接成功'})
    except Exception as e:
        return jsonify({'success': False, 'error': str(e)}), 500
    
# ============================================================
# 首页登陆
# ============================================================

@settings_bp.route('/api/login', methods=['POST'])
def login():
    try:
        d = request.json or {}
        email = d.get('username', '').strip()
        password = d.get('password', '')

        if not email or not password:
            return jsonify({'success': False, 'message': '邮箱和密码不能为空'})

        user = User.query.filter_by(email=email).first()

        # 记录登录日志
        ip = request.remote_addr
        ua = request.headers.get('User-Agent', '')
        try:
            import user_agents as ua_parser
            parsed = ua_parser.parse(ua)
            device = f"{parsed.browser.family} / {parsed.os.family}"
        except:
            device = ua[:100] if ua else '-'

        if not user:
            log = LoginLog(user_email=email, ip=ip, device=device, status='failed', fail_reason='用户不存在')
            db.session.add(log)
            db.session.commit()
            return jsonify({'success': False, 'message': '邮箱或密码错误'})

        if user.status == 'disabled':
            log = LoginLog(user_id=user.id, user_email=email, user_nickname=user.nickname, ip=ip, device=device, status='failed', fail_reason='账号已禁用')
            db.session.add(log)
            db.session.commit()
            return jsonify({'success': False, 'message': '账号已被禁用，请联系管理员'})

        if not check_password_hash(user.password, password):
            log = LoginLog(user_id=user.id, user_email=email, user_nickname=user.nickname, ip=ip, device=device, status='failed', fail_reason='密码错误')
            db.session.add(log)
            db.session.commit()
            return jsonify({'success': False, 'message': '邮箱或密码错误'})

        # 登录成功
        user.last_login_at = datetime.datetime.utcnow()
        log = LoginLog(user_id=user.id, user_email=email, user_nickname=user.nickname, ip=ip, device=device, status='success')
        db.session.add(log)
        db.session.commit()

        session['user_id'] = user.id
        session['user_email'] = user.email
        session['user_nickname'] = user.nickname
        session['user_role'] = user.role

        return jsonify({'success': True, 'message': '登录成功', 'user': {
            'id': user.id,
            'nickname': user.nickname,
            'email': user.email,
            'role': user.role
        }})

    except Exception as e:
        import traceback
        traceback.print_exc()
        return jsonify({'success': False, 'message': '服务器内部错误'}), 500


@settings_bp.route('/api/logout', methods=['POST'])
def logout():
    session.clear()
    return jsonify({'success': True})


# ════════════════════════════════════════════
# 用户管理
# ════════════════════════════════════════════

@settings_bp.route('/api/settings/users', methods=['GET'])
def get_users():
    try:
        keyword = request.args.get('keyword', '').strip()
        sql = "SELECT id, nickname, name, email, role, status, last_login_at FROM users WHERE 1=1"
        params = {}
        if keyword:
            sql += " AND (nickname LIKE :kw OR name LIKE :kw OR email LIKE :kw)"
            params['kw'] = f'%{keyword}%'
        sql += " ORDER BY id"
        rows = db.session.execute(db.text(sql), params).fetchall()
        return jsonify({'success': True, 'users': [{
            'id': r.id, 'nickname': r.nickname or '', 'name': r.name or '',
            'email': r.email, 'role': r.role, 'status': r.status,
            'last_login_at': str(r.last_login_at) if r.last_login_at else ''
        } for r in rows]})
    except Exception as e:
        return jsonify({'success': False, 'message': str(e)}), 500


@settings_bp.route('/api/settings/users', methods=['POST'])
def add_user():
    try:
        d = request.json or {}
        if not d.get('nickname') or not d.get('email') or not d.get('password'):
            return jsonify({'success': False, 'message': '昵称、邮箱、密码必填'}), 400
        existing = db.session.execute(
            db.text("SELECT id FROM users WHERE email=:email"),
            {'email': d['email']}
        ).fetchone()
        if existing:
            return jsonify({'success': False, 'message': '邮箱已存在'}), 400
        db.session.execute(db.text("""
            INSERT INTO users (nickname, name, email, password, role, status, created_at)
            VALUES (:nickname, :name, :email, :password, :role, 'active', NOW())
        """), {
            'nickname': d.get('nickname', ''),
            'name': d.get('name', ''),
            'email': d.get('email', ''),
            'password': d.get('password', ''),
            'role': d.get('role', 'operator')
        })
        db.session.commit()
        return jsonify({'success': True, 'message': '添加成功'})
    except Exception as e:
        return jsonify({'success': False, 'message': str(e)}), 500


@settings_bp.route('/api/settings/users/<int:user_id>', methods=['PUT'])
def update_user(user_id):
    try:
        d = request.json or {}
        db.session.execute(db.text("""
            UPDATE users SET nickname=:nickname, name=:name, email=:email,
            role=:role, updated_at=NOW() WHERE id=:id
        """), {
            'id': user_id, 'nickname': d.get('nickname', ''),
            'name': d.get('name', ''), 'email': d.get('email', ''),
            'role': d.get('role', 'operator')
        })
        db.session.commit()
        return jsonify({'success': True, 'message': '更新成功'})
    except Exception as e:
        return jsonify({'success': False, 'message': str(e)}), 500


@settings_bp.route('/api/settings/users/<int:user_id>', methods=['DELETE'])
def delete_user(user_id):
    try:
        db.session.execute(db.text("DELETE FROM users WHERE id=:id"), {'id': user_id})
        db.session.commit()
        return jsonify({'success': True, 'message': '删除成功'})
    except Exception as e:
        return jsonify({'success': False, 'message': str(e)}), 500


@settings_bp.route('/api/settings/users/<int:user_id>/status', methods=['PUT'])
def toggle_user_status(user_id):
    try:
        row = db.session.execute(
            db.text("SELECT status FROM users WHERE id=:id"), {'id': user_id}
        ).fetchone()
        if not row:
            return jsonify({'success': False, 'message': '用户不存在'}), 404
        new_status = 'disabled' if row.status == 'active' else 'active'
        db.session.execute(
            db.text("UPDATE users SET status=:status WHERE id=:id"),
            {'status': new_status, 'id': user_id}
        )
        db.session.commit()
        return jsonify({'success': True, 'status': new_status})
    except Exception as e:
        return jsonify({'success': False, 'message': str(e)}), 500


@settings_bp.route('/api/settings/users/<int:user_id>/password', methods=['PUT'])
def update_user_password(user_id):
    try:
        d = request.json or {}
        new_pwd = d.get('new_password', '')
        if not new_pwd or len(new_pwd) < 6:
            return jsonify({'success': False, 'message': '密码至少6位'}), 400
        db.session.execute(
            db.text("UPDATE users SET password=:pwd WHERE id=:id"),
            {'pwd': new_pwd, 'id': user_id}
        )
        db.session.commit()
        return jsonify({'success': True, 'message': '密码修改成功'})
    except Exception as e:
        return jsonify({'success': False, 'message': str(e)}), 500


# ════════════════════════════════════════════
# 登录日志
# ════════════════════════════════════════════

@settings_bp.route('/api/settings/login-logs', methods=['GET'])
def get_login_logs():
    try:
        page = request.args.get('page', 1, type=int)
        page_size = request.args.get('page_size', 20, type=int)
        keyword = request.args.get('keyword', '').strip()
        status = request.args.get('status', 'all')

        # 确保登录日志表存在
        db.session.execute(db.text("""
            CREATE TABLE IF NOT EXISTS login_logs (
                id          INT AUTO_INCREMENT PRIMARY KEY,
                user_id     INT,
                user_nickname VARCHAR(50),
                user_email  VARCHAR(200),
                ip          VARCHAR(50),
                device      VARCHAR(200),
                status      VARCHAR(10) COMMENT 'success/failed',
                fail_reason VARCHAR(200),
                created_at  DATETIME DEFAULT CURRENT_TIMESTAMP
            ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
        """))
        db.session.commit()

        where = ['1=1']
        params = {}
        if keyword:
            where.append('(user_nickname LIKE :kw OR user_email LIKE :kw OR ip LIKE :kw)')
            params['kw'] = f'%{keyword}%'
        if status != 'all':
            where.append('status=:status')
            params['status'] = status

        where_sql = ' AND '.join(where)
        total = db.session.execute(
            db.text(f"SELECT COUNT(*) FROM login_logs WHERE {where_sql}"), params
        ).scalar()
        rows = db.session.execute(db.text(f"""
            SELECT * FROM login_logs WHERE {where_sql}
            ORDER BY id DESC LIMIT :limit OFFSET :offset
        """), {**params, 'limit': page_size, 'offset': (page - 1) * page_size}).fetchall()

        return jsonify({'success': True, 'total': total, 'logs': [{
            'id': r.id, 'user_nickname': r.user_nickname or '',
            'user_email': r.user_email or '', 'ip': r.ip or '',
            'device': r.device or '', 'status': r.status or '',
            'fail_reason': r.fail_reason or '',
            'created_at': str(r.created_at) if r.created_at else ''
        } for r in rows]})
    except Exception as e:
        traceback.print_exc()
        return jsonify({'success': False, 'message': str(e)}), 500

# ════════════════════════════════════════════
# 邮件服务配置（验证服务、发送服务等）
# 添加 is_valid 字段，只有最后保存的生效
# ════════════════════════════════════════════

def _ensure_email_service_configs_table():
    """确保邮件服务配置表存在"""
    db.session.execute(db.text("""
        CREATE TABLE IF NOT EXISTS email_service_configs (
            id          INT AUTO_INCREMENT PRIMARY KEY,
            name        VARCHAR(100) COMMENT '配置名称',
            provider    VARCHAR(50) COMMENT '服务商: neverbounce, zerobounce, smtp等',
            config_type VARCHAR(50) COMMENT '配置类型: verify, send',
            api_key     VARCHAR(500),
            api_secret  VARCHAR(500),
            endpoint    VARCHAR(500) COMMENT 'API端点',
            extra_config TEXT COMMENT '额外配置JSON',
            is_valid    VARCHAR(10) DEFAULT 'N' COMMENT '是否生效: Y/N',
            note        VARCHAR(500),
            created_at  DATETIME DEFAULT CURRENT_TIMESTAMP,
            updated_at  DATETIME DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
    """))
    db.session.commit()


@settings_bp.route('/api/settings/email-service-configs', methods=['GET'])
def get_email_service_configs():
    """获取邮件服务配置列表"""
    try:
        _ensure_email_service_configs_table()
        config_type = request.args.get('config_type', '')  # verify 或 send
        
        sql = "SELECT * FROM email_service_configs WHERE 1=1"
        params = {}
        if config_type:
            sql += " AND config_type = :config_type"
            params['config_type'] = config_type
        sql += " ORDER BY is_valid DESC, updated_at DESC"
        
        rows = db.session.execute(db.text(sql), params).fetchall()
        
        configs = []
        for r in rows:
            configs.append({
                'id': r.id,
                'name': r.name or '',
                'provider': r.provider or '',
                'config_type': r.config_type or '',
                'api_key_masked': (r.api_key[:4] + '****' + r.api_key[-4:]) if r.api_key and len(r.api_key) > 8 else ('****' if r.api_key else ''),
                'api_secret_masked': (r.api_secret[:4] + '****' + r.api_secret[-4:]) if r.api_secret and len(r.api_secret) > 8 else ('****' if r.api_secret else ''),
                'endpoint': r.endpoint or '',
                'extra_config': r.extra_config or '',
                'is_valid': r.is_valid or 'N',
                'note': r.note or '',
                'created_at': str(r.created_at) if r.created_at else '',
                'updated_at': str(r.updated_at) if r.updated_at else ''
            })
        
        return jsonify({'success': True, 'configs': configs})
    except Exception as e:
        traceback.print_exc()
        return jsonify({'success': False, 'error': str(e)}), 500


@settings_bp.route('/api/settings/email-service-configs/<int:config_id>/reveal', methods=['GET'])
def reveal_email_service_config(config_id):
    """获取完整的 api_key 和 api_secret"""
    row = db.session.execute(
        db.text("SELECT api_key, api_secret FROM email_service_configs WHERE id = :id"),
        {'id': config_id}
    ).fetchone()
    if not row:
        return jsonify({'success': False, 'error': '不存在'}), 404
    return jsonify({'success': True, 'api_key': row.api_key or '', 'api_secret': row.api_secret or ''})


@settings_bp.route('/api/settings/email-service-configs', methods=['POST'])
def add_email_service_config():
    """新增邮件服务配置（新增时自动设为生效，其他同类型的设为无效）"""
    try:
        _ensure_email_service_configs_table()
        d = request.json or {}
        config_type = d.get('config_type', '')
        
        # 先把同类型的其他配置设为无效
        if config_type:
            db.session.execute(db.text("""
                UPDATE email_service_configs SET is_valid = 'N' WHERE config_type = :config_type
            """), {'config_type': config_type})
        
        # 新增配置，设为生效
        db.session.execute(db.text("""
            INSERT INTO email_service_configs 
            (name, provider, config_type, api_key, api_secret, endpoint, extra_config, is_valid, note)
            VALUES (:name, :provider, :config_type, :api_key, :api_secret, :endpoint, :extra_config, 'Y', :note)
        """), {
            'name': d.get('name', ''),
            'provider': d.get('provider', ''),
            'config_type': config_type,
            'api_key': d.get('api_key', ''),
            'api_secret': d.get('api_secret', ''),
            'endpoint': d.get('endpoint', ''),
            'extra_config': d.get('extra_config', ''),
            'note': d.get('note', '')
        })
        db.session.commit()
        return jsonify({'success': True, 'message': '添加成功，已设为当前生效配置'})
    except Exception as e:
        traceback.print_exc()
        return jsonify({'success': False, 'error': str(e)}), 500


@settings_bp.route('/api/settings/email-service-configs/<int:config_id>', methods=['PUT'])
def update_email_service_config(config_id):
    """更新邮件服务配置（更新时自动设为生效，其他同类型的设为无效）"""
    try:
        d = request.json or {}
        
        # 先获取当前配置的类型
        row = db.session.execute(
            db.text("SELECT config_type FROM email_service_configs WHERE id = :id"),
            {'id': config_id}
        ).fetchone()
        
        if not row:
            return jsonify({'success': False, 'error': '配置不存在'}), 404
        
        config_type = d.get('config_type', row.config_type)
        
        # 把同类型的其他配置设为无效
        if config_type:
            db.session.execute(db.text("""
                UPDATE email_service_configs SET is_valid = 'N' WHERE config_type = :config_type
            """), {'config_type': config_type})
        
        # 更新当前配置，设为生效
        db.session.execute(db.text("""
            UPDATE email_service_configs
            SET name=:name, provider=:provider, config_type=:config_type,
                api_key=:api_key, api_secret=:api_secret, endpoint=:endpoint,
                extra_config=:extra_config, is_valid='Y', note=:note, updated_at=NOW()
            WHERE id=:id
        """), {
            'id': config_id,
            'name': d.get('name', ''),
            'provider': d.get('provider', ''),
            'config_type': config_type,
            'api_key': d.get('api_key', ''),
            'api_secret': d.get('api_secret', ''),
            'endpoint': d.get('endpoint', ''),
            'extra_config': d.get('extra_config', ''),
            'note': d.get('note', '')
        })
        db.session.commit()
        return jsonify({'success': True, 'message': '更新成功，已设为当前生效配置'})
    except Exception as e:
        traceback.print_exc()
        return jsonify({'success': False, 'error': str(e)}), 500


@settings_bp.route('/api/settings/email-service-configs/<int:config_id>', methods=['DELETE'])
def delete_email_service_config(config_id):
    """删除邮件服务配置"""
    try:
        db.session.execute(
            db.text("DELETE FROM email_service_configs WHERE id = :id"),
            {'id': config_id}
        )
        db.session.commit()
        return jsonify({'success': True, 'message': '删除成功'})
    except Exception as e:
        return jsonify({'success': False, 'error': str(e)}), 500


@settings_bp.route('/api/settings/email-service-configs/<int:config_id>/activate', methods=['POST'])
def activate_email_service_config(config_id):
    """手动激活某个配置（把同类型其他的设为无效）"""
    try:
        # 先获取当前配置的类型
        row = db.session.execute(
            db.text("SELECT config_type FROM email_service_configs WHERE id = :id"),
            {'id': config_id}
        ).fetchone()
        
        if not row:
            return jsonify({'success': False, 'error': '配置不存在'}), 404
        
        config_type = row.config_type
        
        # 把同类型的其他配置设为无效
        if config_type:
            db.session.execute(db.text("""
                UPDATE email_service_configs SET is_valid = 'N' WHERE config_type = :config_type
            """), {'config_type': config_type})
        
        # 激活当前配置
        db.session.execute(db.text("""
            UPDATE email_service_configs SET is_valid = 'Y', updated_at = NOW() WHERE id = :id
        """), {'id': config_id})
        
        db.session.commit()
        return jsonify({'success': True, 'message': '已激活该配置'})
    except Exception as e:
        traceback.print_exc()
        return jsonify({'success': False, 'error': str(e)}), 500


@settings_bp.route('/api/settings/email-service-configs/active', methods=['GET'])
def get_active_email_service_config():
    """获取当前生效的配置"""
    try:
        config_type = request.args.get('config_type', '')
        
        sql = "SELECT * FROM email_service_configs WHERE is_valid = 'Y'"
        params = {}
        if config_type:
            sql += " AND config_type = :config_type"
            params['config_type'] = config_type
        sql += " LIMIT 1"
        
        row = db.session.execute(db.text(sql), params).fetchone()
        
        if not row:
            return jsonify({'success': True, 'config': None, 'message': '暂无生效配置'})
        
        return jsonify({
            'success': True,
            'config': {
                'id': row.id,
                'name': row.name or '',
                'provider': row.provider or '',
                'config_type': row.config_type or '',
                'api_key': row.api_key or '',
                'api_secret': row.api_secret or '',
                'endpoint': row.endpoint or '',
                'extra_config': row.extra_config or ''
            }
        })
    except Exception as e:
        traceback.print_exc()
        return jsonify({'success': False, 'error': str(e)}), 500
    
KEY_PATTERN = re.compile(r'^[a-z][a-z0-9_]*$')


@settings_bp.route('/api/system-configs', methods=['GET'])
def list_configs():
    rows = SystemConfig.query.order_by(SystemConfig.is_protected.desc(), SystemConfig.config_key).all()
    return jsonify({'success': True, 'data': [r.to_dict() for r in rows]})


@settings_bp.route('/api/system-configs', methods=['POST'])
def create_config():
    """新增配置"""
    try:
        data = request.json or {}
        key = (data.get('config_key') or '').strip()
        value = data.get('config_value', '') or ''
        desc = (data.get('description') or '').strip()
        
        if not key:
            return jsonify({'success': False, 'error': 'key 不能为空'}), 400
        if not KEY_PATTERN.match(key):
            return jsonify({'success': False, 'error': 'key 必须以小写字母开头，仅允许小写字母/数字/下划线'}), 400
        if SystemConfig.query.filter_by(config_key=key).first():
            return jsonify({'success': False, 'error': f'key "{key}" 已存在'}), 400
        
        cfg = SystemConfig(config_key=key, config_value=value, description=desc, is_protected=0)
        db.session.add(cfg)
        db.session.commit()
        _refresh_system_configs()
        return jsonify({'success': True, 'data': cfg.to_dict()})
    except Exception as e:
        import traceback; traceback.print_exc()
        return jsonify({'success': False, 'error': str(e)}), 500


@settings_bp.route('/api/system-configs/<int:cid>', methods=['PUT'])
def update_config(cid):
    """更新（key 不可改，value 和 description 可改）"""
    try:
        cfg = SystemConfig.query.get(cid)
        if not cfg:
            return jsonify({'success': False, 'error': '配置不存在'}), 404
        
        data = request.json or {}
        if 'config_value' in data:
            cfg.config_value = data['config_value'] or ''
        if 'description' in data:
            cfg.description = (data['description'] or '').strip()
        
        db.session.commit()
        _refresh_system_configs()
        return jsonify({'success': True, 'data': cfg.to_dict()})
    except Exception as e:
        import traceback; traceback.print_exc()
        return jsonify({'success': False, 'error': str(e)}), 500


@settings_bp.route('/api/system-configs/<int:cid>', methods=['DELETE'])
def delete_config(cid):
    try:
        cfg = SystemConfig.query.get(cid)
        if not cfg:
            return jsonify({'success': False, 'error': '配置不存在'}), 404
        if cfg.is_protected:
            return jsonify({'success': False, 'error': f'配置 "{cfg.config_key}" 受保护，不可删除'}), 400
        
        db.session.delete(cfg)
        db.session.commit()
        _refresh_system_configs()
        return jsonify({'success': True})
    except Exception as e:
        import traceback; traceback.print_exc()
        return jsonify({'success': False, 'error': str(e)}), 500


@settings_bp.route('/api/system-configs/refresh', methods=['POST'])
def refresh_configs():
    """手动触发配置缓存刷新（一般不用）"""
    _refresh_system_configs()
    return jsonify({'success': True})


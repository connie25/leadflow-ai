# app.py
# Flask 主入口 —— 只负责配置、路由页面跳转，API 路由全部在 routes/ 下

import os
import webbrowser
from flask import Flask, render_template, send_from_directory, redirect, session, request, jsonify
from flask_cors import CORS
from models import db
from routes import register_blueprints   # ← 一行注册所有蓝图
from functools import wraps
from routes.utils import login_required, role_required
import bcrypt
from routes.routes_search import cleanup_stale_tasks
from dotenv import load_dotenv
from routes.routes_url_fetch import cleanup_stale_url_fetch_tasks

load_dotenv()

print('SEARCH_PROVIDER =', os.environ.get('SEARCH_PROVIDER'))
print('SERPER_API_KEY 长度 =', len(os.environ.get('SERPER_API_KEY') or ''))



app = Flask(__name__, template_folder='templates')
CORS(app)

app.secret_key = 'your-super-secret-key-change-this-in-production'
app.config['SQLALCHEMY_DATABASE_URI'] = 'mysql+pymysql://root:123456@localhost/mymailbot'

db.init_app(app)
register_blueprints(app)   # 注册所有 API 蓝图

# # 启动时清理残留 running 任务(防止应用重启造成假死)

with app.app_context():
    cleanup_stale_tasks(app)
    cleanup_stale_url_fetch_tasks(app)  # 新增这行


# ════════════════════════════════════════════
# 页面路由（按需登录校验）
# ════════════════════════════════════════════

# def _render(template):
#     """需要登录的页面统一走这里"""
#     if 'user_id' not in session:
#         return redirect('/')
#     return render_template(template)


 
@app.before_request
def auto_login():
    if 'user_id' not in session:
        session['user_id'] = 1
        session['role'] = 'super_admin'
        session['nickname'] = '测试管理员'


# ════════════════════════════════════════════
# 登录接口，把用户角色存入 session
# ════════════════════════════════════════════
@app.route('/api/login', methods=['POST'])
def login_api():
    try:
        data = request.get_json()
        username = data.get('username')
        password = data.get('password')
        
        # 查数据库验证用户
        user = db.session.execute(
            db.text("SELECT id, nickname, name, email, role, status FROM users WHERE email=:email"),
            {'email': username}
        ).fetchone()
        
        if not user:
            return jsonify({'success': False, 'message': '用户不存在'}), 401
        
        if user.status != 'active':
            return jsonify({'success': False, 'message': '账号已被禁用'}), 401
        
        # 验证密码（假设是明文，生产环境要用 bcrypt）
        if not bcrypt.checkpw(password.encode('utf-8'), user.password.encode('utf-8')):
            return jsonify({'success': False, 'message': '密码错误'}), 401
        
        # 更新最后登录时间
        db.session.execute(
            db.text("UPDATE users SET last_login_at=NOW() WHERE id=:id"),
            {'id': user.id}
        )
        db.session.commit()
        
        session['user_id'] = user.id
        session['username'] = user.email
        session['role'] = user.role
        session['nickname'] = user.nickname or user.name or user.email
        
        return jsonify({
            'success': True,
            'message': '登录成功',
            'user': {
                'id': user.id,
                'nickname': user.nickname or '',
                'role': user.role,
                'email': user.email
            }
        })
    except Exception as e:
        return jsonify({'success': False, 'message': '服务器内部错误'}), 500


def _render(template):
    """不需要登录检查，直接渲染"""
    return render_template(template)

@app.route('/')
def index():
    return redirect('/workbench.html')

@app.route('/workbench.html')
def workbench():
    return render_template('workbench.html')



# 以下页面需要登录
PAGE_ROUTES = {
    '/ai-workspace.html':         'ai-workspace.html',
    '/contacts-list.html':        'contacts-list.html',
    '/data-statistics.html':      'data-statistics.html',
    '/email-feedback.html':       'email-feedback.html',
    '/email-template.html':       'email-template.html',
    '/follow-record.html':        'follow-record.html',
    '/leads-pool.html':           'leads-pool.html',
    '/reminder.html':             'reminder.html',
    '/clean-history.html':        'clean-history.html',
    '/sales-board.html':          'sales-board.html',
    '/send-email.html':           'send-email.html',
    '/send-history.html':         'send-history.html',
    '/settings-account.html':     'settings-account.html',
    '/settings-api.html':         'settings-api.html',
    '/settings-database.html':    'settings-database.html',
    '/settings-email.html':       'settings-email.html',
    '/task-import-url.html':      'task-import-url.html',
    '/task-import.html':          'task-import.html',
    '/task-import-search.html':   'task-import-search.html',
    '/task-import-social.html':   'task-import-social.html',
    '/task-import-customs.html':  'task-import-customs.html',
    '/login.html':                'login.html',     
    '/lead-review.html':          'lead-review.html',
    '/import-history.html':       'import-history.html',
    '/blacklist.html':            'blacklist.html',
    '/convert-history.html':      'convert-history.html',
    '/history.html':              'history.html',
    '/system-settings.html':      'system-settings.html',
    '/search-task-detail.html':   'search-task-detail.html',
    '/whatsapp-templates.html':   'whatsapp-templates.html',
    '/whatsapp-campaigns.html':   'whatsapp-campaigns.htmll',
    '/whatsapp-logs.html':        'whatsapp-logs.html'
}


for _path, _tmpl in PAGE_ROUTES.items():
    # 用默认参数捕获循环变量
    app.add_url_rule(_path, _path, lambda t=_tmpl: _render(t))


# ════════════════════════════════════════════
# 静态文件
# ════════════════════════════════════════════

@app.route('/static/<path:filename>')
def static_files(filename):
    return send_from_directory('static', filename)


# ════════════════════════════════════════════
# 启动
# ════════════════════════════════════════════

if __name__ == '__main__':
    if os.environ.get('WERKZEUG_RUN_MAIN') == 'true':
        webbrowser.open('http://127.0.0.1:5000/')
    app.run(debug=True, port=5000)


# #登录保护，未登录跳转到登录页
# @app.before_request
# def check_login():
#     # 不需要验证的路径
#     open_paths = ['/login.html', '/api/login', '/api/logout', '/static', '/favicon', '/track']
#     open_paths = ['/login.html', '/api/login', '/static']
#     if any(request.path.startswith(p) for p in open_paths):
#         return
#     if not session.get('user_id'):
#         if request.path.startswith('/api/'):
#             return jsonify({'success': False, 'message': '未登录'}), 401
#         return redirect('/login.html')
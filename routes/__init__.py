# routes/__init__.py
# 统一注册所有蓝图

from .routes_excel           import cleaner_bp
from .leads                  import leads_bp
from .customers              import customers_bp
from .import_logs            import import_logs_bp
from .settings               import settings_bp
from .routes_ocr             import ocr_bp
from .routes_customs         import customs_bp
from .routes_review          import review_bp
from .templates              import templates_bp
from .routes_contacts        import contacts_bp
from .routes_clean_history   import clean_history_bp
from .routes_email           import email_bp
from .routes_hunter          import hunter_bp
from .operation_logs         import op_logs_bp
from .routes_statistics      import statistics_bp
from .routes_todos           import todos_bp
from .routes_reminders       import reminders_bp
from .routes_search          import search_bp
from .routes_url_fetch       import url_fetch_bp
from .routes_whatsapp        import whatsapp_bp, start_scheduler






def register_blueprints(app):
    """在 app.py 中调用此函数一次性注册所有蓝图"""
    app.register_blueprint(cleaner_bp)
    app.register_blueprint(leads_bp)
    app.register_blueprint(customers_bp)
    app.register_blueprint(import_logs_bp)
    app.register_blueprint(settings_bp)
    app.register_blueprint(ocr_bp)
    app.register_blueprint(customs_bp)
    app.register_blueprint(review_bp)
    app.register_blueprint(templates_bp)
    app.register_blueprint(contacts_bp)
    app.register_blueprint(clean_history_bp)
    app.register_blueprint(email_bp)
    app.register_blueprint(hunter_bp)
    app.register_blueprint(op_logs_bp)
    app.register_blueprint(statistics_bp)
    app.register_blueprint(todos_bp)
    app.register_blueprint(reminders_bp)
    app.register_blueprint(search_bp)
    app.register_blueprint(url_fetch_bp)
    app.register_blueprint(whatsapp_bp)
    start_scheduler(app)



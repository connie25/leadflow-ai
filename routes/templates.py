# routes/templates.py
import traceback
from flask import Blueprint, request, jsonify
from models import db
from .utils import _log_operation_raw

templates_bp = Blueprint("templates", __name__)


# ════════════════════════════════════════════
# 分类接口
# ════════════════════════════════════════════

@templates_bp.route('/api/templates/categories', methods=['GET'])
def get_categories():
    try:
        rows = db.session.execute(db.text(
            "SELECT id, name, parent_id, sort_order FROM template_categories ORDER BY parent_id, sort_order, id"
        )).fetchall()

        # 组装树形结构
        parents = [{'id': r.id, 'name': r.name, 'children': []} for r in rows if r.parent_id is None]
        children = [{'id': r.id, 'name': r.name, 'parent_id': r.parent_id} for r in rows if r.parent_id is not None]
        for child in children:
            for parent in parents:
                if parent['id'] == child['parent_id']:
                    parent['children'].append(child)
        return jsonify({'success': True, 'categories': parents})
    except Exception as e:
        return jsonify({'success': False, 'error': str(e)}), 500


@templates_bp.route('/api/templates/categories', methods=['POST'])
def add_category():
    try:
        d = request.json or {}
        name = d.get('name', '').strip()
        pid = d.get('parent_id') or None
        if not name:
            return jsonify({'success': False, 'error': '分类名称必填'}), 400
        
        exists = db.session.execute(db.text(
            "SELECT COUNT(*) FROM template_categories WHERE name=:name AND "
            + ("parent_id IS NULL" if pid is None else "parent_id=:pid")
        ), {'name': name, 'pid': pid} if pid else {'name': name}).scalar()
        if exists > 0:
            return jsonify({'success': False, 'error': '同级下已存在同名分类'}), 400
        
        result = db.session.execute(db.text(
            "INSERT INTO template_categories (name, parent_id) VALUES (:name, :pid)"
        ), {'name': name, 'pid': pid})
        new_id = result.lastrowid
        
        # 算父分类名（用于日志展示）
        parent_name = ''
        if pid:
            p = db.session.execute(db.text(
                "SELECT name FROM template_categories WHERE id=:id"
            ), {'id': pid}).fetchone()
            parent_name = p.name if p else ''
        display_name = f'{parent_name} / {name}' if parent_name else name
        
        _log_operation_raw(
            entity_type='template_category',
            entity_id=new_id,
            operation='create',
            entity_company=display_name,
            snapshot={'name': name, 'parent_id': pid, 'parent_name': parent_name},
            source='template_manage',
        )
        
        db.session.commit()
        return jsonify({'success': True, 'message': '添加成功'})
    except Exception as e:
        return jsonify({'success': False, 'error': str(e)}), 500


@templates_bp.route('/api/templates/categories/<int:cat_id>', methods=['PUT'])
def update_category(cat_id):
    try:
        d = request.json or {}
        name = d.get('name', '').strip()
        if not name:
            return jsonify({'success': False, 'error': '分类名称必填'}), 400
        
        cur = db.session.execute(db.text(
            "SELECT name, parent_id FROM template_categories WHERE id=:id"
        ), {'id': cat_id}).fetchone()
        if not cur:
            return jsonify({'success': False, 'error': '分类不存在'}), 404
        pid = cur.parent_id
        old_name = cur.name
        
        exists = db.session.execute(db.text(
            "SELECT COUNT(*) FROM template_categories WHERE name=:name AND id<>:id AND "
            + ("parent_id IS NULL" if pid is None else "parent_id=:pid")
        ), {'name': name, 'id': cat_id, 'pid': pid} if pid else {'name': name, 'id': cat_id}).scalar()
        if exists > 0:
            return jsonify({'success': False, 'error': '同级下已存在同名分类'}), 400
        
        db.session.execute(db.text(
            "UPDATE template_categories SET name=:name WHERE id=:id"
        ), {'name': name, 'id': cat_id})
        
        if old_name != name:
            _log_operation_raw(
                entity_type='template_category',
                entity_id=cat_id,
                operation='update',
                entity_company=name,
                changes={'name': {'old': old_name, 'new': name}},
                source='template_manage',
            )
        
        db.session.commit()
        return jsonify({'success': True})
    except Exception as e:
        return jsonify({'success': False, 'error': str(e)}), 500


@templates_bp.route('/api/templates/categories/<int:cat_id>', methods=['DELETE'])
def delete_category(cat_id):
    try:
        # 检查是否有子分类
        sub_count = db.session.execute(db.text(
            "SELECT COUNT(*) FROM template_categories WHERE parent_id=:id"
        ), {'id': cat_id}).scalar()
        if sub_count > 0:
            return jsonify({'success': False, 'error': f'该分类下有 {sub_count} 个子分类,请先删除子分类'}), 400

        # 原本的模板数量检查继续保留
        count = db.session.execute(db.text(
            "SELECT COUNT(*) FROM email_templates WHERE category_id=:id"
        ), {'id': cat_id}).scalar()
        if count > 0:
            return jsonify({'success': False, 'error': f'该分类下有 {count} 个模板,请先移除'}), 400
        
        old = db.session.execute(db.text(
            "SELECT name, parent_id FROM template_categories WHERE id=:id"
        ), {'id': cat_id}).fetchone()
        if not old:
            return jsonify({'success': False, 'error': '分类不存在'}), 404
        
        db.session.execute(db.text(
            "DELETE FROM template_categories WHERE id=:id"
        ), {'id': cat_id})
        
        _log_operation_raw(
            entity_type='template_category',
            entity_id=cat_id,
            operation='delete',
            entity_company=old.name or '',
            snapshot={'name': old.name, 'parent_id': old.parent_id},
            source='template_manage',
        )
        
        db.session.commit()
        return jsonify({'success': True})
    except Exception as e:
        return jsonify({'success': False, 'error': str(e)}), 500
    


# ════════════════════════════════════════════
# 模板接口
# ════════════════════════════════════════════

@templates_bp.route('/api/templates', methods=['GET'])
def get_templates():
    try:
        category_id = request.args.get('category_id', type=int)
        search = request.args.get('search', '').strip()

        where = ['1=1']
        include_inactive = request.args.get('include_inactive', '1') == '1'
        if not include_inactive:
            where.append('is_active=1')
        params = {}
        if category_id:
            where.append('category_id=:cid')
            params['cid'] = category_id
        if search:
            where.append('(name LIKE :s OR subject LIKE :s)')
            params['s'] = f'%{search}%'

        rows = db.session.execute(db.text(f"""
            SELECT id, name, subject, body, category_id, lang, is_active, is_default, created_at, updated_at
            FROM email_templates WHERE {' AND '.join(where)} ORDER BY id DESC
        """), params).fetchall()

        # 总数
        total = db.session.execute(db.text("SELECT COUNT(*) FROM email_templates")).scalar()

        return jsonify({'success': True, 'total': total, 'templates': [{
            'id': r.id, 'name': r.name, 'subject': r.subject or '',
            'body': r.body or '', 'category_id': r.category_id,
            'lang': r.lang or 'zh',
            'is_active': r.is_active,
            'is_default': r.is_default,
            'created_at': r.created_at.strftime('%Y/%m/%d') if r.created_at else '',
            'updated_at': r.updated_at.strftime('%Y/%m/%d') if r.updated_at else '',
            'body_preview': (r.body or '')[:80] + '...' if r.body and len(r.body) > 80 else (r.body or '')
        } for r in rows]})
    except Exception as e:
        traceback.print_exc()
        return jsonify({'success': False, 'error': str(e)}), 500


@templates_bp.route('/api/templates', methods=['POST'])
def add_template():
    try:
        d = request.json or {}
        name = d.get('name', '').strip()
        if not name:
            return jsonify({'success': False, 'error': '模板名称必填'}), 400
        
        exists = db.session.execute(db.text(
            "SELECT COUNT(*) FROM email_templates WHERE name=:name"
        ), {'name': name}).scalar()
        if exists > 0:
            return jsonify({'success': False, 'error': '模板名称已存在'}), 400
        
        result = db.session.execute(db.text("""
            INSERT INTO email_templates (name, subject, body, category_id, lang, is_active, is_default)
            VALUES (:name, :subject, :body, :category_id, :lang, 1, 0)
        """), {
            'name': name, 'subject': d.get('subject', ''),
            'body': d.get('body', ''), 'category_id': d.get('category_id') or None,
            'lang': d.get('lang', 'zh')
        })
        new_id = result.lastrowid
        
        _log_operation_raw(
            entity_type='email_template',
            entity_id=new_id,
            operation='create',
            entity_company=name,
            snapshot={
                'name': name,
                'subject': d.get('subject', ''),
                'body': d.get('body', ''),
                'category_id': d.get('category_id') or None,
                'lang': d.get('lang', 'zh'),
                'is_active': 1,
                'is_default': 0,
            },
            source='template_manage',
        )
        
        db.session.commit()
        return jsonify({'success': True, 'message': '创建成功'})
    except Exception as e:
        return jsonify({'success': False, 'error': str(e)}), 500


@templates_bp.route('/api/templates/<int:tpl_id>', methods=['GET'])
def get_template(tpl_id):
    try:
        r = db.session.execute(db.text(
            "SELECT * FROM email_templates WHERE id=:id"
        ), {'id': tpl_id}).fetchone()
        if not r:
            return jsonify({'success': False, 'error': '不存在'}), 404
        return jsonify({'success': True, 'template': {
            'id': r.id, 'name': r.name, 'subject': r.subject or '',
            'body': r.body or '', 'category_id': r.category_id, 'lang': r.lang or 'zh'
        }})
    except Exception as e:
        return jsonify({'success': False, 'error': str(e)}), 500


@templates_bp.route('/api/templates/<int:tpl_id>', methods=['PUT'])
def update_template(tpl_id):
    try:
        d = request.json or {}
        name = d.get('name', '').strip()
        if not name:
            return jsonify({'success': False, 'error': '模板名称必填'}), 400
        
        exists = db.session.execute(db.text(
            "SELECT COUNT(*) FROM email_templates WHERE name=:name AND id<>:id"
        ), {'name': name, 'id': tpl_id}).scalar()
        if exists > 0:
            return jsonify({'success': False, 'error': '模板名称已存在'}), 400
        
        old = db.session.execute(db.text(
            "SELECT name, subject, body, category_id, lang, is_active, is_default FROM email_templates WHERE id=:id"
        ), {'id': tpl_id}).fetchone()
        if not old:
            return jsonify({'success': False, 'error': '模板不存在'}), 404
        
        new_data = {
            'name': name,
            'subject': d.get('subject', ''),
            'body': d.get('body', ''),
            'category_id': d.get('category_id') or None,
            'lang': d.get('lang', 'zh'),
        }
        
        changes = {}
        for k in ['name', 'subject', 'body', 'category_id', 'lang']:
            old_v = getattr(old, k, None)
            new_v = new_data[k]
            if (old_v or '') != (new_v or ''):
                changes[k] = {'old': old_v, 'new': new_v}
        
        db.session.execute(db.text("""
            UPDATE email_templates SET name=:name, subject=:subject, body=:body,
            category_id=:category_id, lang=:lang, updated_at=NOW() WHERE id=:id
        """), {**new_data, 'id': tpl_id})
        
        if changes:
            _log_operation_raw(
                entity_type='email_template',
                entity_id=tpl_id,
                operation='update',
                entity_company=name,
                changes=changes,
                snapshot={**new_data, 'is_active': old.is_active, 'is_default': old.is_default},
                source='template_manage',
            )
        
        db.session.commit()
        return jsonify({'success': True, 'message': '更新成功'})
    except Exception as e:
        return jsonify({'success': False, 'error': str(e)}), 500


@templates_bp.route('/api/templates/<int:tpl_id>', methods=['DELETE'])
def delete_template(tpl_id):
    try:
        old = db.session.execute(db.text(
            "SELECT name, subject, body, category_id, lang, is_active, is_default FROM email_templates WHERE id=:id"
        ), {'id': tpl_id}).fetchone()
        if not old:
            return jsonify({'success': False, 'error': '模板不存在'}), 404
        
        db.session.execute(db.text("DELETE FROM email_templates WHERE id=:id"), {'id': tpl_id})
        
        _log_operation_raw(
            entity_type='email_template',
            entity_id=tpl_id,
            operation='delete',
            entity_company=old.name or '',
            snapshot={
                'name': old.name, 'subject': old.subject, 'body': old.body,
                'category_id': old.category_id, 'lang': old.lang,
                'is_active': old.is_active, 'is_default': old.is_default,
            },
            source='template_manage',
        )
        
        db.session.commit()
        return jsonify({'success': True})
    except Exception as e:
        return jsonify({'success': False, 'error': str(e)}), 500
    
@templates_bp.route('/api/templates/<int:tpl_id>/toggle-active', methods=['POST'])
def toggle_template_active(tpl_id):
    try:
        old = db.session.execute(db.text(
            "SELECT name, is_active, is_default FROM email_templates WHERE id=:id"
        ), {'id': tpl_id}).fetchone()
        if not old:
            return jsonify({'success': False, 'error': '模板不存在'}), 404
        
        new_active = 0 if old.is_active else 1
        # 禁用时同步取消默认
        new_default = old.is_default if new_active else 0
        
        db.session.execute(db.text(
            "UPDATE email_templates SET is_active=:a, is_default=:d, updated_at=NOW() WHERE id=:id"
        ), {'a': new_active, 'd': new_default, 'id': tpl_id})
        
        op = 'enable' if new_active else 'disable'
        changes = {'is_active': {'old': old.is_active, 'new': new_active}}
        if old.is_default and not new_default:
            changes['is_default'] = {'old': 1, 'new': 0}
        
        _log_operation_raw(
            entity_type='email_template',
            entity_id=tpl_id,
            operation=op,
            entity_company=old.name or '',
            changes=changes,
            source='template_manage',
        )
        
        db.session.commit()
        return jsonify({'success': True, 'is_active': new_active})
    except Exception as e:
        return jsonify({'success': False, 'error': str(e)}), 500
    
@templates_bp.route('/api/templates/<int:tpl_id>/set-default', methods=['POST'])
def set_template_default(tpl_id):
    try:
        cur = db.session.execute(db.text(
            "SELECT name, category_id, is_active, is_default FROM email_templates WHERE id=:id"
        ), {'id': tpl_id}).fetchone()
        if not cur:
            return jsonify({'success': False, 'error': '模板不存在'}), 404
        if not cur.is_active:
            return jsonify({'success': False, 'error': '已禁用的模板不能设为默认'}), 400
        if cur.is_default:
            return jsonify({'success': False, 'error': '该模板已是默认'}), 400
        if cur.category_id is None:
            return jsonify({'success': False, 'error': '未分类的模板不能设为默认'}), 400
        
        # 取消同分类下原默认
        db.session.execute(db.text(
            "UPDATE email_templates SET is_default=0 WHERE category_id=:cid AND is_default=1"
        ), {'cid': cur.category_id})
        
        # 设当前为默认
        db.session.execute(db.text(
            "UPDATE email_templates SET is_default=1, updated_at=NOW() WHERE id=:id"
        ), {'id': tpl_id})
        
        _log_operation_raw(
            entity_type='email_template',
            entity_id=tpl_id,
            operation='set_default',
            entity_company=cur.name or '',
            changes={'is_default': {'old': 0, 'new': 1}},
            source='template_manage',
        )
        
        db.session.commit()
        return jsonify({'success': True})
    except Exception as e:
        return jsonify({'success': False, 'error': str(e)}), 500
    
@templates_bp.route('/api/templates/polish', methods=['POST'])
def polish_template():
    """
    AI 润色模板的主题和正文。
    入参: { subject, body, style, lang }
    返回: { success, subject, body }
    """
    from .utils import call_gemini
    import json
    import traceback
    
    try:
        d = request.json or {}
        subject = (d.get('subject') or '').strip()
        body = (d.get('body') or '').strip()
        style = (d.get('style') or 'professional').strip()
        lang = (d.get('lang') or 'en').strip()
        
        if not body and not subject:
            return jsonify({'success': False, 'error': '请先填写主题或正文'}), 400
        
        # 风格描述
        style_desc = {
            'professional': 'professional, formal, business-appropriate',
            'friendly':     'warm, friendly, approachable, but still professional',
            'concise':      'concise and direct, cut all unnecessary words, get to the point fast',
            'detailed':     'more detailed and informative, expand key points with concrete value',
            'persuasive':   'persuasive, like a paying customer reading it would feel compelled to reply',
        }.get(style, 'professional')
        
        lang_desc = {
            'en': 'English',
            'zh': '中文（Simplified Chinese）',
        }.get(lang, 'English')
        
        prompt = f"""You are an expert B2B email copywriter. Polish the email below.

ORIGINAL EMAIL:
Subject: {subject or '(empty)'}

Body:
{body or '(empty)'}

REQUIREMENTS:
- Output language: {lang_desc}
- Tone/style: {style_desc}
- Keep the core meaning, intent, and any specific facts (product names, numbers, links, signatures)
- Fix grammar/spelling/awkward phrasing
- Keep similar length to the original (do not expand more than 30%)
- Do NOT add salesy clichés like "best in industry", "world-leading", "revolutionary"
- Do NOT add a brand new call-to-action; respect what the original wanted
- If subject is empty, generate a fitting subject (under 70 chars). If body is empty, only polish subject.

OUTPUT FORMAT:
Return ONLY valid JSON, no markdown, no code fences:
{{
  "subject": "polished subject",
  "body": "polished body, line breaks as \\n"
}}
"""
        
        ai_text = call_gemini(prompt)
        if not ai_text:
            return jsonify({'success': False, 'error': 'AI 调用失败'}), 500
        
        cleaned = ai_text.strip()
        if cleaned.startswith('```'):
            cleaned = cleaned.strip('`').strip()
            if cleaned.startswith('json'):
                cleaned = cleaned[4:].strip()
        
        try:
            result = json.loads(cleaned)
        except json.JSONDecodeError:
            return jsonify({
                'success': False,
                'error': 'AI 返回格式解析失败',
                'raw': ai_text[:500]
            }), 500
        
        return jsonify({
            'success': True,
            'subject': result.get('subject', subject) or subject,
            'body': result.get('body', body) or body,
        })
    
    except Exception as e:
        traceback.print_exc()
        return jsonify({'success': False, 'error': str(e)}), 500
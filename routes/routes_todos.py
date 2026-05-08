"""每日待办接口"""
from flask import Blueprint, jsonify, request
from datetime import datetime, date
from models import Todo, db
from .utils import _current_operator

todos_bp = Blueprint('todos', __name__)


@todos_bp.route('/api/todos', methods=['GET'])
def list_todos():
    """列表 + 统计"""
    try:
        status = request.args.get('status', '')
        date_str = request.args.get('date', '')
        priority = request.args.get('priority', '')
        
        q = Todo.query
        if status in ('pending', 'done'):
            q = q.filter(Todo.status == status)
        if date_str:
            try:
                d = datetime.strptime(date_str, '%Y-%m-%d').date()
                q = q.filter(Todo.due_date == d)
            except ValueError:
                pass
        if priority in ('high', 'medium', 'low'):
            q = q.filter(Todo.priority == priority)
        
        todos = q.order_by(Todo.status.asc(), Todo.priority.desc(), Todo.due_date.asc()).all()
        
        items = []
        for t in todos:
            items.append({
                'id': t.id,
                'title': t.title,
                'description': t.description or '',
                'priority': t.priority or 'medium',
                'due_date': t.due_date.strftime('%Y-%m-%d') if t.due_date else None,
                'status': t.status,
                'created_at': t.created_at.strftime('%Y-%m-%d %H:%M') if t.created_at else None,
                'completed_at': t.completed_at.strftime('%Y-%m-%d %H:%M') if t.completed_at else None,
            })
        
        # 顶部统计
        today = date.today()
        today_pending = Todo.query.filter(Todo.due_date == today, Todo.status == 'pending').count()
        high_priority = Todo.query.filter(Todo.priority == 'high', Todo.status == 'pending').count()
        today_done = Todo.query.filter(
            Todo.status == 'done',
            db.func.date(Todo.completed_at) == today
        ).count()
        
        return jsonify({
            'success': True,
            'items': items,
            'stats': {
                'today_pending': today_pending,
                'high_priority': high_priority,
                'today_done': today_done,
            }
        })
    except Exception as e:
        import traceback
        traceback.print_exc()
        return jsonify({'success': False, 'error': str(e)}), 500


@todos_bp.route('/api/todos', methods=['POST'])
def create_todo():
    try:
        d = request.get_json() or {}
        title = (d.get('title') or '').strip()
        if not title:
            return jsonify({'success': False, 'error': '标题不能为空'}), 400
        
        op_id, op_name = _current_operator()
        todo = Todo(
            title=title,
            description=d.get('description', ''),
            priority=d.get('priority', 'medium'),
            due_date=datetime.strptime(d['due_date'], '%Y-%m-%d').date() if d.get('due_date') else None,
            status='pending',
            operator_id=op_id,
            operator_name=op_name,
        )
        db.session.add(todo)
        db.session.commit()
        return jsonify({'success': True, 'id': todo.id})
    except Exception as e:
        import traceback
        traceback.print_exc()
        return jsonify({'success': False, 'error': str(e)}), 500


@todos_bp.route('/api/todos/<int:tid>', methods=['PUT'])
def update_todo(tid):
    try:
        todo = Todo.query.get(tid)
        if not todo:
            return jsonify({'success': False, 'error': '任务不存在'}), 404
        
        d = request.get_json() or {}
        if 'title' in d:
            todo.title = d['title'].strip()
        if 'description' in d:
            todo.description = d['description']
        if 'priority' in d and d['priority'] in ('high', 'medium', 'low'):
            todo.priority = d['priority']
        if 'due_date' in d:
            todo.due_date = datetime.strptime(d['due_date'], '%Y-%m-%d').date() if d['due_date'] else None
        if 'status' in d and d['status'] in ('pending', 'done'):
            old_status = todo.status
            todo.status = d['status']
            if d['status'] == 'done' and old_status != 'done':
                todo.completed_at = datetime.utcnow()
            elif d['status'] == 'pending':
                todo.completed_at = None
        
        db.session.commit()
        return jsonify({'success': True})
    except Exception as e:
        import traceback
        traceback.print_exc()
        return jsonify({'success': False, 'error': str(e)}), 500


@todos_bp.route('/api/todos/<int:tid>', methods=['DELETE'])
def delete_todo(tid):
    try:
        todo = Todo.query.get(tid)
        if not todo:
            return jsonify({'success': False, 'error': '任务不存在'}), 404
        db.session.delete(todo)
        db.session.commit()
        return jsonify({'success': True})
    except Exception as e:
        import traceback
        traceback.print_exc()
        return jsonify({'success': False, 'error': str(e)}), 500
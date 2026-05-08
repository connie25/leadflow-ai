# routes/operation_logs.py
# 操作日志查询接口

from flask import Blueprint, request, jsonify
from datetime import datetime, timedelta
from models import db, OperationLog

op_logs_bp = Blueprint('op_logs', __name__)


@op_logs_bp.route('/api/operation-logs', methods=['GET'])
def get_operation_logs():
    try:
        # 分页
        page = int(request.args.get('page', 1))
        page_size = min(int(request.args.get('page_size', 20)), 200)

        # 筛选
        entity_type = request.args.get('entity_type', '').strip()      # lead / contact
        operation = request.args.get('operation', '').strip()          # create / update / delete
        operator_id = request.args.get('operator_id', '').strip()
        search = request.args.get('search', '').strip()                # 按公司名或操作人模糊搜
        start_date = request.args.get('start_date', '').strip()        # YYYY-MM-DD
        end_date = request.args.get('end_date', '').strip()            # YYYY-MM-DD
        source = request.args.get('source', '').strip()

        query = OperationLog.query

        if entity_type:
            query = query.filter(OperationLog.entity_type == entity_type)
        if operation:
            query = query.filter(OperationLog.operation == operation)
        if operator_id:
            try:
                query = query.filter(OperationLog.operator_id == int(operator_id))
            except ValueError:
                pass
        if source:
            query = query.filter(OperationLog.source == source)
        if search:
            query = query.filter(db.or_(
                OperationLog.entity_company.ilike(f'%{search}%'),
                OperationLog.operator_name.ilike(f'%{search}%'),
            ))
        if start_date:
            try:
                dt = datetime.strptime(start_date, '%Y-%m-%d')
                query = query.filter(OperationLog.created_at >= dt)
            except ValueError:
                pass
        if end_date:
            try:
                # end_date 包含当天，所以加一天作为右边界
                dt = datetime.strptime(end_date, '%Y-%m-%d') + timedelta(days=1)
                query = query.filter(OperationLog.created_at < dt)
            except ValueError:
                pass

        total = query.count()

        # 各类型统计（当前筛选下）
        stats_rows = db.session.query(
            OperationLog.operation, db.func.count(OperationLog.id)
        ).filter(
            OperationLog.id.in_(db.select(query.with_entities(OperationLog.id).subquery()))
        ).group_by(OperationLog.operation).all()
        stats = {'total': total, 'create': 0, 'update': 0, 'delete': 0}
        for op, cnt in stats_rows:
            if op in stats:
                stats[op] = cnt

        rows = query.order_by(OperationLog.created_at.desc(), OperationLog.id.desc()) \
                    .offset((page - 1) * page_size).limit(page_size).all()

        return jsonify({
            'success': True,
            'total': total,
            'stats': stats,
            'page': page,
            'page_size': page_size,
            'data': [r.to_dict() for r in rows]
        })
    except Exception as e:
        import traceback
        traceback.print_exc()
        return jsonify({'success': False, 'error': str(e)}), 500


@op_logs_bp.route('/api/operation-logs/operators', methods=['GET'])
def get_operators():
    """返回所有出现过的操作人列表（每个 operator_id 取最新 operator_name）"""
    try:
        # 子查询：每个 operator_id 对应的最大 log id（最新写入的）
        latest_log_ids = db.session.query(
            db.func.max(OperationLog.id).label('max_id')
        ).filter(
            OperationLog.operator_id.isnot(None)
        ).group_by(OperationLog.operator_id).subquery()

        rows = db.session.query(
            OperationLog.operator_id, OperationLog.operator_name
        ).filter(
            OperationLog.id.in_(db.select(latest_log_ids))
        ).all()

        operators = sorted(
            [{'id': uid, 'name': name or f'user_{uid}'} for uid, name in rows if uid],
            key=lambda x: x['id']
        )

        return jsonify({'success': True, 'data': operators})
    except Exception as e:
        import traceback; traceback.print_exc()
        return jsonify({'success': False, 'error': str(e)}), 500
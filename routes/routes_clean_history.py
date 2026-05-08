from flask import Blueprint, request, jsonify
from models import db, Lead
from datetime import datetime, timedelta
from sqlalchemy import func, text
from models import db, Lead, Contact, ApiConfig, CleanHistory

clean_history_bp = Blueprint('clean_history', __name__)


def save_clean_history(lead_id, field_name, old_value, new_value, clean_type, clean_result, error_msg=None):
    """保存清洗历史记录"""
    history = CleanHistory(
        lead_id=lead_id,
        field_name=field_name,
        old_value=old_value,
        new_value=new_value,
        clean_type=clean_type,
        clean_result=clean_result,
        error_msg=error_msg
    )
    db.session.add(history)
    return history


@clean_history_bp.route('/api/clean-history', methods=['GET'])
def get_clean_history():
    """获取清洗历史列表"""
    page = request.args.get('page', 1, type=int)
    page_size = request.args.get('page_size', 20, type=int)
    search = request.args.get('search', '')
    clean_type = request.args.get('type', '') or request.args.get('clean_type', '')
    clean_result = request.args.get('result', '') or request.args.get('clean_result', '')
    field_name = request.args.get('field', '')
    date_range = request.args.get('date_range', '') # today, week, month
    operator_id = request.args.get('operator_id', '')
    
    query = CleanHistory.query
    
    # 按清洗类型筛选
    if clean_type:
        query = query.filter(CleanHistory.clean_type == clean_type)
    
    # 按清洗结果筛选
    if clean_result:
        query = query.filter(CleanHistory.clean_result == clean_result)


    if field_name:
        query = query.filter(CleanHistory.field_name == field_name)
    
    if operator_id:
        try:
            query = query.filter(CleanHistory.operator_id == int(operator_id))
        except ValueError:
            pass
    
    # 按时间范围筛选
    if date_range == 'today':
        today = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)
        query = query.filter(CleanHistory.created_at >= today)
    elif date_range == 'week':
        week_ago = datetime.now() - timedelta(days=7)
        query = query.filter(CleanHistory.created_at >= week_ago)
    elif date_range == 'month':
        month_ago = datetime.now() - timedelta(days=30)
        query = query.filter(CleanHistory.created_at >= month_ago)
    
    # 搜索（关联lead表）
    if search:
        # 先获取匹配的lead_ids
        lead_ids = db.session.query(Lead.id).filter(
            db.or_(
                Lead.name.ilike(f'%{search}%'),
                Lead.company.ilike(f'%{search}%'),
                Lead.email.ilike(f'%{search}%')
            )
        ).all()
        lead_ids = [l[0] for l in lead_ids]
        if lead_ids:
            query = query.filter(CleanHistory.lead_id.in_(lead_ids))
        else:
            # 没有匹配的lead，返回空
            return jsonify({
                'success': True,
                'data': [],
                'total': 0,
                'page': page,
                'page_size': page_size,
                'stats': get_clean_stats()
            })
    
    total = query.count()
    records = query.order_by(CleanHistory.created_at.desc()).offset((page - 1) * page_size).limit(page_size).all()
    
    # 关联lead信息
    result = []
    for r in records:
        data = r.to_dict()
        lead = Lead.query.get(r.lead_id)
        if lead:
            data['lead_name'] = lead.name or ''
            data['lead_company'] = lead.company or ''
            data['lead_email'] = lead.email or ''
        else:
            data['lead_name'] = '已删除'
            data['lead_company'] = ''
            data['lead_email'] = ''
        result.append(data)
    
    return jsonify({
        'success': True,
        'data': result,
        'total': total,
        'page': page,
        'page_size': page_size,
        'stats': get_clean_stats()
    })


def get_clean_stats():
    """获取清洗统计"""
    today = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)
    
    # 今日清洗数
    today_count = CleanHistory.query.filter(CleanHistory.created_at >= today).count()
    
    # 总清洗数
    total_count = CleanHistory.query.count()
    
    # 按类型统计
    verify_count = CleanHistory.query.filter(CleanHistory.clean_type == 'verify').count()
    format_count = CleanHistory.query.filter(CleanHistory.clean_type == 'format').count()
    fill_count = CleanHistory.query.filter(CleanHistory.clean_type == 'fill').count()
    dedupe_count = CleanHistory.query.filter(CleanHistory.clean_type == 'dedupe').count()
    
    # 按结果统计
    valid_count = CleanHistory.query.filter(CleanHistory.clean_result == 'valid').count()
    invalid_count = CleanHistory.query.filter(CleanHistory.clean_result == 'invalid').count()
    cleaned_count = CleanHistory.query.filter(CleanHistory.clean_result == 'cleaned').count()
    duplicate_count = CleanHistory.query.filter(CleanHistory.clean_result == 'duplicate').count()
    
    return {
        'today': today_count,
        'total': total_count,
        'by_type': {
            'verify': verify_count,
            'format': format_count,
            'fill': fill_count,
            'dedupe': dedupe_count
        },
        'by_result': {
            'valid': valid_count,
            'invalid': invalid_count,
            'cleaned': cleaned_count,
            'duplicate': duplicate_count
        }
    }


@clean_history_bp.route('/api/clean-history/stats', methods=['GET'])
def get_stats():
    """获取清洗统计数据"""
    return jsonify({
        'success': True,
        'stats': get_clean_stats()
    })


@clean_history_bp.route('/api/clean-history/trend', methods=['GET'])
def get_trend():
    """获取清洗趋势（最近7天）"""
    days = request.args.get('days', 7, type=int)
    
    result = []
    for i in range(days - 1, -1, -1):
        date = datetime.now() - timedelta(days=i)
        start = date.replace(hour=0, minute=0, second=0, microsecond=0)
        end = start + timedelta(days=1)
        
        count = CleanHistory.query.filter(
            CleanHistory.created_at >= start,
            CleanHistory.created_at < end
        ).count()
        
        result.append({
            'date': start.strftime('%m/%d'),
            'count': count
        })
    
    return jsonify({
        'success': True,
        'data': result
    })


@clean_history_bp.route('/api/clean-history/<int:lead_id>', methods=['GET'])
def get_lead_history(lead_id):
    """获取某个线索的清洗历史"""
    records = CleanHistory.query.filter(CleanHistory.lead_id == lead_id).order_by(CleanHistory.created_at.desc()).all()
    
    return jsonify({
        'success': True,
        'data': [r.to_dict() for r in records]
    })


@clean_history_bp.route('/api/clean-history/clear', methods=['POST'])
def clear_history():
    """清空历史记录（可选时间范围）"""
    data = request.get_json()
    before_days = data.get('before_days', 0)  # 0表示全部清空
    
    if before_days > 0:
        before_date = datetime.now() - timedelta(days=before_days)
        count = CleanHistory.query.filter(CleanHistory.created_at < before_date).delete()
    else:
        count = CleanHistory.query.delete()
    
    db.session.commit()
    
    return jsonify({
        'success': True,
        'message': f'已清除 {count} 条记录'
    })

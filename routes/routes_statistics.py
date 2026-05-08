"""数据统计接口"""
from flask import Blueprint, jsonify, request
from sqlalchemy import func, text
from datetime import datetime, timedelta
from models import Contact, db


statistics_bp = Blueprint('statistics', __name__)


# 状态枚举顺序(用于漏斗、饼图等)
STATUS_ORDER = ['新线索', '已联系', '感兴趣', '已成交', '已流失']

# 漏斗里的"意向客户"对应 contacts.status='感兴趣',前端示定名调
FUNNEL_LABEL_MAP = {
    '新线索': '新线索',
    '已联系': '已联系',
    '感兴趣': '意向客户',  # 漏斗里改名
    '已成交': '已成交',
}


def _range_to_days(range_str):
    """range 参数 → 天数"""
    return {'7d': 7, '30d': 30, '90d': 90, '180d': 180}.get(range_str, 30)


def _trend_buckets(days):
    """根据天数决定趋势图的分桶粒度。
    返回 [(label, start, end), ...] 列表"""
    now = datetime.utcnow()
    buckets = []
    
    if days <= 7:
        # 按天分,7 个桶
        for i in range(days - 1, -1, -1):
            d = (now - timedelta(days=i)).date()
            label = d.strftime('%m/%d')
            start = datetime.combine(d, datetime.min.time())
            end = start + timedelta(days=1)
            buckets.append((label, start, end))
    elif days <= 30:
        # 按周分(每 7 天一桶,共 4-5 个桶)
        weeks = (days + 6) // 7
        for i in range(weeks - 1, -1, -1):
            end = now - timedelta(days=i * 7)
            start = end - timedelta(days=7)
            label = f'{start.strftime("%m/%d")}~{end.strftime("%m/%d")}'
            buckets.append((label, start, end))
    else:
        # 按月分
        months = max(1, days // 30)
        for i in range(months - 1, -1, -1):
            end = now - timedelta(days=i * 30)
            start = end - timedelta(days=30)
            label = start.strftime('%Y-%m')
            buckets.append((label, start, end))
    
    return buckets


@statistics_bp.route('/api/statistics', methods=['GET'])
def get_statistics():
    try:
        range_str = request.args.get('range', '30d')
        days = _range_to_days(range_str)
        now = datetime.utcnow()
        period_start = now - timedelta(days=days)
        prev_period_start = period_start - timedelta(days=days)
        
        # ============ 顶部 4 个统计卡 ============
        total_customers = db.session.query(func.count(Contact.id)).scalar() or 0
        total_prev = db.session.query(func.count(Contact.id))\
            .filter(Contact.created_at < period_start).scalar() or 0
        total_change_pct = ((total_customers - total_prev) / total_prev * 100) if total_prev > 0 else 0
        
        closed_count = db.session.query(func.count(Contact.id))\
            .filter(Contact.status == '已成交').scalar() or 0
        closed_prev = db.session.query(func.count(Contact.id))\
            .filter(Contact.status == '已成交', Contact.updated_at < period_start).scalar() or 0
        closed_change = closed_count - closed_prev
        
        conversion_rate = (closed_count / total_customers * 100) if total_customers > 0 else 0
        prev_conv = (closed_prev / total_prev * 100) if total_prev > 0 else 0
        conversion_change_pct = round(conversion_rate - prev_conv, 1)
        
        # 本月新增
        month_start = datetime(now.year, now.month, 1)
        if now.month == 1:
            prev_month_start = datetime(now.year - 1, 12, 1)
        else:
            prev_month_start = datetime(now.year, now.month - 1, 1)
        new_this_month = db.session.query(func.count(Contact.id))\
            .filter(Contact.created_at >= month_start).scalar() or 0
        new_prev_month = db.session.query(func.count(Contact.id))\
            .filter(Contact.created_at >= prev_month_start, Contact.created_at < month_start).scalar() or 0
        new_this_month_change = new_this_month - new_prev_month
        
        # ============ 状态分布(饼图) ============
        status_rows = db.session.query(
            Contact.status, func.count(Contact.id)
        ).group_by(Contact.status).all()
        status_dict = {r[0] or '新线索': r[1] for r in status_rows}
        status_distribution = []
        for s in STATUS_ORDER:
            count = status_dict.get(s, 0)
            pct = (count / total_customers * 100) if total_customers > 0 else 0
            status_distribution.append({
                'label': s, 'value': count, 'pct': round(pct, 1)
            })
        
        # ============ 来源分布(柱状图,带时间筛选) ============
        # ============ 来源分布(柱状图,改用 leads.source_type) ============
        from models import Lead
        source_rows = db.session.query(
            Lead.source_type, func.count(Lead.id)
        ).filter(Lead.source_type != None, Lead.source_type != '')\
        .group_by(Lead.source_type).all()
        source_distribution = [
            {'label': r[0], 'value': r[1]}
            for r in source_rows
        ]
        # 按数量降序
        source_distribution.sort(key=lambda x: -x['value'])
        
        # ============ 来源分析:每个 source_type 的转化率 ============
        # 用裸 SQL,join leads 和 contacts 算严格转化率
        sql = text("""
            SELECT 
                l.source_type AS src,
                COUNT(*) AS total,
                SUM(CASE 
                    WHEN l.status='converted' AND c.id IS NOT NULL AND c.status='已成交' 
                    THEN 1 ELSE 0 
                END) AS closed
            FROM leads l
            LEFT JOIN contacts c ON c.email = l.email
            WHERE l.source_type IS NOT NULL AND l.source_type != ''
            GROUP BY l.source_type
            ORDER BY total DESC
        """)
        rows = db.session.execute(sql).fetchall()

        source_conversion = []
        source_cards = []
        for r in rows:
            src = r[0]
            total = r[1] or 0
            closed = int(r[2] or 0)
            rate = (closed / total * 100) if total > 0 else 0
            source_conversion.append({
                'label': src, 'rate': round(rate, 1)
            })
            source_cards.append({
                'channel': src,
                'total': total,
                'closed': closed,
                'rate': round(rate, 1)
            })
        # 转化率降序
        source_conversion.sort(key=lambda x: -x['rate'])
        source_cards.sort(key=lambda x: -x['rate'])
        
        # ============ 趋势分析(双折线) ============
        buckets = _trend_buckets(days)
        trend_new = []
        trend_closed = []
        for label, b_start, b_end in buckets:
            n_new = db.session.query(func.count(Contact.id))\
                .filter(Contact.created_at >= b_start, Contact.created_at < b_end).scalar() or 0
            n_closed = db.session.query(func.count(Contact.id))\
                .filter(Contact.status == '已成交',
                        Contact.updated_at >= b_start, Contact.updated_at < b_end).scalar() or 0
            trend_new.append({'date': label, 'value': n_new})
            trend_closed.append({'date': label, 'value': n_closed})
        
        # ============ 转化漏斗(总计,不带时间筛选) ============
        funnel_stages = ['新线索', '已联系', '感兴趣', '已成交']
        funnel = []
        for s in funnel_stages:
            count = status_dict.get(s, 0)
            funnel.append({
                'stage': FUNNEL_LABEL_MAP.get(s, s),
                'count': count,
                'pct': round((count / total_customers * 100), 1) if total_customers > 0 else 0
            })
        
        # 漏斗底部 3 个指标
        lost_count = status_dict.get('已流失', 0)
        lost_rate = (lost_count / total_customers * 100) if total_customers > 0 else 0
        final_conv_rate = round(conversion_rate, 1)
        
        # 平均跟进周期(天):用 已成交客户的 updated_at - created_at
        avg_days_row = db.session.execute(
            text("SELECT AVG(TIMESTAMPDIFF(DAY, created_at, updated_at)) FROM contacts WHERE status='已成交'")
        ).scalar()
        # 兼容性写法(避免某些 DB 不支持 timestampdiff)
      
        avg_follow_days = int(avg_days_row) if avg_days_row else 0
        
        # ============ 邮件统计(给工作台用) ============
        # 邮件成功率
        total_emails = db.session.execute(
            text("SELECT COUNT(*) FROM email_queue")
        ).scalar() or 0
        sent_emails = db.session.execute(
            text("SELECT COUNT(*) FROM email_queue WHERE status='sent'")
        ).scalar() or 0
        email_success_rate = (sent_emails / total_emails * 100) if total_emails > 0 else 0
        
        # 近 7 天每天发邮件数(折线图)
        email_trend = []
        for i in range(6, -1, -1):
            day = (now - timedelta(days=i)).date()
            day_start = datetime.combine(day, datetime.min.time())
            day_end = day_start + timedelta(days=1)
            count = db.session.execute(
                text("SELECT COUNT(*) FROM email_queue WHERE status='sent' AND sent_at >= :s AND sent_at < :e"),
                {'s': day_start, 'e': day_end}
            ).scalar() or 0
            email_trend.append({
                'date': day.strftime('%m/%d'),
                'value': count
            })
        
        return jsonify({
            'success': True,
            'stats': {
                'total_customers': total_customers,
                'total_change_pct': round(total_change_pct, 1),
                'conversion_rate': round(conversion_rate, 1),
                'conversion_change_pct': conversion_change_pct,
                'closed_count': closed_count,
                'closed_change': closed_change,
                'new_this_month': new_this_month,
                'new_this_month_change': new_this_month_change,
            },
            'status_distribution': status_distribution,
            'source_distribution': source_distribution,
            'source_conversion': source_conversion,
            'source_cards': source_cards,
            'trend_new': trend_new,
            'trend_closed': trend_closed,
            'funnel': funnel,
            'funnel_summary': {
                'lost_rate': round(lost_rate, 1),
                'final_conv_rate': final_conv_rate,
                'avg_follow_days': avg_follow_days,
            },
            'email_stats': {
                'success_rate': round(email_success_rate, 1),
                'sent_count': sent_emails,
                'total_count': total_emails,
                'trend_7d': email_trend,
            }
        })
    except Exception as e:
        import traceback
        traceback.print_exc()
        return jsonify({'success': False, 'error': str(e)}), 500
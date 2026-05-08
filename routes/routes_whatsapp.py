# routes/routes_whatsapp.py
import json
import threading
import random
import time
import re
from datetime import datetime, timedelta
from flask import Blueprint, request, jsonify, render_template, current_app
from sqlalchemy import or_, and_, text, func

from models import (
    db,
    WhatsAppAccount, WhatsAppTemplate, WhatsAppCampaign,
    WhatsAppCampaignContact, WhatsAppLog,
    Contact,
)

whatsapp_bp = Blueprint('whatsapp', __name__)

# ════════════════════════════════════════════════════════════
# 页面路由
# ════════════════════════════════════════════════════════════

@whatsapp_bp.route('/whatsapp-templates.html')
def page_wa_templates():
    return render_template('whatsapp-templates.html')


@whatsapp_bp.route('/whatsapp-campaigns.html')
def page_wa_campaigns():
    return render_template('whatsapp-campaigns.html')


@whatsapp_bp.route('/whatsapp-logs.html')
def page_wa_logs():
    return render_template('whatsapp-logs.html')


# ════════════════════════════════════════════════════════════
# 账号 API(只查询,不增删改)
# ════════════════════════════════════════════════════════════

@whatsapp_bp.route('/api/whatsapp/accounts', methods=['GET'])
def list_accounts():
    """获取所有 WhatsApp 账号"""
    accounts = WhatsAppAccount.query.order_by(
        WhatsAppAccount.is_default.desc(), WhatsAppAccount.id
    ).all()
    return jsonify({
        'success': True,
        'items': [a.to_dict() for a in accounts]
    })


# ════════════════════════════════════════════════════════════
# 模板 API
# ════════════════════════════════════════════════════════════

VARIABLE_PATTERN = re.compile(r'\{\{(\w+)\}\}')


def _extract_variables(content):
    """从模板内容里提取 {{xxx}} 变量名(去重保序)"""
    if not content:
        return []
    seen = []
    for m in VARIABLE_PATTERN.finditer(content):
        v = m.group(1)
        if v not in seen:
            seen.append(v)
    return seen


@whatsapp_bp.route('/api/whatsapp/templates', methods=['GET'])
def list_templates():
    """获取模板列表,支持按 status 筛选 + 关键词搜索"""
    status = request.args.get('status', '').strip()
    keyword = request.args.get('keyword', '').strip()

    q = WhatsAppTemplate.query
    if status and status != 'all':
        q = q.filter(WhatsAppTemplate.status == status)
    if keyword:
        like = f'%{keyword}%'
        q = q.filter(or_(
            WhatsAppTemplate.name.like(like),
            WhatsAppTemplate.content.like(like),
        ))

    items = q.order_by(WhatsAppTemplate.id.desc()).all()
    items_dict = [t.to_dict() for t in items]

    # 统计各状态数量
    counts = {
        'all': WhatsAppTemplate.query.count(),
        'pending': WhatsAppTemplate.query.filter_by(status='pending').count(),
        'approved': WhatsAppTemplate.query.filter_by(status='approved').count(),
        'rejected': WhatsAppTemplate.query.filter_by(status='rejected').count(),
    }

    return jsonify({
        'success': True,
        'items': items_dict,
        'counts': counts,
    })


@whatsapp_bp.route('/api/whatsapp/templates', methods=['POST'])
def create_template():
    """新建模板,默认 pending 状态"""
    data = request.get_json(silent=True) or {}
    name = (data.get('name') or '').strip()
    content = (data.get('content') or '').strip()
    template_type = data.get('template_type', 'marketing')
    media_type = data.get('media_type', 'none')

    if not name:
        return jsonify({'success': False, 'message': '模板名称不能为空'}), 400
    if not content:
        return jsonify({'success': False, 'message': '模板内容不能为空'}), 400

    variables = _extract_variables(content)
    t = WhatsAppTemplate(
        name=name,
        content=content,
        template_type=template_type,
        media_type=media_type,
        variables=json.dumps(variables, ensure_ascii=False),
        status='pending',
    )
    db.session.add(t)
    db.session.commit()
    return jsonify({'success': True, 'item': t.to_dict()})


@whatsapp_bp.route('/api/whatsapp/templates/<int:tid>', methods=['PUT'])
def update_template(tid):
    """编辑模板(只允许 pending/rejected 状态编辑)"""
    t = WhatsAppTemplate.query.get(tid)
    if not t:
        return jsonify({'success': False, 'message': '模板不存在'}), 404
    if t.status == 'approved':
        return jsonify({'success': False, 'message': '已通过审核的模板不能编辑'}), 400

    data = request.get_json(silent=True) or {}
    name = (data.get('name') or '').strip()
    content = (data.get('content') or '').strip()

    if not name:
        return jsonify({'success': False, 'message': '模板名称不能为空'}), 400
    if not content:
        return jsonify({'success': False, 'message': '模板内容不能为空'}), 400

    t.name = name
    t.content = content
    t.template_type = data.get('template_type', t.template_type)
    t.media_type = data.get('media_type', t.media_type)
    t.variables = json.dumps(_extract_variables(content), ensure_ascii=False)
    # 编辑后重新进入审核流程
    t.status = 'pending'
    t.reject_reason = None
    db.session.commit()
    return jsonify({'success': True, 'item': t.to_dict()})


@whatsapp_bp.route('/api/whatsapp/templates/<int:tid>', methods=['DELETE'])
def delete_template(tid):
    """删除模板(若已被任务使用则拒绝)"""
    t = WhatsAppTemplate.query.get(tid)
    if not t:
        return jsonify({'success': False, 'message': '模板不存在'}), 404
    used = WhatsAppCampaign.query.filter_by(template_id=tid).first()
    if used:
        return jsonify({'success': False, 'message': '该模板已被群发任务使用,无法删除'}), 400
    db.session.delete(t)
    db.session.commit()
    return jsonify({'success': True})


@whatsapp_bp.route('/api/whatsapp/templates/<int:tid>/approve', methods=['POST'])
def approve_template(tid):
    """管理员模拟审核通过"""
    t = WhatsAppTemplate.query.get(tid)
    if not t:
        return jsonify({'success': False, 'message': '模板不存在'}), 404
    if t.status == 'approved':
        return jsonify({'success': False, 'message': '该模板已是通过状态'}), 400
    t.status = 'approved'
    t.reject_reason = None
    t.meta_template_id = f'mock_meta_tpl_{tid}'
    db.session.commit()
    return jsonify({'success': True, 'item': t.to_dict()})


@whatsapp_bp.route('/api/whatsapp/templates/<int:tid>/reject', methods=['POST'])
def reject_template(tid):
    """管理员模拟拒绝(可选)"""
    t = WhatsAppTemplate.query.get(tid)
    if not t:
        return jsonify({'success': False, 'message': '模板不存在'}), 404
    data = request.get_json(silent=True) or {}
    reason = (data.get('reason') or '内容不符合 WhatsApp Business 政策').strip()
    t.status = 'rejected'
    t.reject_reason = reason
    db.session.commit()
    return jsonify({'success': True, 'item': t.to_dict()})


# ════════════════════════════════════════════════════════════
# 联系人(从 contacts 表筛选有 whatsapp 字段的)
# ════════════════════════════════════════════════════════════

@whatsapp_bp.route('/api/whatsapp/contacts', methods=['GET'])
def list_contacts_with_whatsapp():
    """列出有 whatsapp 号码的客户(用于群发任务选联系人)"""
    keyword = request.args.get('keyword', '').strip()
    country = request.args.get('country', '').strip()
    industry = request.args.get('industry', '').strip()

    base_q = Contact.query.filter(
        Contact.whatsapp.isnot(None),
        Contact.whatsapp != '',
    )

    # 当前过滤
    q = base_q
    if keyword:
        like = f'%{keyword}%'
        q = q.filter(or_(
            Contact.name.like(like),
            Contact.company.like(like),
            Contact.whatsapp.like(like),
        ))
    if country:
        q = q.filter(Contact.country == country)
    if industry:
        q = q.filter(Contact.industry == industry)

    items = q.order_by(Contact.id.desc()).limit(500).all()

    # 所有可选国家/行业(基于有 whatsapp 的客户)
    all_countries_rows = db.session.query(Contact.country).filter(
        Contact.whatsapp.isnot(None), Contact.whatsapp != '',
        Contact.country.isnot(None), Contact.country != ''
    ).distinct().order_by(Contact.country).all()
    all_industries_rows = db.session.query(Contact.industry).filter(
        Contact.whatsapp.isnot(None), Contact.whatsapp != '',
        Contact.industry.isnot(None), Contact.industry != ''
    ).distinct().order_by(Contact.industry).all()

    return jsonify({
        'success': True,
        'items': [{
            'id': c.id,
            'name': c.name or '',
            'company': c.company or '',
            'whatsapp': c.whatsapp or '',
            'country': c.country or '',
            'industry': c.industry or '',
        } for c in items],
        'total': base_q.count(),
        'all_countries': [r[0] for r in all_countries_rows],
        'all_industries': [r[0] for r in all_industries_rows],
    })

# ════════════════════════════════════════════════════════════
# 群发任务 API
# ════════════════════════════════════════════════════════════

@whatsapp_bp.route('/api/whatsapp/campaigns', methods=['GET'])
def list_campaigns():
    """群发任务列表"""
    page = max(1, int(request.args.get('page', 1)))
    size = min(100, max(1, int(request.args.get('size', 20))))
    keyword = request.args.get('keyword', '').strip()
    status = request.args.get('status', '').strip()

    q = WhatsAppCampaign.query
    if keyword:
        q = q.filter(WhatsAppCampaign.name.like(f'%{keyword}%'))
    if status and status != 'all':
        q = q.filter(WhatsAppCampaign.status == status)

    total = q.count()
    items = q.order_by(WhatsAppCampaign.id.desc()).offset((page - 1) * size).limit(size).all()

    # 拼上 account_name 和 template_name
    account_map = {a.id: a for a in WhatsAppAccount.query.all()}
    template_map = {t.id: t for t in WhatsAppTemplate.query.all()}

    items_dict = []
    for c in items:
        d = c.to_dict()
        a = account_map.get(c.account_id)
        t = template_map.get(c.template_id)
        d['account_name'] = a.name if a else '(已删除)'
        d['account_display_name'] = a.display_name if a else ''
        d['template_name'] = t.name if t else '(已删除)'
        items_dict.append(d)

    # 顶部统计
    stats = {
        'total': WhatsAppCampaign.query.count(),
        'sending': WhatsAppCampaign.query.filter_by(status='sending').count(),
        'completed': WhatsAppCampaign.query.filter_by(status='completed').count(),
    }
    # 平均送达率(只统计 completed)
    completed_q = WhatsAppCampaign.query.filter_by(status='completed').all()
    if completed_q:
        total_sent = sum(c.sent_count or 0 for c in completed_q)
        total_success = sum(c.success_count or 0 for c in completed_q)
        stats['delivery_rate'] = round(total_success * 100 / total_sent, 1) if total_sent else 0
    else:
        stats['delivery_rate'] = 0

    return jsonify({
        'success': True,
        'items': items_dict,
        'total': total,
        'stats': stats,
    })


@whatsapp_bp.route('/api/whatsapp/campaigns/<int:cid>', methods=['GET'])
def get_campaign(cid):
    """获取单个任务详情"""
    c = WhatsAppCampaign.query.get(cid)
    if not c:
        return jsonify({'success': False, 'message': '任务不存在'}), 404

    a = WhatsAppAccount.query.get(c.account_id)
    t = WhatsAppTemplate.query.get(c.template_id)

    d = c.to_dict()
    d['account_name'] = a.name if a else '(已删除)'
    d['account_display_name'] = a.display_name if a else ''
    d['account_phone'] = a.phone if a else ''
    d['template_name'] = t.name if t else '(已删除)'
    d['template_content'] = t.content if t else ''

    return jsonify({'success': True, 'task': d})


@whatsapp_bp.route('/api/whatsapp/campaigns', methods=['POST'])
def create_campaign():
    """创建群发任务"""
    data = request.get_json(silent=True) or {}
    name = (data.get('name') or '').strip()
    account_id = data.get('account_id')
    template_id = data.get('template_id')
    contact_ids = data.get('contact_ids') or []
    send_mode = data.get('send_mode', 'now')  # now / scheduled
    send_time_str = data.get('send_time')
    send_interval = int(data.get('send_interval', 5))

    # 校验
    if not name:
        return jsonify({'success': False, 'message': '任务名称不能为空'}), 400
    if not account_id:
        return jsonify({'success': False, 'message': '请选择 WhatsApp 账号'}), 400
    if not template_id:
        return jsonify({'success': False, 'message': '请选择模板'}), 400
    if not contact_ids:
        return jsonify({'success': False, 'message': '请选择至少一个联系人'}), 400

    account = WhatsAppAccount.query.get(account_id)
    if not account:
        return jsonify({'success': False, 'message': '账号不存在'}), 400
    template = WhatsAppTemplate.query.get(template_id)
    if not template:
        return jsonify({'success': False, 'message': '模板不存在'}), 400
    if template.status != 'approved':
        return jsonify({'success': False, 'message': '只能使用已通过审核的模板'}), 400

    # 解析发送时间
    send_time = None
    if send_mode == 'scheduled':
        if not send_time_str:
            return jsonify({'success': False, 'message': '定时发送必须指定时间'}), 400
        try:
            send_time = datetime.strptime(send_time_str, '%Y-%m-%dT%H:%M')
        except Exception:
            try:
                send_time = datetime.strptime(send_time_str, '%Y-%m-%d %H:%M')
            except Exception:
                return jsonify({'success': False, 'message': '时间格式错误'}), 400

    # 创建任务
    campaign = WhatsAppCampaign(
        name=name,
        account_id=account_id,
        template_id=template_id,
        contact_count=len(contact_ids),
        status='pending' if send_mode == 'now' else 'draft',
        send_time=send_time,
        send_interval=send_interval,
        sent_count=0,
        success_count=0,
        fail_count=0,
    )
    db.session.add(campaign)
    db.session.flush()

    # 创建联系人明细
    contacts = Contact.query.filter(Contact.id.in_(contact_ids)).all()
    for c in contacts:
        cc = WhatsAppCampaignContact(
            campaign_id=campaign.id,
            contact_id=c.id,
            phone=c.whatsapp or '',
            status='pending',
        )
        db.session.add(cc)

    # 模板使用次数 +1
    template.use_count = (template.use_count or 0) + 1

    db.session.commit()

    # 立即发送 → 启动后台线程
    if send_mode == 'now':
        app = current_app._get_current_object()
        threading.Thread(
            target=_run_campaign_send,
            args=(app, campaign.id),
            daemon=True
        ).start()

    return jsonify({
        'success': True,
        'task_id': campaign.id,
        'message': f'任务已创建,共 {len(contact_ids)} 个联系人' + ('(立即发送)' if send_mode == 'now' else '(已设置定时发送)'),
    })


@whatsapp_bp.route('/api/whatsapp/campaigns/<int:cid>', methods=['DELETE'])
def delete_campaign(cid):
    """删除任务(只允许 draft/cancelled/completed 状态删除)"""
    c = WhatsAppCampaign.query.get(cid)
    if not c:
        return jsonify({'success': False, 'message': '任务不存在'}), 404
    if c.status in ('sending', 'pending'):
        return jsonify({'success': False, 'message': '任务正在发送中,不能删除'}), 400

    # 删关联数据
    WhatsAppCampaignContact.query.filter_by(campaign_id=cid).delete()
    db.session.delete(c)
    db.session.commit()
    return jsonify({'success': True})


@whatsapp_bp.route('/api/whatsapp/campaigns/<int:cid>/cancel', methods=['POST'])
def cancel_campaign(cid):
    """取消草稿/定时任务"""
    c = WhatsAppCampaign.query.get(cid)
    if not c:
        return jsonify({'success': False, 'message': '任务不存在'}), 404
    if c.status not in ('draft', 'pending'):
        return jsonify({'success': False, 'message': '该状态下不能取消'}), 400
    c.status = 'cancelled'
    db.session.commit()
    return jsonify({'success': True})


# ════════════════════════════════════════════════════════════
# Mock Sender — 用法跟将来真 API 一样,实现替换即可
# ════════════════════════════════════════════════════════════

class MockSender:
    """模拟发送器。将来对接 Meta API 时,新建 MetaSender 类同接口替换即可。"""

    @staticmethod
    def render(template_content, contact):
        """变量自动映射:{{name}} {{company}} {{phone}} {{country}}"""
        if not template_content:
            return ''
        s = template_content
        replacements = {
            'name': contact.name or '',
            'company': contact.company or '',
            'phone': contact.phone or contact.whatsapp or '',
            'country': contact.country or '',
        }
        for var, val in replacements.items():
            s = s.replace('{{' + var + '}}', val)
        return s

    @staticmethod
    def send(account, contact, message):
        """模拟发送一条消息。返回 (success, fail_reason, mock_msg_id)"""
        # 90% 成功率
        if random.random() < 0.9:
            return True, None, f'mock_msg_{int(time.time() * 1000)}_{random.randint(1000, 9999)}'
        else:
            reasons = [
                '收件人未注册 WhatsApp',
                '号码格式错误',
                '账号被限流,请稍后重试',
                '模板内容被拦截',
            ]
            return False, random.choice(reasons), None


def _run_campaign_send(app, campaign_id):
    """后台线程:模拟群发执行"""
    with app.app_context():
        try:
            campaign = WhatsAppCampaign.query.get(campaign_id)
            if not campaign:
                return
            campaign.status = 'sending'
            db.session.commit()

            account = WhatsAppAccount.query.get(campaign.account_id)
            template = WhatsAppTemplate.query.get(campaign.template_id)
            interval = max(1, campaign.send_interval or 5)

            if not account or not template:
                campaign.status = 'cancelled'
                db.session.commit()
                return

            # 取所有 pending 的联系人明细
            cc_list = WhatsAppCampaignContact.query.filter_by(
                campaign_id=campaign_id, status='pending'
            ).all()

            for cc in cc_list:
                # 检查任务是否被取消
                fresh = WhatsAppCampaign.query.get(campaign_id)
                if fresh and fresh.status == 'cancelled':
                    return

                contact = Contact.query.get(cc.contact_id)
                if not contact:
                    cc.status = 'failed'
                    cc.fail_reason = '联系人不存在'
                    db.session.commit()
                    continue

                message = MockSender.render(template.content, contact)
                success, fail_reason, msg_id = MockSender.send(account, contact, message)

                now = datetime.utcnow()
                cc.sent_at = now
                if success:
                    cc.status = 'sent'
                    # 模拟稍后 delivered
                    cc.delivered_at = now + timedelta(seconds=random.randint(1, 5))
                    if random.random() < 0.6:  # 60% 已读率
                        cc.read_at = now + timedelta(seconds=random.randint(10, 60))
                        cc.status = 'read'
                    else:
                        cc.status = 'delivered'
                    campaign.success_count = (campaign.success_count or 0) + 1
                else:
                    cc.status = 'failed'
                    cc.fail_reason = fail_reason
                    campaign.fail_count = (campaign.fail_count or 0) + 1

                campaign.sent_count = (campaign.sent_count or 0) + 1

                # 写入 logs 表
                log = WhatsAppLog(
                    campaign_id=campaign_id,
                    contact_id=contact.id,
                    account_id=account.id,
                    template_id=template.id,
                    phone=contact.whatsapp or '',
                    message=message,
                    status=cc.status,
                    fail_reason=fail_reason,
                    meta_msg_id=msg_id,
                    sent_at=now,
                    delivered_at=cc.delivered_at,
                    read_at=cc.read_at,
                )
                db.session.add(log)
                db.session.commit()

                time.sleep(interval)

            # 标记完成
            campaign = WhatsAppCampaign.query.get(campaign_id)
            if campaign and campaign.status == 'sending':
                campaign.status = 'completed'
                db.session.commit()
        except Exception as e:
            import traceback
            traceback.print_exc()
            try:
                campaign = WhatsAppCampaign.query.get(campaign_id)
                if campaign:
                    campaign.status = 'cancelled'
                    db.session.commit()
            except Exception:
                pass


# ════════════════════════════════════════════════════════════
# 发送日志 API
# ════════════════════════════════════════════════════════════

@whatsapp_bp.route('/api/whatsapp/logs/by-campaign', methods=['GET'])
def logs_by_campaign():
    """任务视图:按 campaign 聚合"""
    days = int(request.args.get('days', 30))
    cutoff = datetime.utcnow() - timedelta(days=days)

    # 找 cutoff 之后有 logs 的所有 campaign
    campaign_ids = [r[0] for r in db.session.query(WhatsAppLog.campaign_id).filter(
        WhatsAppLog.sent_at >= cutoff,
        WhatsAppLog.campaign_id.isnot(None),
    ).distinct().all()]

    items = []
    for cid in campaign_ids:
        c = WhatsAppCampaign.query.get(cid)
        if not c:
            continue
        # 按状态统计
        sent_cnt = WhatsAppLog.query.filter_by(campaign_id=cid).filter(
            WhatsAppLog.status.in_(['sent', 'delivered', 'read'])
        ).count()
        delivered_cnt = WhatsAppLog.query.filter_by(campaign_id=cid).filter(
            WhatsAppLog.status.in_(['delivered', 'read'])
        ).count()
        read_cnt = WhatsAppLog.query.filter_by(campaign_id=cid, status='read').count()
        failed_cnt = WhatsAppLog.query.filter_by(campaign_id=cid, status='failed').count()
        total = WhatsAppLog.query.filter_by(campaign_id=cid).count()

        a = WhatsAppAccount.query.get(c.account_id)
        items.append({
            'campaign_id': cid,
            'campaign_name': c.name,
            'account_name': a.name if a else '(已删除)',
            'account_display_name': a.display_name if a else '',
            'created_at': c.created_at.strftime('%Y-%m-%d') if c.created_at else '',
            'total': total,
            'sent_count': sent_cnt,
            'delivered_count': delivered_cnt,
            'read_count': read_cnt,
            'failed_count': failed_cnt,
            'delivery_rate': round(delivered_cnt * 100 / total, 1) if total else 0,
        })

    items.sort(key=lambda x: x['campaign_id'], reverse=True)

    # 顶部统计(全局,按时间过滤)
    stats = {
        'total': WhatsAppLog.query.filter(WhatsAppLog.sent_at >= cutoff).count(),
        'sent': WhatsAppLog.query.filter(WhatsAppLog.sent_at >= cutoff, WhatsAppLog.status.in_(['sent', 'delivered', 'read'])).count(),
        'delivered': WhatsAppLog.query.filter(WhatsAppLog.sent_at >= cutoff, WhatsAppLog.status.in_(['delivered', 'read'])).count(),
        'read': WhatsAppLog.query.filter(WhatsAppLog.sent_at >= cutoff, WhatsAppLog.status == 'read').count(),
        'failed': WhatsAppLog.query.filter(WhatsAppLog.sent_at >= cutoff, WhatsAppLog.status == 'failed').count(),
    }

    return jsonify({
        'success': True,
        'items': items,
        'stats': stats,
    })


@whatsapp_bp.route('/api/whatsapp/logs/by-campaign/<int:cid>', methods=['GET'])
def logs_for_campaign(cid):
    """单 campaign 下的明细日志"""
    page = max(1, int(request.args.get('page', 1)))
    size = min(200, max(1, int(request.args.get('size', 50))))

    q = WhatsAppLog.query.filter_by(campaign_id=cid)
    total = q.count()
    logs = q.order_by(WhatsAppLog.id.desc()).offset((page - 1) * size).limit(size).all()

    contact_map = {c.id: c for c in Contact.query.filter(
        Contact.id.in_([l.contact_id for l in logs if l.contact_id])
    ).all()}

    items = []
    for l in logs:
        contact = contact_map.get(l.contact_id)
        items.append({
            'id': l.id,
            'contact_name': contact.name if contact else '(已删除)',
            'contact_company': contact.company if contact else '',
            'phone': l.phone or '',
            'message': (l.message or '')[:200],
            'status': l.status or 'pending',
            'fail_reason': l.fail_reason or '',
            'sent_at': l.sent_at.strftime('%Y-%m-%d %H:%M') if l.sent_at else '',
        })

    return jsonify({'success': True, 'items': items, 'total': total})


@whatsapp_bp.route('/api/whatsapp/logs/details', methods=['GET'])
def logs_detail_view():
    """明细视图:全部日志带筛选"""
    page = max(1, int(request.args.get('page', 1)))
    size = min(200, max(1, int(request.args.get('size', 50))))
    keyword = request.args.get('keyword', '').strip()
    campaign_id = request.args.get('campaign_id', '').strip()
    status = request.args.get('status', '').strip()
    days = int(request.args.get('days', 30))

    cutoff = datetime.utcnow() - timedelta(days=days)
    q = WhatsAppLog.query.filter(WhatsAppLog.sent_at >= cutoff)

    if campaign_id and campaign_id != 'all':
        q = q.filter(WhatsAppLog.campaign_id == int(campaign_id))
    if status and status != 'all':
        q = q.filter(WhatsAppLog.status == status)
    if keyword:
        like = f'%{keyword}%'
        q = q.filter(or_(
            WhatsAppLog.phone.like(like),
            WhatsAppLog.message.like(like),
        ))

    total = q.count()
    logs = q.order_by(WhatsAppLog.id.desc()).offset((page - 1) * size).limit(size).all()

    contact_map = {c.id: c for c in Contact.query.filter(
        Contact.id.in_([l.contact_id for l in logs if l.contact_id])
    ).all()}
    campaign_map = {c.id: c for c in WhatsAppCampaign.query.all()}

    items = []
    for l in logs:
        contact = contact_map.get(l.contact_id)
        campaign = campaign_map.get(l.campaign_id)
        items.append({
            'id': l.id,
            'campaign_id': l.campaign_id,
            'campaign_name': campaign.name if campaign else '(已删除)',
            'contact_name': contact.name if contact else '(已删除)',
            'contact_company': contact.company if contact else '',
            'phone': l.phone or '',
            'message': (l.message or '')[:150],
            'status': l.status or 'pending',
            'fail_reason': l.fail_reason or '',
            'sent_at': l.sent_at.strftime('%Y-%m-%d %H:%M') if l.sent_at else '',
        })

    # 任务列表(供筛选下拉用)
    campaigns_for_filter = [{
        'id': c.id, 'name': c.name
    } for c in WhatsAppCampaign.query.order_by(WhatsAppCampaign.id.desc()).limit(50).all()]

    return jsonify({
        'success': True,
        'items': items,
        'total': total,
        'campaigns': campaigns_for_filter,
    })

# ════════════════════════════════════════════════════════════
# 定时任务调度器 - 每 60 秒扫描一次到期任务
# ════════════════════════════════════════════════════════════

_scheduler_started = False
_scheduler_lock = threading.Lock()


def _scheduler_loop(app):
    """后台线程:每 60 秒扫一遍 draft 状态且 send_time 已到的任务,触发发送"""
    while True:
        try:
            time.sleep(60)
            with app.app_context():
                now = datetime.utcnow()
                # 找到点的草稿任务
                due = WhatsAppCampaign.query.filter(
                    WhatsAppCampaign.status == 'draft',
                    WhatsAppCampaign.send_time.isnot(None),
                    WhatsAppCampaign.send_time <= now,
                ).all()
                for c in due:
                    # 标记为 pending 防止重复触发
                    c.status = 'pending'
                    db.session.commit()
                    print(f'[scheduler] 触发定时任务 #{c.id} {c.name} (计划: {c.send_time})')
                    # 起一个新线程去执行(因为 _run_campaign_send 是阻塞的,会 sleep)
                    threading.Thread(
                        target=_run_campaign_send,
                        args=(app, c.id),
                        daemon=True
                    ).start()
        except Exception as e:
            import traceback
            traceback.print_exc()


def start_scheduler(app):
    """注册时调用一次,Flask 启动时起后台线程"""
    global _scheduler_started
    with _scheduler_lock:
        if _scheduler_started:
            return
        _scheduler_started = True
    threading.Thread(
        target=_scheduler_loop,
        args=(app,),
        daemon=True
    ).start()
    print('[scheduler] WhatsApp 定时任务调度器已启动')

# routes/routes_hunter.py
import os
import re
import requests
from urllib.parse import urlparse
from flask import Blueprint, request, jsonify
from models import db, Lead
from dotenv import find_dotenv,load_dotenv
from sqlalchemy import func
import urllib3
urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)



load_dotenv(find_dotenv())

hunter_bp = Blueprint('hunter', __name__)

HUNTER_KEY = os.getenv('HUNTER_API_KEY', '')
HUNTER_BASE = 'https://api.hunter.io/v2'



def extract_domain(website):
    """从URL提取域名"""
    if not website:
        return ''
    if not website.startswith('http'):
        website = 'http://' + website
    try:
        host = urlparse(website).hostname or ''
        host = host.replace('www.', '')
        return host
    except:
        return ''

@hunter_bp.route('/api/hunter/search', methods=['POST'])
def search_contacts():
    try:
        data = request.json or {}
        lead_id = data.get('lead_id')
        manual_domain = (data.get('domain') or '').strip()
        
        print(f'DEBUG === hunter search start ===')
        print(f'DEBUG lead_id: {lead_id}, manual_domain: {manual_domain}')
        
        lead = Lead.query.get(lead_id)
        if not lead:
            return jsonify({'success': False, 'error': '线索不存在'}), 404
        
        print(f'DEBUG lead.company: {lead.company}, lead.website: {lead.website}')
        
        params = {'api_key': HUNTER_KEY, 'limit': 10}
        
        if manual_domain:
            params['domain'] = manual_domain
        else:
            domain = extract_domain(lead.website)
            if domain:
                params['domain'] = domain
                print(f'DEBUG using domain: {domain}')
            elif lead.company:
                params['company'] = lead.company
                print(f'DEBUG using company name: {lead.company}')
            else:
                return jsonify({'success': False, 'error': '没有可用的公司信息'}), 400
        
        print(f'DEBUG hunter params: {params}')
        
        r = requests.get(f'{HUNTER_BASE}/domain-search', params=params, 
                 timeout=30, verify=False,
                 proxies={'http': None, 'https': None})
        
        print(f'DEBUG hunter status: {r.status_code}')
        result = r.json()
        print(f'DEBUG hunter response keys: {list(result.keys())}')
        print(f'DEBUG emails count: {len(result.get("data", {}).get("emails", []))}')
        
        if r.status_code != 200:
            return jsonify({'success': False, 'error': result.get('errors', [{}])[0].get('details', '查询失败')}), 400
        
        emails = result.get('data', {}).get('emails', [])
        found_domain = result.get('data', {}).get('domain', '')
        
        print(f'DEBUG found_domain: {found_domain}')
        
        contacts = [{
            'name': f"{e.get('first_name', '')} {e.get('last_name', '')}".strip() or '(未知)',
            'first_name': e.get('first_name', ''),
            'last_name': e.get('last_name', ''),
            'email': e.get('value', ''),
            'title': e.get('position', '') or '',
            'linkedin_url': e.get('linkedin', '') or '',
            'phone': e.get('phone_number', '') or '',
            'confidence': e.get('confidence', 0)
        } for e in emails]
        
        print(f'DEBUG contacts count: {len(contacts)}')
        print(f'DEBUG === hunter search end ===')
        
        return jsonify({
            'success': True,
            'contacts': contacts,
            'total': len(contacts),
            'domain': found_domain
        })
    except Exception as e:
        import traceback
        traceback.print_exc()
        return jsonify({'success': False, 'error': str(e)}), 500
    
@hunter_bp.route('/api/hunter/credits', methods=['GET'])
def get_credits():
    """查询Hunter余额"""
    try:
        r = requests.get(
            f'{HUNTER_BASE}/account',
            params={'api_key': HUNTER_KEY},
            timeout=10, verify=False,proxies={'http': None, 'https': None}
        )
        data = r.json()
        info = data.get('data', {})
        return jsonify({
            'success': True,
            'credits': info.get('requests', {}).get('searches', {}).get('available', 0) - info.get('requests', {}).get('searches', {}).get('used', 0)
        })
    except Exception as e:
        return jsonify({'success': False, 'error': str(e), 'credits': 0})
    

@hunter_bp.route('/api/apollo/buyers', methods=['GET'])  # 路由保持不变，前端不用改
def get_buyers():
    try:
        page = int(request.args.get('page', 1))
        page_size = int(request.args.get('page_size', 50))
        search = request.args.get('search', '').strip()

        # 排除：已有邮箱的公司
        companies_with_email = db.session.query(Lead.company).filter(
            Lead.email != None,
            Lead.email != '',
            Lead.company != None,
            Lead.company != ''
        ).distinct().subquery()
        
        # 取每个公司最早的id（邮箱为空 + 公司名不在已有邮箱列表里）
        subq = db.session.query(func.min(Lead.id).label('min_id')).filter(
            db.or_(Lead.email == None, Lead.email == ''),
            Lead.company != None,
            Lead.company != '',
            Lead.status != 'converted',
            ~Lead.company.in_(db.select(companies_with_email))
        ).group_by(Lead.company).subquery()
        
        query = Lead.query.filter(Lead.id.in_(db.select(subq.c.min_id)))
        
        if search:
            query = query.filter(Lead.company.ilike(f'%{search}%'))
        
        total = query.count()
        items = query.order_by(Lead.id.desc()).offset((page-1)*page_size).limit(page_size).all()
        
        return jsonify({
            'success': True,
            'data': [{
                'id': i.id,
                'company': i.company,
                'country': i.country or '',
                'industry': i.industry or ''
            } for i in items],
            'total': total,
            'page': page,
            'page_size': page_size
        })
    except Exception as e:
        return jsonify({'success': False, 'error': str(e)}), 500


@hunter_bp.route('/api/apollo/buyer-detail/<int:lead_id>', methods=['GET'])
def get_buyer_detail(lead_id):
    try:
        lead = Lead.query.get(lead_id)
        if not lead:
            return jsonify({'success': False, 'error': '线索不存在'}), 404
        
        suppliers = db.session.execute(db.text("""
            SELECT supplier, origin_country, COUNT(*) as cnt, SUM(amount) as total_amount
            FROM customs
            WHERE TRIM(buyer) = TRIM(:buyer)
            GROUP BY supplier, origin_country
            ORDER BY cnt DESC
            LIMIT 20
        """), {'buyer': lead.company}).fetchall()
        
        transactions = db.session.execute(db.text("""
            SELECT trade_date, product_desc, quantity, amount, supplier, origin_country
            FROM customs
            WHERE TRIM(buyer) = TRIM(:buyer)
            ORDER BY trade_date DESC
            LIMIT 50
        """), {'buyer': lead.company}).fetchall()
        
        stats = db.session.execute(db.text("""
            SELECT COUNT(*) as cnt, SUM(amount) as total_amount
            FROM customs WHERE TRIM(buyer) = TRIM(:buyer)
        """), {'buyer': lead.company}).fetchone()
        
        return jsonify({
            'success': True,
            'lead': {
                'id': lead.id, 'company': lead.company,
                'country': lead.country or '', 'industry': lead.industry or '',
                'product': lead.product or '',
            },
            'stats': {
                'trade_count': stats[0] or 0,
                'total_amount': float(stats[1] or 0)
            },
            'suppliers': [{
                'supplier': s[0], 'origin_country': s[1],
                'count': s[2], 'total_amount': float(s[3] or 0)
            } for s in suppliers],
            'transactions': [{
                'trade_date': t[0].strftime('%Y-%m-%d') if t[0] else '',
                'product_desc': t[1] or '',
                'quantity': float(t[2] or 0), 'amount': float(t[3] or 0),
                'supplier': t[4] or '', 'origin_country': t[5] or ''
            } for t in transactions]
        })
    except Exception as e:
        return jsonify({'success': False, 'error': str(e)}), 500


@hunter_bp.route('/api/apollo/adopt', methods=['POST'])
def adopt_contacts():
    print(f'DEBUG adopt_contacts called')
    try:
        data = request.json or {}
        lead_id = data.get('lead_id')
        contacts = data.get('contacts', [])
        notes = data.get('notes', '')
        
        if not lead_id or not contacts:
            return jsonify({'success': False, 'error': '参数缺失'}), 400
        
        original_lead = Lead.query.get(lead_id)
        if not original_lead:
            return jsonify({'success': False, 'error': '线索不存在'}), 404
        
        added = 0
        skipped = 0
        for c in contacts:
            email = (c.get('email') or '').strip()
            if not email:
                skipped += 1
                continue
            if Lead.query.filter_by(email=email).first():
                skipped += 1
                continue
            
            new_lead = Lead(
                company=original_lead.company,
                country=original_lead.country,
                industry=original_lead.industry,
                product=original_lead.product,
                channel='Hunter',
                name=c.get('name') or '',
                title=c.get('title') or '',
                email=email,
                phone=c.get('phone') or '',
                linkedin=c.get('linkedin_url') or '',
                notes=notes,
                status='new',
                review_status=None
            )
            db.session.add(new_lead)
            added += 1
        
        # 标记这个公司所有空邮箱的lead为converted
        if added > 0:
            print(f'DEBUG marking leads as converted for company: {original_lead.company}')
            updated = Lead.query.filter(
                Lead.company == original_lead.company,
                db.or_(Lead.email == None, Lead.email == ''),
                Lead.status != 'converted'
            ).update({'status': 'converted'}, synchronize_session=False)
            print(f'DEBUG updated count: {updated}')
                
        db.session.commit()
        return jsonify({'success': True, 'added': added, 'skipped': skipped})
    except Exception as e:
        return jsonify({'success': False, 'error': str(e)}), 500
    

@hunter_bp.route('/api/apollo/stats', methods=['GET'])
def get_stats():
    try:
        from sqlalchemy import func
        # 待处理：邮箱空 + 未converted 的去重公司数
        pending = db.session.query(func.count(func.distinct(Lead.company))).filter(
            db.or_(Lead.email == None, Lead.email == ''),
            Lead.company != None, Lead.company != '',
            Lead.status != 'converted'
        ).scalar() or 0
        
        # 已采纳：channel='Hunter' 的记录数
        accepted = Lead.query.filter(Lead.channel == 'Hunter').count()
        
        # 已跳过：status='skipped' 的（如果有该状态）
        skipped = Lead.query.filter(Lead.status == 'skipped').count()
        
        return jsonify({
            'success': True,
            'pending': pending,
            'accepted': accepted,
            'skipped': skipped,
            'total': pending + accepted + skipped
        })
    except Exception as e:
        return jsonify({'success': False, 'error': str(e)}), 500
    
@hunter_bp.route('/api/ai/ping', methods=['GET'])
def ai_ping():
    from .utils import call_gemini
    result = call_gemini("Say 'hello, I am gemini' in 5 words.")
    return jsonify({
        'success': bool(result),
        'response': result or '调用失败，检查 API key 和 Flask 终端日志'
    })
@hunter_bp.route('/api/ai/extract-products', methods=['POST'])
def ai_extract_products():
    """
    根据采购商名字，从 customs 表查海关记录，调 Gemini 整理出产品清单。
    入参：{ lead_id: 123 }
    返回：{ success, main_products, categories, hs_codes, summary }
    """
    from .utils import call_gemini
    from models import Lead
    import json
    import traceback

    try:
        data = request.get_json() or {}
        lead_id = data.get('lead_id')
        if not lead_id:
            return jsonify({'success': False, 'error': '缺少 lead_id'}), 400

        lead = Lead.query.get(lead_id)
        if not lead:
            return jsonify({'success': False, 'error': '采购商不存在'}), 404

        buyer_name = (lead.company or '').strip()
        if not buyer_name:
            return jsonify({'success': False, 'error': '采购商公司名为空'}), 400

        # 查 customs 表该采购商的所有记录（最多取 50 条喂给模型，避免 prompt 过长）
        rows = db.session.execute(
            db.text("""
                SELECT product_desc, hs_code, supplier, origin_country, quantity, amount, trade_date
                FROM customs
                WHERE TRIM(buyer) = TRIM(:buyer)
                ORDER BY trade_date DESC
                LIMIT 50
            """),
            {'buyer': buyer_name}
        ).fetchall()

        if not rows:
            return jsonify({
                'success': False,
                'error': f'该采购商"{buyer_name}"没有海关记录'
            }), 404

        # 构造 prompt
        trade_lines = []
        for r in rows:
            trade_lines.append(
                f"[{r.trade_date}] HS={r.hs_code or '-'} | Supplier={r.supplier or '-'} | "
                f"Qty={r.quantity or '-'} | Amount={r.amount or '-'} | Product: {(r.product_desc or '').strip()[:200]}"
            )
        trade_text = '\n'.join(trade_lines)

        prompt = f"""You are a trade data analyst. Based on the customs import records below for the buyer "{buyer_name}", extract and organize the products they purchase.

Customs records ({len(rows)} entries):
{trade_text}

Please analyze the raw customs descriptions and produce a clean, well-organized JSON output. Return ONLY valid JSON (no markdown, no code fences, no commentary).

Required JSON structure:
{{
  "main_products": ["product name 1", "product name 2", "product name 3"],
  "categories": ["category A", "category B"],
  "hs_codes": ["8711.20", "4011.40"],
  "top_suppliers": ["supplier name 1", "supplier name 2"],
  "summary": "A concise 2-sentence summary in English describing what this buyer imports and from where."
}}

Rules:
- "main_products": up to 8 clean, normalized product names (deduplicate similar items, translate to simple English)
- "categories": up to 5 broad product categories
- "hs_codes": list unique HS codes found (6-digit format)
- "top_suppliers": up to 5 most frequent suppliers
- "summary": concise trade profile, in English, no marketing fluff
- Output valid JSON ONLY, nothing else.
"""

        ai_text = call_gemini(prompt)
        if not ai_text:
            return jsonify({'success': False, 'error': 'AI 调用失败，请稍后重试'}), 500

        # Gemini 有时会包着 ```json ... ``` 返回，清理一下
        cleaned = ai_text.strip()
        if cleaned.startswith('```'):
            cleaned = cleaned.strip('`').strip()
            if cleaned.startswith('json'):
                cleaned = cleaned[4:].strip()

        try:
            result = json.loads(cleaned)
        except json.JSONDecodeError:
            # 解析失败，把原文也返回让前端看
            return jsonify({
                'success': False,
                'error': 'AI 返回格式解析失败',
                'raw': ai_text[:500]
            }), 500

        return jsonify({
            'success': True,
            'buyer': buyer_name,
            'record_count': len(rows),
            **result
        })

    except Exception as e:
        traceback.print_exc()
        return jsonify({'success': False, 'error': str(e)}), 500
    

@hunter_bp.route('/api/ai/generate-email', methods=['POST'])
def ai_generate_email():
    """
    根据采购商信息 + 提取的产品 + 公司简介，生成英文开发信。
    入参：{ lead_id: 123, products: [...], summary: '...' }
    返回：{ success, subject, body }
    """
    from .utils import call_gemini
    from models import Lead
    import json
    import traceback

    try:
        data = request.get_json() or {}
        lead_id = data.get('lead_id')
        products = data.get('products') or []
        ai_summary = data.get('summary') or ''
        recipient_name = (data.get('recipient_name') or '').strip()

        if not lead_id:
            return jsonify({'success': False, 'error': '缺少 lead_id'}), 400

        lead = Lead.query.get(lead_id)
        if not lead:
            return jsonify({'success': False, 'error': '采购商不存在'}), 404

        # 读公司简介
        cp_row = db.session.execute(db.text("""
            SELECT company_name, tagline, products, advantages, website,
                   contact_email, contact_name, contact_title
            FROM company_profile
            ORDER BY id LIMIT 1
        """)).fetchone()
        if not cp_row:
            return jsonify({'success': False, 'error': '请先在 company_profile 表配置公司信息'}), 500

        cp = {
            'company_name': cp_row[0] or '',
            'tagline': cp_row[1] or '',
            'products': cp_row[2] or '',
            'advantages': cp_row[3] or '',
            'website': cp_row[4] or '',
            'contact_email': cp_row[5] or '',
            'contact_name': cp_row[6] or '',
            'contact_title': cp_row[7] or '',
        }

        buyer_name = (lead.company or '').strip()
        buyer_country = (lead.country or '').strip()
        products_text = ', '.join(products[:8]) if products else 'general products'

        prompt = f"""You are an experienced B2B sales person writing a cold outreach email in ENGLISH.

ABOUT MY COMPANY:
- Company name: {cp['company_name']}
- One-liner: {cp['tagline']}
- Our products: {cp['products']}
- Advantages: {cp['advantages']}
- Website: {cp['website']}

ABOUT THE PROSPECT (potential buyer):
- Buyer company: {buyer_name}
- Country: {buyer_country}
- Contact person: {recipient_name or 'unknown (use a generic professional greeting)'}
- They import: {products_text}
- Trade profile: {ai_summary}

YOUR TASK:
Write a personalized cold outreach email (English) introducing my company as a potential supplier.

REQUIREMENTS:
- Tone: professional, concise, sincere, NOT salesy or aggressive
- Greeting: if a contact person name is provided, use "Dear [first name]," (first name only). Otherwise use "Hello," — DO NOT use "Dear Sir/Madam".
- Length: ~120-180 words for body (do not overwrite)
- Mention the prospect's actual import products to show research
- Highlight ONE key advantage of my company that's relevant to them
- End with a soft call-to-action (offer a quick call or sample catalog)
- Do NOT use exaggerated phrases like "best in industry", "world-leading", etc.
- Sign off with: {cp['contact_name']}, {cp['contact_title']}, {cp['company_name']}

OUTPUT FORMAT:
Return ONLY valid JSON, no markdown, no code fences. Structure:
{{
  "subject": "the email subject (under 70 chars)",
  "body": "the full email body in English, including greeting and signature, line breaks as \\n"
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
            'subject': result.get('subject', '') or 'Introduction from a potential supplier',
            'body': result.get('body', '') or '',
            'recipient': lead.email or '',
            'recipient_name': lead.name or '',
        })

    except Exception as e:
        traceback.print_exc()
        return jsonify({'success': False, 'error': str(e)}), 500

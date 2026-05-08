# routes_ocr.py
# Instagram/社交截图 OCR 识别路由

from flask import session
import os
import re
import base64
import hashlib
import hmac
import time
import json
from datetime import datetime
from flask import Blueprint, request, jsonify, current_app
import requests
import pandas as pd
from PIL import Image
import io
from models import db, Lead, ImportBatch, ImportLogDetail
from google import genai
from google.genai import types
import google.generativeai as genai
from PIL import Image
from dotenv import find_dotenv,load_dotenv
from .utils import _current_operator

load_dotenv(find_dotenv())


os.environ['HTTP_PROXY'] = 'http://127.0.0.1:7897'  # 改成你的代理端口
os.environ['HTTPS_PROXY'] = 'http://127.0.0.1:7897'


ocr_bp = Blueprint('ocr', __name__)

excel_cache = {}

# ==================== 配置 ====================

# 禁止词（状态栏、无关信息）
CONTACT_KEYWORDS = ['contact', 'call', 'text', 'email', 'whatsapp', 'address']
STATS_KEYWORDS = ['posts', 'followers', 'following', '帖子', '粉丝', '关注']
FORBIDDEN_KEYWORDS = ['VPN', '4G', '5G', 'WIFI', 'BATTERY', '%']
TIME_KEYWORDS = ['AM', 'PM']  # 单独处理时间

# ==================== 获取API密钥 ====================    

def get_gemini_config():
    """从环境变量获取Gemini API Key"""
    GEMINI_API_KEY = os.getenv('GEMINI_API_KEY', '')
    return GEMINI_API_KEY


@ocr_bp.route('/api/ocr/import', methods=['POST'])
def import_leads():
    """导入识别结果到Lead表"""
    try:
        data = request.get_json()
        batch_id = data.get('batch_id', '')
        platform = data.get('platform', 'instagram')
        leads = data.get('leads', [])
        
        if not leads:
            return jsonify({'success': False, 'message': '没有要导入的数据'})
        
        # 创建导入批次
        import_batch = ImportBatch(
            batch_code=batch_id,
            file_name=f'{platform}_ocr_import',
            source_type=platform,
            total_count=len(leads),
            success_count=0,
            skip_count=0,
            created_at=datetime.now()
        )
        db.session.add(import_batch)
        db.session.flush()
        
        success_count = 0
        duplicate_count = 0
        error_count = 0
 
        for idx, lead_data in enumerate(leads):
            email = lead_data.get('email', '').strip().lower()
            row_num = idx + 1
            
            # 检查重复
            if email:
                existing = Lead.query.filter_by(email=email).first()
                if existing:
                    duplicate_count += 1
                    # 记录重复详情
                    detail = ImportLogDetail(
                        batch_code=batch_id,
                        row_num=row_num,
                        status='duplicate',
                        nickname=lead_data.get('nickname', ''),
                        company=lead_data.get('company', ''),
                        email=email,
                        phone=lead_data.get('phone', ''),
                        whatsapp=lead_data.get('whatsapp', ''),
                        website=lead_data.get('website', ''),
                        title=lead_data.get('title', ''),
                        address=lead_data.get('address', ''),
                        country=lead_data.get('country', ''),
                        city=lead_data.get('city', ''),
                        birthday=lead_data.get('birthday', ''),      # 加这行
                        linkedin=lead_data.get('linkedin', ''),      # 加这行
                        facebook=lead_data.get('facebook', ''),      # 加这行
                        twitter=lead_data.get('twitter', ''),        # 加这行
                        instagram=lead_data.get('instagram', '')     # 加这行
                    )
                    db.session.add(detail)
                    continue
            
            # 检查有效性（至少有一个联系方式）
            has_contact = bool(email or lead_data.get('phone') or lead_data.get('mobile') or lead_data.get('whatsapp'))
            if not has_contact:
                error_count += 1
                # 记录无效详情
                detail = ImportLogDetail(
                    batch_code=batch_id,
                    row_num=row_num,
                    status='error',
                    nickname=lead_data.get('nickname', ''),
                    company=lead_data.get('company', ''),
                    email=email,
                    phone=lead_data.get('phone', ''),
                    whatsapp=lead_data.get('whatsapp', ''),
                    website=lead_data.get('website', ''),
                    title=lead_data.get('title', ''),
                    address=lead_data.get('address', ''),
                    country=lead_data.get('country', ''),
                    city=lead_data.get('city', ''),
                    birthday=lead_data.get('birthday', ''),      # 加这行
                    linkedin=lead_data.get('linkedin', ''),      # 加这行
                    facebook=lead_data.get('facebook', ''),      # 加这行
                    twitter=lead_data.get('twitter', ''),        # 加这行
                    instagram=lead_data.get('instagram', '')    # 加这行
                        )
                db.session.add(detail)
                continue
            
            # 创建Lead
            lead = Lead(
                name=lead_data.get('nickname', ''),
                email=email,
                phone=lead_data.get('phone', ''),
                company=lead_data.get('company', ''),
                title=lead_data.get('title', ''),
                website=lead_data.get('website', ''),
                address=lead_data.get('address', ''),
                country=lead_data.get('country', ''),
                city=lead_data.get('city', ''),
                source_type='social',
                status='new',
                import_batch=import_batch.id
            )
            owner_id=session.get('user_id', 1),
            created_by=session.get('user_id', 1)
            db.session.add(lead)
            success_count += 1
            
            # 记录成功详情
            detail = ImportLogDetail(
            batch_code=batch_id,
            row_num=row_num,
            status='success',
            nickname=lead_data.get('nickname', ''),
            company=lead_data.get('company', ''),
            email=email,
            phone=lead_data.get('phone', ''),
            whatsapp=lead_data.get('whatsapp', ''),
            website=lead_data.get('website', ''),
            title=lead_data.get('title', ''),
            address=lead_data.get('address', ''),
            country=lead_data.get('country', ''),
            city=lead_data.get('city', ''),
            birthday=lead_data.get('birthday', ''),      # 加这行
            linkedin=lead_data.get('linkedin', ''),      # 加这行
            facebook=lead_data.get('facebook', ''),      # 加这行
            twitter=lead_data.get('twitter', ''),        # 加这行
            instagram=lead_data.get('instagram', '')    # 加这行
        )
            db.session.add(detail)
        
        # 更新批次统计
        import_batch.success_count = success_count
        import_batch.skip_count = duplicate_count + error_count
        import_batch.new_count = success_count
        import_batch.duplicate_count = duplicate_count
        import_batch.error_count = error_count
        
        db.session.commit()
        
        return jsonify({
            'success': True,
            'success_count': success_count,
            'duplicate_count': duplicate_count,
            'error_count': error_count
        })
    except Exception as e:
        db.session.rollback()
        import traceback
        traceback.print_exc()
        return jsonify({'success': False, 'message': str(e)})


# def get_gemini_config():
#     """从数据库获取Gemini API配置"""
#     try:
#         from models import ApiConfig
#         config = ApiConfig.query.filter_by(name='GEMINI_API_KEY').first()
#         if config:
#             return config.api_key
#         return None
#     except Exception as e:
#         print(f"获取Gemini配置失败: {e}")
#         return None
 

@ocr_bp.route('/api/ocr/recognize_social', methods=['POST'])
def recognize_social():
    """社媒图片识别 - 只用Gemini"""
    if 'image' not in request.files:
        return jsonify({'success': False, 'message': '未上传图片'})
    
    image_file = request.files['image']
    batch_id = request.form.get('batch_id', '')
    
    if not image_file.filename:
        return jsonify({'success': False, 'message': '图片文件无效'})
    
    try:
        # 读取图片数据
        image_data = image_file.read()
        filename = image_file.filename
        
        print(f"=== 社媒图片识别 ===")
        print(f"文件名: {filename}")
        print(f"批次ID: {batch_id}")
        
        # 只用Gemini识别
        gemini_data = gemini_social_ocr(image_data)
        
        if not gemini_data:
            return jsonify({'success': False, 'message': 'Gemini识别失败'})
        
        # 构建结果（去掉mobile字段）
        field_list = ['nickname', 'company', 'title', 'email', 'phone', 'whatsapp', 
              'website', 'address', 'country', 'city', 'birthday', 
              'linkedin', 'facebook', 'twitter', 'instagram']
        fields = {}
        
        for field in field_list:
            fields[field] = {
                'gemini': gemini_data.get(field, '')
            }
        
        result = {
            'filename': filename,
            'fields': fields,
            'compare_mode': 'single'
        }
        
        return jsonify({'success': True, 'result': result})
        
    except Exception as e:
        import traceback
        traceback.print_exc()
        return jsonify({'success': False, 'message': str(e)})
 
 
def gemini_social_ocr(image_data):
    """Gemini社媒图片识别"""
    api_key = get_gemini_config()
    if not api_key:
        print("Gemini: API key未配置")
        return None
    
    try:
        import google.generativeai as genai
        from PIL import Image
        import io
        import re
        import json
        
        print("Gemini: 开始配置...")
        genai.configure(api_key=api_key)
        model = genai.GenerativeModel("gemini-2.5-flash-lite")
        
        # 将图片转为PIL Image
        img = Image.open(io.BytesIO(image_data))
        # 确保是RGB模式
        if img.mode != 'RGB':
            img = img.convert('RGB')
        img.thumbnail((1024, 1024), Image.LANCZOS)
        print(f"Gemini: 图片大小 {img.size}")
        
        prompt = """
Analyze this image carefully and extract contact information.
 
Return ONLY a JSON object with these exact keys:
"nickname", "company", "title", "email", "phone", "whatsapp", "website", "address"
 
Extraction rules:
- nickname: Full person name or username (without @ symbol)
- company: Business or brand name, use "" if not found
- title: Job title or position if visible, else ""
- email: Complete email address including @ symbol, use "" if not found
- phone: Any phone number found (landline or mobile), join multiple with " ", use "" if not found
- whatsapp: This is the MOST CRITICAL field. Extract phone numbers for WhatsApp contact. Rules:
  * If number has + country code (e.g. +91xxx, +55xxx, +86xxx, +1xxx), put it here
  * If number has WhatsApp icon or label nearby, put it here  
  * If only one phone number exists in the image, copy it here too (add country code if you can identify the country)
  * Join multiple numbers with " "
  * Keep exact format with country code
  * Common country codes: +91(India), +55(Brazil), +86(China), +1(USA), +44(UK), +971(UAE), +62(Indonesia), +60(Malaysia)
  * If you see numbers like "91 98765 43210" or "0091-9876543210", format as "+919876543210"
- website: Website URL exactly as shown, use "" if not found
- address: Full address if visible, else ""
 
IMPORTANT:
- WhatsApp field is the most important - make sure to capture phone numbers correctly
- Copy phone numbers EXACTLY digit by digit
- If a number looks like a mobile number, also put it in whatsapp field with country code
- Return raw JSON only, no markdown, no explanation
 
Example: {"nickname": "John Smith", "company": "ABC Corp", "title": "Sales Manager", "email": "john@abc.com", "phone": "9876543210", "whatsapp": "+919876543210", "website": "www.abc.com", "address": "123 Main St, Mumbai"}
"""
        
        print("Gemini: 发送请求...")
        response = model.generate_content([prompt, img],request_options={"timeout": 60} )   # 60秒超时
        print("Gemini: 收到响应")
        
        # 解析返回的JSON
        text = response.text.strip()
        print(f"Gemini原始返回: {text[:500]}...")
        
        # 去掉可能的markdown代码块标记
        text = re.sub(r'```(?:json)?', '', text).strip()
        if text.endswith('```'):
            text = text[:-3].strip()
        
        # 提取JSON
        match = re.search(r'\{.*\}', text, re.DOTALL)
        if match:
            text = match.group()
        
        data = json.loads(text)
        print("Gemini识别结果:", data)
        
        # 清理数据
        for key in data:
            if data[key] == 'N/A' or data[key] is None:
                data[key] = ''
        
        # 处理换行符
        if data.get('phone'):
            data['phone'] = data['phone'].replace('\n', ' ')
        if data.get('whatsapp'):
            data['whatsapp'] = data['whatsapp'].replace('\n', ' ')
        
        return data
        
    except Exception as e:
        import traceback
        print(f"Gemini识别失败: {e}")
        traceback.print_exc()
        return None
 

def save_clean_history(lead_id, field_name, old_value, new_value, clean_type, clean_result, error_msg=None):
    """保存清洗历史记录"""
    _op_id, _op_name = _current_operator()
    history = CleanHistory(
        lead_id=lead_id,
        field_name=field_name,
        old_value=old_value,
        new_value=new_value,
        clean_type=clean_type,
        clean_result=clean_result,
        error_msg=error_msg,
        operator_id=_op_id,
        operator_name=_op_name
    )
    db.session.add(history)
    return history

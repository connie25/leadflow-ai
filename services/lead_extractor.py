# -*- coding: utf-8 -*-
"""
Gemini 客户信息提取层
输入: 搜索结果(title + url + snippet)
输出: 结构化客户信息或 None(非客户内容)

并发: 3 路
限速: 每分钟 15 次(Gemini 免费版)
重试: 单条 2 次
"""
import os
import json
import time
import logging
import threading
import re
from concurrent.futures import ThreadPoolExecutor, as_completed

logger = logging.getLogger(__name__)


# ════════════════════════════════════════════════════════════
# 限速器:每分钟最多 15 次
# ════════════════════════════════════════════════════════════
class RateLimiter:
    def __init__(self, max_calls_per_minute=10):
        self.max_calls = max_calls_per_minute
        self.calls = []  # 记录每次调用时间戳
        self.lock = threading.Lock()

    def acquire(self):
        """阻塞直到可以发起下一次调用"""
        while True:
            with self.lock:
                now = time.time()
                # 清理 60 秒前的记录
                self.calls = [t for t in self.calls if now - t < 60]
                if len(self.calls) < self.max_calls:
                    self.calls.append(now)
                    return
                # 算出最早的调用什么时候过期,等到那时候
                wait = 60 - (now - self.calls[0]) + 0.1
            logger.info(f"[rate_limiter] 等待 {wait:.1f}s 避免超限")
            time.sleep(max(wait, 0.5))


_rate_limiter = RateLimiter(max_calls_per_minute=5)


# ════════════════════════════════════════════════════════════
# Gemini 客户端(兼容老 SDK google.generativeai)
# ════════════════════════════════════════════════════════════
def _get_gemini_model():
    """返回一个可调用的 Gemini 模型对象"""
    api_key = os.environ.get('GEMINI_API_KEY', '').strip()
    if not api_key:
        raise RuntimeError('GEMINI_API_KEY 未配置')

    try:
        import google.generativeai as genai
        genai.configure(api_key=api_key)
        #model_name = os.environ.get('GEMINI_MODEL', 'gemini-2.0-flash-exp')
        model_name = _get_config('gemini_model', 'gemini-3.1-flash-lite-preview')
        return genai.GenerativeModel(model_name)
    except ImportError:
        raise RuntimeError('google-generativeai 库未安装')
    
# ════════════════════════════════════════════════════════════
# 从 system_configs 表读取配置
# ════════════════════════════════════════════════════════════
def _get_config(key, default=None):
    """从 system_configs 表读取一条配置,失败时返回默认值"""
    try:
        from models import db
        from sqlalchemy import text
        row = db.session.execute(
            text("SELECT config_value FROM system_configs WHERE config_key=:k LIMIT 1"),
            {'k': key}
        ).fetchone()
        if row and row[0]:
            return row[0]
    except Exception as e:
        logger.warning(f"[config] 读取 {key} 失败: {e}")
    return default


def _get_gemini_max_retries():
    """从配置读重试次数,默认 2"""
    try:
        return int(_get_config('gemini_max_retries', '2') or '2')
    except Exception:
        return 2

# ════════════════════════════════════════════════════════════
# 提取 prompt
# ════════════════════════════════════════════════════════════
EXTRACT_PROMPT = """你是一个汽车配件 B2B 客户信息提取助手。
请从以下网页搜索结果中提取**潜在客户公司**的联系信息。

【输入】
网页标题: {title}
网页URL: {url}
网页摘要: {snippet}

【输出要求】
- 如果是新闻、博客、招聘、个人博客、维基百科、论坛 → 返回 {{"is_customer": false}}
- 如果是潜在的公司客户(经销商/批发商/进口商/采购商/代理商) → 返回完整 JSON
- 邮箱必须真实出现在内容中,不要编造
- country 用中文(如"德国"而不是"Germany"),city 同理
- 所有字段都可空,但 company 至少要有

【输出 JSON 格式】(只返回 JSON,不要任何其他文字)
{{
  "is_customer": true,
  "company": "公司全名",
  "name": "联系人姓名",
  "title": "职位",
  "email": "邮箱",
  "phone": "电话",
  "whatsapp": "WhatsApp号码",
  "website": "官网URL",
  "country": "国家(中文)",
  "city": "城市(中文)",
  "address": "地址"
}}

无法填的字段用空字符串 ""。
"""


# ════════════════════════════════════════════════════════════
# 单条提取
# ════════════════════════════════════════════════════════════
def _extract_single(model, search_item):
    """对一个搜索结果提取客户信息。

    Args:
        model: gemini 模型对象
        search_item: {'title','url','snippet'}

    Returns:
        dict (客户信息) 或 None (非客户/失败)
    """
    title = (search_item.get('title') or '')[:500]
    url = (search_item.get('url') or '')[:500]
    snippet = (search_item.get('snippet') or '')[:1500]

    if not title and not snippet:
        return None

    prompt = EXTRACT_PROMPT.format(title=title, url=url, snippet=snippet)

    last_error = None
    for attempt in range(3):  # 1 次正常 + 2 次重试
        try:
            _rate_limiter.acquire()
            response = model.generate_content(prompt)
            text = (response.text or '').strip()

            # 清理可能的 markdown 围栏
            text = re.sub(r'^```(?:json)?\s*', '', text)
            text = re.sub(r'\s*```\s*$', '', text)
            text = text.strip()

            data = json.loads(text)
            if not data.get('is_customer'):
                return None

            company = (data.get('company') or '').strip()
            if not company:
                return None  # 公司名都没有就不要了

            return {
                'company': company[:200],
                'name': (data.get('name') or '').strip()[:100],
                'title': (data.get('title') or '').strip()[:100],
                'email': (data.get('email') or '').strip().lower()[:200],
                'phone': (data.get('phone') or '').strip()[:50],
                'whatsapp': (data.get('whatsapp') or '').strip()[:100],
                'website': (data.get('website') or '').strip()[:200],
                'country': (data.get('country') or '').strip()[:100],
                'city': (data.get('city') or '').strip()[:100],
                'address': (data.get('address') or '').strip()[:300],
                'source_url': url,
                'source_snippet': (snippet or '')[:1000],
            }

        except json.JSONDecodeError as e:
            last_error = f'JSON 解析失败: {e}, 原文: {text[:200]}'
            logger.warning(f"[extract] 第 {attempt+1} 次 JSON 失败: {last_error}")
        except Exception as e:
            last_error = str(e)
            logger.warning(f"[extract] 第 {attempt+1} 次失败: {e}")

        if attempt < 2:
            time.sleep(2)

    logger.error(f"[extract] 提取失败放弃: url={url[:80]} 原因={last_error}")
    return None


# ════════════════════════════════════════════════════════════
# 批量并发提取
# ════════════════════════════════════════════════════════════
def extract_customers(search_items, on_each=None, max_workers=1):
    """批量从搜索结果提取客户信息。

    Args:
        search_items: list of {'title','url','snippet'}
        on_each: 回调函数 fn(customer_dict 或 None, idx, total)
                 每提取完一条就调用,用于实时更新进度
        max_workers: 并发数,默认 3

    Returns:
        list of customer dict (过滤掉 None)
    """
    if not search_items:
        return []

    model = _get_gemini_model()
    total = len(search_items)
    results = []

    with ThreadPoolExecutor(max_workers=max_workers) as executor:
        future_to_idx = {
            executor.submit(_extract_single, model, item): idx
            for idx, item in enumerate(search_items)
        }

        completed = 0
        for future in as_completed(future_to_idx):
            idx = future_to_idx[future]
            try:
                customer = future.result()
            except Exception as e:
                logger.error(f"[extract] 任务异常: {e}")
                customer = None

            completed += 1
            if customer:
                results.append(customer)

            if on_each:
                try:
                    on_each(customer, completed, total)
                except Exception as e:
                    logger.error(f"[extract] on_each 回调异常: {e}")

    return results

# ============================================================
# URL 抓取功能 - 追加到 services/lead_extractor.py 末尾
# ============================================================

# 从网页文本提取客户的 prompt
WEBPAGE_EXTRACT_PROMPT = """你是一个汽车配件 B2B 客户信息提取助手。
以下是从一个公司网站抓取的内容(可能包含首页、关于我们、联系我们等多个页面)。
请提取这家公司作为**潜在客户**的联系信息。

【输入网页内容】
{content}

【输出要求】
- 提取这家公司的完整联系信息
- 邮箱必须真实出现在内容中,不要编造
- 优先提取销售/采购/管理相关邮箱(sales@/info@/contact@/manager@)
- 电话和地址优先取"Contact Us"或"联系我们"页面里的
- country 用中文(如"德国"而不是"Germany"),city 同理
- 如果内容看起来不是公司官网(比如 404 页面、博客、新闻聚合站) → 返回 {{"is_customer": false}}

【输出 JSON 格式】(只返回 JSON,不要任何其他文字)
{{
  "is_customer": true,
  "company": "公司全名",
  "name": "联系人姓名",
  "title": "职位",
  "email": "邮箱",
  "phone": "电话",
  "whatsapp": "WhatsApp号码",
  "website": "官网URL",
  "country": "国家(中文)",
  "city": "城市(中文)",
  "address": "地址"
}}

无法填的字段用空字符串 ""。
"""


def extract_customer_from_webpage(combined_text, source_url):
    """从一个网站抓取的合并文本中提取客户信息。

    Args:
        combined_text: 抓取的所有页面文本拼接
        source_url: 原始 URL(用作 fallback 的网站字段)

    Returns:
        dict (客户信息) 或 None (非客户/失败)
    """
    if not combined_text or len(combined_text) < 50:
        return None

    # 截断:Gemini 输入限制 + 减少 token 消耗
    content = combined_text[:8000] if len(combined_text) > 8000 else combined_text

    model = _get_gemini_model()
    prompt = WEBPAGE_EXTRACT_PROMPT.format(content=content)

    last_error = None
    max_retries = _get_gemini_max_retries()
    total_attempts = max_retries + 1

    for attempt in range(total_attempts):
        try:
            _rate_limiter.acquire()
            response = model.generate_content(prompt)
            text = (response.text or '').strip()

            # 清理 markdown 围栏
            text = re.sub(r'^```(?:json)?\s*', '', text)
            text = re.sub(r'\s*```\s*$', '', text)
            text = text.strip()

            data = json.loads(text)
            if not data.get('is_customer'):
                return None

            company = (data.get('company') or '').strip()
            if not company:
                return None

            return {
                'company': company[:200],
                'name': (data.get('name') or '').strip()[:100],
                'title': (data.get('title') or '').strip()[:100],
                'email': (data.get('email') or '').strip().lower()[:200],
                'phone': (data.get('phone') or '').strip()[:50],
                'whatsapp': (data.get('whatsapp') or '').strip()[:100],
                'website': (data.get('website') or '').strip()[:200] or source_url,
                'country': (data.get('country') or '').strip()[:100],
                'city': (data.get('city') or '').strip()[:100],
                'address': (data.get('address') or '').strip()[:300],
            }

        except json.JSONDecodeError as e:
            last_error = f'JSON 解析失败: {e}, 原文: {text[:200]}'
            logger.warning(f"[webpage_extract] 第 {attempt+1} 次 JSON 失败")
        except Exception as e:
            last_error = str(e)
            # 配额耗尽不再重试
            if '429' in str(e) or 'quota' in str(e).lower() or 'exceeded' in str(e).lower():
                logger.error(f"[webpage_extract] Gemini 配额耗尽: {e}")
                raise GeminiQuotaExceededError(str(e))
            logger.warning(f"[webpage_extract] 第 {attempt+1} 次失败: {e}")

        if attempt < total_attempts - 1:
            time.sleep(2)

    logger.error(f"[webpage_extract] 提取失败放弃: url={source_url} 原因={last_error}")
    return None


class GeminiQuotaExceededError(Exception):
    """Gemini 配额耗尽,应立即终止整个任务"""
    pass


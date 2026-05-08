# -*- coding: utf-8 -*-
"""
URL 抓取服务
支持两种深度模式:
- home: 只抓首页
- deep: 首页 + 5 个常见二级页(contact/about/team)
"""
import re
import logging
import requests
from urllib.parse import urlparse, urljoin

logger = logging.getLogger(__name__)


# 二级页常见路径(按优先级排序)
SECONDARY_PATHS = [
    '/contact',
    '/contact-us',
    '/about',
    '/about-us',
    '/team',
]

# UA 伪装
DEFAULT_HEADERS = {
    'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 '
                  '(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36',
    'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8',
    'Accept-Language': 'en-US,en;q=0.9',
}

REQUEST_TIMEOUT = 15  # 单页超时(秒)
MAX_CONTENT_LENGTH = 200_000  # 单页最大字符数(避免大页面拖死)


def normalize_url(url):
    """规范化输入 URL,补全协议头"""
    url = (url or '').strip()
    if not url:
        return None
    # 没有协议头的补 https://
    if not re.match(r'^https?://', url, re.I):
        url = 'https://' + url
    return url


def extract_text_from_html(html):
    """从 HTML 抽取纯文本(简单实现,不依赖 BeautifulSoup 减少负担)。
    保留邮箱、电话等信息的相对位置。
    """
    if not html:
        return ''

    # 删 script/style 标签及内容
    html = re.sub(r'<script[^>]*>.*?</script>', ' ', html, flags=re.DOTALL | re.IGNORECASE)
    html = re.sub(r'<style[^>]*>.*?</style>', ' ', html, flags=re.DOTALL | re.IGNORECASE)
    # 删 HTML 注释
    html = re.sub(r'<!--.*?-->', ' ', html, flags=re.DOTALL)
    # 转换换行标签
    html = re.sub(r'<br\s*/?>', '\n', html, flags=re.IGNORECASE)
    html = re.sub(r'</(p|div|li|h[1-6]|tr)>', '\n', html, flags=re.IGNORECASE)
    # 删剩余的所有标签
    html = re.sub(r'<[^>]+>', ' ', html)
    # 解码常见 HTML 实体
    html = html.replace('&nbsp;', ' ').replace('&amp;', '&').replace('&lt;', '<').replace('&gt;', '>').replace('&quot;', '"').replace('&#39;', "'")
    # 压缩多余空白
    html = re.sub(r'[ \t]+', ' ', html)
    html = re.sub(r'\n{3,}', '\n\n', html)
    text = html.strip()

    if len(text) > MAX_CONTENT_LENGTH:
        text = text[:MAX_CONTENT_LENGTH]

    return text


def fetch_one_page(url):
    """抓单个 URL,返回 (text, error_message)
    成功返回 (文本, None)
    失败返回 (None, 错误信息)
    """
    try:
        resp = requests.get(
            url,
            headers=DEFAULT_HEADERS,
            timeout=REQUEST_TIMEOUT,
            allow_redirects=True,
            verify=True,
        )
        if resp.status_code != 200:
            return None, f'HTTP {resp.status_code}'
        # 编码处理:requests 自动检测的编码可能不准
        if resp.encoding == 'ISO-8859-1':
            resp.encoding = resp.apparent_encoding or 'utf-8'
        html = resp.text or ''
        text = extract_text_from_html(html)
        return text, None
    except requests.exceptions.Timeout:
        return None, '请求超时'
    except requests.exceptions.SSLError:
        return None, 'SSL 证书错误'
    except requests.exceptions.ConnectionError as e:
        return None, f'连接失败: {str(e)[:100]}'
    except requests.exceptions.RequestException as e:
        return None, f'请求异常: {str(e)[:100]}'
    except Exception as e:
        return None, f'未知错误: {str(e)[:100]}'


def fetch_url_with_depth(url, depth='home'):
    """根据深度抓取 URL。

    Args:
        url: 输入 URL(必须是规范化后的)
        depth: 'home' 仅首页 / 'deep' 首页+二级页

    Returns:
        dict {
            'url': str,                # 原始 URL
            'pages_fetched': int,      # 实际抓到的页面数
            'combined_text': str,      # 所有页面文本合并
            'fetch_status': str,       # 'success' / 'failed' / 'no_data'
            'fetch_error': str,        # 失败原因(失败时)
        }
    """
    parsed = urlparse(url)
    base = f'{parsed.scheme}://{parsed.netloc}'

    pages = []  # [(url, text)]

    # 1. 抓首页
    home_text, home_err = fetch_one_page(url)
    if home_text:
        pages.append((url, home_text))
    elif depth == 'home':
        # 仅首页模式下首页失败 = 整体失败
        return {
            'url': url,
            'pages_fetched': 0,
            'combined_text': '',
            'fetch_status': 'failed',
            'fetch_error': home_err or '无法访问首页',
        }

    # 2. 二级页(仅在 deep 模式)
    if depth == 'deep':
        for path in SECONDARY_PATHS:
            sub_url = urljoin(base, path)
            sub_text, sub_err = fetch_one_page(sub_url)
            if sub_text:
                pages.append((sub_url, sub_text))

    if not pages:
        return {
            'url': url,
            'pages_fetched': 0,
            'combined_text': '',
            'fetch_status': 'failed',
            'fetch_error': home_err or '所有页面均无法访问',
        }

    # 拼接文本,带页面 URL 标识
    combined_parts = []
    for page_url, page_text in pages:
        combined_parts.append(f'=== {page_url} ===\n{page_text}')
    combined_text = '\n\n'.join(combined_parts)

    # 总长度限制
    if len(combined_text) > MAX_CONTENT_LENGTH * 2:
        combined_text = combined_text[:MAX_CONTENT_LENGTH * 2]

    return {
        'url': url,
        'pages_fetched': len(pages),
        'combined_text': combined_text,
        'fetch_status': 'success',
        'fetch_error': None,
    }

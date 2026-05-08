# -*- coding: utf-8 -*-
"""
搜索引擎抽象层
支持 Serper (付费但免费 2500 次) 和 DuckDuckGo (永久免费)
通过 .env 中 SEARCH_PROVIDER 切换
"""
import os
import time
import json
import logging
import requests

logger = logging.getLogger(__name__)


# ─── 国家代码 → 国家名(用于 Serper 的 gl 参数和拼接搜索词) ───
COUNTRY_CODE_TO_NAME = {
    'DE': 'Germany', 'US': 'United States', 'GB': 'United Kingdom',
    'FR': 'France', 'IT': 'Italy', 'ES': 'Spain', 'NL': 'Netherlands',
    'AE': 'United Arab Emirates', 'SA': 'Saudi Arabia', 'TR': 'Turkey',
    'IN': 'India', 'JP': 'Japan', 'KR': 'South Korea', 'TH': 'Thailand',
    'VN': 'Vietnam', 'ID': 'Indonesia', 'MY': 'Malaysia', 'PH': 'Philippines',
    'AU': 'Australia', 'NZ': 'New Zealand', 'CA': 'Canada', 'MX': 'Mexico',
    'BR': 'Brazil', 'AR': 'Argentina', 'RU': 'Russia', 'PL': 'Poland',
    'EG': 'Egypt', 'ZA': 'South Africa', 'NG': 'Nigeria', 'KE': 'Kenya',
    # 不在表里的国家会原样使用代码,后端不做严格校验
}


def _build_search_query(keyword, countries):
    """把关键词和国家拼接成搜索查询。

    例: keyword='汽车配件批发', countries=['DE','FR']
        → '汽车配件批发 (Germany OR France)'
    """
    if not countries:
        return keyword
    country_names = [COUNTRY_CODE_TO_NAME.get(c, c) for c in countries]
    if len(country_names) == 1:
        return f"{keyword} {country_names[0]}"
    return f"{keyword} ({' OR '.join(country_names)})"


# ════════════════════════════════════════════════════════════
# Serper.dev
# ════════════════════════════════════════════════════════════

def search_via_serper(keyword, countries=None, max_results=50):
    """通过 Serper.dev 调用 Google 搜索。

    返回: list of dict, 每条形如:
        {'title': '...', 'url': '...', 'snippet': '...'}

    抛异常时由调用方处理(error_code 区分原因)。
    """
    api_key = os.environ.get('SERPER_API_KEY', '').strip()
    if not api_key:
        raise SearchProviderError('config_missing', 'SERPER_API_KEY 未配置')

    query = _build_search_query(keyword, countries)
    # Serper 单次最多 100 条,如果用户上限 > 100 要分页
    page_size = min(max_results, 100)

    headers = {
        'X-API-KEY': api_key,
        'Content-Type': 'application/json',
    }

    all_results = []
    page = 1
    # Serper 有 1 次重试
    last_error = None
    while len(all_results) < max_results and page <= 5:  # 兜底最多 5 页
        payload = {
            'q': query,
            'num': page_size,
            'page': page,
        }
        # 如果只选了 1 个国家,加 gl 参数(地理偏好)
        if countries and len(countries) == 1:
            payload['gl'] = countries[0].lower()

        success = False
        for attempt in range(2):  # 2 次尝试 = 1 次重试
            try:
                # 显式 UTF-8 编码 body,避免中文关键词触发 latin-1 错误
                body = json.dumps(payload, ensure_ascii=False).encode('utf-8')
                resp = requests.post(
                    'https://google.serper.dev/search',
                    headers=headers,
                    data=body,
                    timeout=30,
                )
                if resp.status_code == 401:
                    raise SearchProviderError('config_missing', 'Serper API key 无效')
                if resp.status_code == 402 or resp.status_code == 429:
                    raise SearchProviderError('quota_exceeded', 'Serper 配额已用完')
                resp.raise_for_status()
                data = resp.json()
                organic = data.get('organic', []) or []
                for item in organic:
                    all_results.append({
                        'title': item.get('title', ''),
                        'url': item.get('link', ''),
                        'snippet': item.get('snippet', ''),
                    })
                success = True
                break
            except SearchProviderError:
                raise
            except Exception as e:
                last_error = e
                logger.warning(f"[serper] 第 {attempt+1} 次失败: {e}")
                time.sleep(2)

        if not success:
            # 重试后仍失败
            if not all_results:
                raise SearchProviderError('network_error', f'Serper 调用失败: {last_error}')
            else:
                # 已有部分结果,中止分页但不抛错
                break

        if len(organic) < page_size:
            # 没更多了
            break
        page += 1

    return all_results[:max_results]


# ════════════════════════════════════════════════════════════
# DuckDuckGo (永久免费,但容易被限速)
# ════════════════════════════════════════════════════════════

def search_via_duckduckgo(keyword, countries=None, max_results=50):
    """通过 duckduckgo_search 库免费搜索。

    需要先 pip install duckduckgo-search
    """
    try:
        from ddgs import DDGS
    except ImportError:
        try:
            from duckduckgo_search import DDGS
        except ImportError:
            raise SearchProviderError(
                'config_missing',
                'ddgs 库未安装,请执行: pip install ddgs'
            )

    query = _build_search_query(keyword, countries)
    region = 'wt-wt'  # 全球
    if countries and len(countries) == 1:
        # DDG region 格式: cn-zh / de-de / us-en
        code = countries[0].lower()
        region_map = {
            'de': 'de-de', 'us': 'us-en', 'gb': 'uk-en',
            'fr': 'fr-fr', 'jp': 'jp-jp', 'cn': 'cn-zh',
            'ru': 'ru-ru', 'br': 'br-pt',
        }
        region = region_map.get(code, 'wt-wt')

    results = []
    last_error = None
    for attempt in range(2):  # 2 次尝试
        try:
            with DDGS() as ddgs:
                hits = list(ddgs.text(
                    query,
                    region=region,
                    max_results=max_results,
                ))
                logger.info(f"[ddg] query={query!r} region={region} 返回 {len(hits)} 条")
                if hits:
                    logger.info(f"[ddg] 第一条样例: {hits[0]}")
                for h in hits:
                    results.append({
                        'title': h.get('title', ''),
                        'url': h.get('href', '') or h.get('url', ''),
                        'snippet': h.get('body', '') or h.get('snippet', ''),
                    })
            return results[:max_results]
        except Exception as e:
            last_error = e
            logger.warning(f"[ddg] 第 {attempt+1} 次失败: {e}")
            time.sleep(3)

    raise SearchProviderError('network_error', f'DuckDuckGo 调用失败: {last_error}')


# ════════════════════════════════════════════════════════════
# 统一入口
# ════════════════════════════════════════════════════════════

class SearchProviderError(Exception):
    """搜索数据源异常,带 error_code 便于前端展示"""
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code
        self.message = message


def execute_search(keyword, countries=None, max_results=50, provider=None):
    """执行搜索的统一入口。

    Args:
        keyword: 搜索关键词,必填
        countries: 国家 ISO 代码列表,可空
        max_results: 结果上限
        provider: 'serper' / 'duckduckgo',默认从环境变量读

    Returns:
        (results, provider_used)
        results: list of {'title','url','snippet'}
        provider_used: 实际使用的数据源名称(便于记录到任务表)

    Raises:
        SearchProviderError
    """
    if not provider:
        provider = os.environ.get('SEARCH_PROVIDER', 'serper').strip().lower()

    if provider == 'serper':
        return search_via_serper(keyword, countries, max_results), 'serper'
    elif provider == 'duckduckgo':
        return search_via_duckduckgo(keyword, countries, max_results), 'duckduckgo'
    else:
        raise SearchProviderError(
            'config_missing',
            f'未知的搜索数据源: {provider},请配置 SEARCH_PROVIDER=serper 或 duckduckgo'
        )

"""
Instagram Engagement Service Handler for Leofame API
Integrated with Parallel Multi-Repo Proxy Fetcher, TTL Cache & Fast Rotation Engine
"""

import re
import time
import random
import asyncio
import threading
import concurrent.futures
from typing import Optional, List, Dict, Any, Tuple
import requests
from bs4 import BeautifulSoup

TARGETS = {
    "likes":       ("Instagram Likes",       "https://leofame.com/free-instagram-likes",       "20"),
    "views":       ("Instagram Views",       "https://leofame.com/free-instagram-views",       "20"),
    "shares":      ("Instagram Shares",      "https://leofame.com/free-instagram-shares",      "20"),
    "saves":       ("Instagram Saves",       "https://leofame.com/free-instagram-saves",       "20"),
    "story_views": ("Instagram Story Views", "https://leofame.com/free-instagram-story-views", None),
}

DEFAULT_TIMEOUT = 10
PROXY_CACHE_TTL = 180  # Reuse verified live proxies for 3 minutes
IP_PORT_RE = re.compile(r"^\d{1,3}(?:\.\d{1,3}){3}:\d{1,5}$")

# Text proxy sources (via jsDelivr CDN mirror of GitHub repos + ProxyScrape)
PROXY_TXT_SOURCES = [
    ("proxifly_https", "https://cdn.jsdelivr.net/gh/proxifly/free-proxy-list@main/proxies/protocols/https/data.txt", 40),
    ("proxifly_http",  "https://cdn.jsdelivr.net/gh/proxifly/free-proxy-list@main/proxies/protocols/http/data.txt",  35),
    ("thespeedx",      "https://cdn.jsdelivr.net/gh/TheSpeedX/PROXY-List@master/http.txt",                          35),
    ("monosans",       "https://cdn.jsdelivr.net/gh/monosans/proxy-list@main/proxies/http.txt",                     35),
    ("proxyscrape",    "https://api.proxyscrape.com/v2/?request=getproxies&protocol=http&timeout=3500&country=all&ssl=yes&anonymity=all", 30),
]

_CACHE_LOCK = threading.Lock()
_PROXY_CACHE: Dict[str, Any] = {"proxies": [], "updated_at": 0.0}


def _fetch_geonode() -> List[str]:
    """Fetch recently checked HTTP/HTTPS proxies from Geonode API."""
    out = []
    try:
        url = (
            "https://proxylist.geonode.com/api/proxy-list"
            "?limit=50&page=1&sort_by=lastChecked&sort_type=desc&protocols=http%2Chttps"
        )
        r = requests.get(url, timeout=3.5)
        if r.status_code == 200:
            for item in r.json().get("data", []):
                ip = item.get("ip")
                port = item.get("port")
                if ip and port:
                    cand = f"{ip}:{port}"
                    if IP_PORT_RE.match(cand):
                        out.append(cand)
    except Exception:
        pass
    return out


def _fetch_txt_source(item: Tuple[str, str, int]) -> List[str]:
    """Fetch and normalize ip:port lines from a text proxy list."""
    _, url, limit = item
    out = []
    try:
        r = requests.get(url, timeout=3.5)
        if r.status_code == 200:
            lines = [ln.strip() for ln in r.text.splitlines() if ln.strip()]
            random.shuffle(lines)
            for ln in lines:
                if "://" in ln:
                    ln = ln.split("://", 1)[1]
                if IP_PORT_RE.match(ln):
                    out.append(ln)
                    if len(out) >= limit:
                        break
    except Exception:
        pass
    return out


def fetch_proxy_candidates() -> List[str]:
    """Fetch candidate proxies in parallel from Geonode, ProxyScrape, Proxifly, TheSpeedX, and Monosans."""
    candidates: List[str] = []
    executor = concurrent.futures.ThreadPoolExecutor(max_workers=len(PROXY_TXT_SOURCES) + 1)
    try:
        futures = [executor.submit(_fetch_geonode)]
        futures.extend(executor.submit(_fetch_txt_source, src) for src in PROXY_TXT_SOURCES)
        try:
            for fut in concurrent.futures.as_completed(futures, timeout=4.5):
                try:
                    candidates.extend(fut.result())
                except Exception:
                    pass
        except concurrent.futures.TimeoutError:
            pass
    finally:
        executor.shutdown(wait=False, cancel_futures=True)

    # Deduplicate while preserving priority order, then cap pool
    unique = list(dict.fromkeys(candidates))
    return unique[:150]


def test_proxy_speed(proxy: str) -> Optional[Tuple[str, float, str]]:
    """Verify HTTPS connectivity and measure latency."""
    t0 = time.time()
    proxies = {"http": f"http://{proxy}", "https": f"http://{proxy}"}
    try:
        r = requests.get("https://api.ipify.org?format=json", proxies=proxies, timeout=(2.0, 2.5))
        if r.status_code == 200:
            latency = round(time.time() - t0, 2)
            exit_ip = r.json().get("ip", proxy.split(":")[0])
            return (proxy, latency, exit_ip)
    except Exception:
        pass
    return None


def invalidate_proxy(proxy: str) -> None:
    """Remove a non-working proxy from the cache."""
    with _CACHE_LOCK:
        if proxy in _PROXY_CACHE["proxies"]:
            _PROXY_CACHE["proxies"] = [p for p in _PROXY_CACHE["proxies"] if p != proxy]


def get_top_proxies(count: int = 3, force_refresh: bool = False) -> List[str]:
    """Return fastest verified HTTPS proxies, using a 3-minute cache for instant speed."""
    now = time.time()
    with _CACHE_LOCK:
        if (
            not force_refresh
            and _PROXY_CACHE["proxies"]
            and (now - _PROXY_CACHE["updated_at"]) < PROXY_CACHE_TTL
        ):
            return _PROXY_CACHE["proxies"][:count]

    candidates = fetch_proxy_candidates()
    if not candidates:
        return []

    target_pool = max(count * 2, 6)
    live_results: List[Tuple[str, float, str]] = []
    executor = concurrent.futures.ThreadPoolExecutor(max_workers=80)
    try:
        futures = [executor.submit(test_proxy_speed, p) for p in candidates]
        try:
            for fut in concurrent.futures.as_completed(futures, timeout=4.5):
                try:
                    res = fut.result()
                    if res:
                        live_results.append(res)
                        if len(live_results) >= target_pool:
                            break
                except Exception:
                    pass
        except concurrent.futures.TimeoutError:
            pass
    finally:
        executor.shutdown(wait=False, cancel_futures=True)

    live_results.sort(key=lambda x: x[1])
    sorted_proxies = [p for p, _, _ in live_results]

    if sorted_proxies:
        with _CACHE_LOCK:
            _PROXY_CACHE["proxies"] = sorted_proxies[:10]
            _PROXY_CACHE["updated_at"] = time.time()

    return sorted_proxies[:count]


def submit_order_raw(
    target_url: str,
    post_link: str,
    quantity: Optional[str] = "20",
    proxy: Optional[str] = None,
) -> Dict[str, Any]:
    proxies = {"http": f"http://{proxy}", "https": f"http://{proxy}"} if proxy else None
    session = requests.Session()
    session.headers.update({
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Referer": target_url,
    })

    try:
        resp = session.get(target_url, proxies=proxies, timeout=DEFAULT_TIMEOUT)
    except Exception as e:
        if proxy:
            invalidate_proxy(proxy)
        return {"status": "connection_error", "detail": f"Connection failed: {str(e)[:50]}"}

    if resp.status_code != 200:
        return {"status": "http_error", "detail": f"Server status {resp.status_code}"}

    soup = BeautifulSoup(resp.text, "html.parser")
    form = soup.find("form", id="free-form")
    if not form:
        return {"status": "no_form", "detail": "Service form currently unavailable"}

    token_el = form.find("input", {"name": "token"})
    token = token_el.get("value", "") if token_el else ""

    payload = {
        "token": token,
        "timezone_offset": "Asia/Calcutta",
        "timezone_offset_2": "1234",
        "free_link": post_link,
    }
    if quantity:
        payload["quantity"] = str(quantity)

    api_url = f"{target_url}?api=1"
    try:
        post_resp = session.post(api_url, data=payload, proxies=proxies, timeout=DEFAULT_TIMEOUT)
    except Exception as e:
        if proxy:
            invalidate_proxy(proxy)
        return {"status": "submission_error", "detail": f"POST failed: {str(e)[:50]}"}

    try:
        data = post_resp.json()
        if "success" in data:
            return {"status": "success", "detail": str(data["success"])}
        elif "error" in data:
            err = str(data["error"])
            if "wait" in err.lower() or "limit" in err.lower() or "already" in err.lower():
                return {"status": "cooldown", "detail": err}
            return {"status": "error", "detail": err}
        return {"status": "unknown", "detail": str(data)[:60]}
    except Exception:
        text = post_resp.text.lower()
        if "success" in text:
            return {"status": "success", "detail": "Success"}
        elif "wait" in text or "limit" in text:
            return {"status": "cooldown", "detail": "Cooldown detected"}
        return {"status": "error", "detail": f"Unexpected response ({post_resp.status_code})"}


def execute_service_sync(service_key: str, post_link: str, is_premium: bool = False) -> Dict[str, Any]:
    """Execute order with direct-first or fast proxy rotation based on user tier."""
    if service_key not in TARGETS:
        return {"status": "error", "detail": "Invalid service key", "service_name": service_key}

    service_name, target_url, quantity = TARGETS[service_key]

    if not is_premium:
        res = submit_order_raw(target_url, post_link, quantity=quantity, proxy=None)
        if res["status"] == "success":
            return {"status": "success", "detail": res["detail"], "service_name": service_name, "quantity": quantity or "1"}
        proxies = get_top_proxies(count=3)
        for p in proxies:
            res_p = submit_order_raw(target_url, post_link, quantity=quantity, proxy=p)
            if res_p["status"] == "success":
                return {"status": "success", "detail": res_p["detail"], "service_name": service_name, "quantity": quantity or "1", "proxy_used": p}
        return {"status": res["status"], "detail": res["detail"], "service_name": service_name}
    else:
        proxies = get_top_proxies(count=4)
        for p in proxies:
            res_p = submit_order_raw(target_url, post_link, quantity=quantity, proxy=p)
            if res_p["status"] == "success":
                return {"status": "success", "detail": res_p["detail"], "service_name": service_name, "quantity": quantity or "1", "proxy_used": p}
        res_d = submit_order_raw(target_url, post_link, quantity=quantity, proxy=None)
        return {"status": res_d["status"], "detail": res_d["detail"], "service_name": service_name, "quantity": quantity or "1"}


async def execute_service_async(service_key: str, post_link: str, is_premium: bool = False) -> Dict[str, Any]:
    """Non-blocking async runner using thread pool."""
    return await asyncio.to_thread(execute_service_sync, service_key, post_link, is_premium)

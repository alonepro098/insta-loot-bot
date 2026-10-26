"""
Instagram Engagement Service Handler for Leofame API
Integrated with High-Speed Proxy Rotation Engine
"""

import time
import random
import asyncio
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

DEFAULT_TIMEOUT = 12


def fetch_proxy_candidates() -> List[str]:
    """Fetch candidate proxies from 3 high-uptime sources."""
    candidates = []

    # Source 1: Geonode Live Checked API
    try:
        url = "https://proxylist.geonode.com/api/proxy-list?limit=50&page=1&sort_by=lastChecked&sort_type=desc&protocols=http%2Chttps"
        r = requests.get(url, timeout=4)
        if r.status_code == 200:
            for item in r.json().get("data", []):
                ip = item.get("ip")
                port = item.get("port")
                if ip and port:
                    candidates.append(f"{ip}:{port}")
    except Exception:
        pass

    # Source 2: ProxyScrape SSL API
    try:
        url = "https://api.proxyscrape.com/v2/?request=getproxies&protocol=http&timeout=3500&country=all&ssl=yes&anonymity=all"
        r = requests.get(url, timeout=4)
        if r.status_code == 200:
            lines = [l.strip() for l in r.text.splitlines() if ":" in l.strip()]
            candidates.extend(lines[:35])
    except Exception:
        pass

    # Source 3: OpenProxyList HTTPS
    try:
        url = "https://raw.githubusercontent.com/roosterkid/openproxylist/main/HTTPS_RAW.txt"
        r = requests.get(url, timeout=4)
        if r.status_code == 200:
            lines = [l.strip() for l in r.text.splitlines() if ":" in l.strip()]
            candidates.extend(lines[:35])
    except Exception:
        pass

    return list(dict.fromkeys(candidates))[:80]


def test_proxy_speed(proxy: str) -> Optional[Tuple[str, float, str]]:
    t0 = time.time()
    proxies = {"http": f"http://{proxy}", "https": f"http://{proxy}"}
    try:
        r = requests.get("https://api.ipify.org?format=json", proxies=proxies, timeout=3.5)
        if r.status_code == 200:
            latency = round(time.time() - t0, 2)
            exit_ip = r.json().get("ip", proxy.split(":")[0])
            return (proxy, latency, exit_ip)
    except Exception:
        pass
    return None


def get_top_proxies(count: int = 3) -> List[str]:
    candidates = fetch_proxy_candidates()
    if not candidates:
        return []

    live_results = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=40) as executor:
        futures = {executor.submit(test_proxy_speed, p): p for p in candidates}
        for fut in concurrent.futures.as_completed(futures):
            res = fut.result()
            if res:
                live_results.append(res)
                if len(live_results) >= count * 2:
                    break

    live_results.sort(key=lambda x: x[1])
    return [p for p, _, _ in live_results[:count]]


def submit_order_raw(target_url: str, post_link: str, quantity: Optional[str] = "20", proxy: Optional[str] = None) -> Dict[str, Any]:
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
    """Execute order with direct-first or proxy mode based on user tier."""
    if service_key not in TARGETS:
        return {"status": "error", "detail": "Invalid service key", "service_name": service_key}

    service_name, target_url, quantity = TARGETS[service_key]

    # For Free users: attempt direct first (if fail, try proxy)
    # For Premium users: prioritize fast proxy pool immediately
    if not is_premium:
        res = submit_order_raw(target_url, post_link, quantity=quantity, proxy=None)
        if res["status"] == "success":
            return {"status": "success", "detail": res["detail"], "service_name": service_name, "quantity": quantity or "1"}
        # If direct failed or cooldown, try rotating proxy
        proxies = get_top_proxies(count=2)
        for p in proxies:
            res_p = submit_order_raw(target_url, post_link, quantity=quantity, proxy=p)
            if res_p["status"] == "success":
                return {"status": "success", "detail": res_p["detail"], "service_name": service_name, "quantity": quantity or "1", "proxy_used": p}
        return {"status": res["status"], "detail": res["detail"], "service_name": service_name}
    else:
        # Premium: Multi-proxy rotation for guaranteed hit
        proxies = get_top_proxies(count=4)
        for p in proxies:
            res_p = submit_order_raw(target_url, post_link, quantity=quantity, proxy=p)
            if res_p["status"] == "success":
                return {"status": "success", "detail": res_p["detail"], "service_name": service_name, "quantity": quantity or "1", "proxy_used": p}
        # Fallback to direct
        res_d = submit_order_raw(target_url, post_link, quantity=quantity, proxy=None)
        return {"status": res_d["status"], "detail": res_d["detail"], "service_name": service_name, "quantity": quantity or "1"}


async def execute_service_async(service_key: str, post_link: str, is_premium: bool = False) -> Dict[str, Any]:
    """Non-blocking async runner using thread pool."""
    return await asyncio.to_thread(execute_service_sync, service_key, post_link, is_premium)

#!/usr/bin/env python3
"""
======================================================
               INSTA LOOT - by AYUSH
   Automated Instagram Engagement Tool for Leofame
======================================================
"""

import os
import re
import sys
import time
import random
import argparse
import concurrent.futures
from typing import Optional, List, Dict, Any, Tuple

# Enable UTF-8 and ANSI colors on Windows console
if sys.platform == "win32":
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass
    os.system("")

try:
    import requests
    from bs4 import BeautifulSoup
except ImportError:
    print("[!] Missing required packages. Installing requests and beautifulsoup4...")
    os.system(f'"{sys.executable}" -m pip install requests beautifulsoup4')
    import requests
    from bs4 import BeautifulSoup


# ---------- ANSI Colors ----------
class C:
    R = "\033[91m"
    G = "\033[92m"
    Y = "\033[93m"
    B = "\033[94m"
    M = "\033[95m"
    C = "\033[96m"
    W = "\033[97m"
    D = "\033[90m"
    BOLD = "\033[1m"
    RST = "\033[0m"


BANNER = (
    f"{C.R}{C.BOLD}"
    r"""
  ___ _   _ ____ _____  _       _      ___   ___ _____ 
 |_ _| \ | / ___|_   _|/ \     | |    / _ \ / _ \_   _|
  | ||  \| \___ \ | | / _ \    | |   | | | | | | || |  
  | || |\  |___) || |/ ___ \   | |___| |_| | |_| || |  
 |___|_| \_|____/ |_/_/   \_\  |_____|\___/ \___/ |_|  
"""
    f"{C.RST}{C.C}                          by AYUSH{C.RST}\n"
    f"{C.D}------------------------------------------------------------{C.RST}\n"
)

TARGETS = {
    "1": ("insta likes",       "https://leofame.com/free-instagram-likes",       "20"),
    "2": ("insta views",       "https://leofame.com/free-instagram-views",       "20"),
    "3": ("insta shares",      "https://leofame.com/free-instagram-shares",      "20"),
    "4": ("insta saves",       "https://leofame.com/free-instagram-saves",       "20"),
    "5": ("insta story views", "https://leofame.com/free-instagram-story-views", None),
}

DEFAULT_TIMEOUT = 12


def slow_print(text: str, delay: float = 0.02):
    for ch in text:
        sys.stdout.write(ch)
        sys.stdout.flush()
        time.sleep(delay)
    print()


def loading_dots(seconds: int = 1):
    for i in range(seconds * 2):
        sys.stdout.write(f"\r{C.Y}   {'.' * (i % 4)}{C.RST}   ")
        sys.stdout.flush()
        time.sleep(0.3)
    sys.stdout.write("\r" + " " * 20 + "\r")


def get_my_ip() -> str:
    """Fetch current direct external IP."""
    try:
        r = requests.get("https://api.ipify.org?format=json", timeout=3.5)
        return r.json().get("ip", "Unknown")
    except Exception:
        return "Unknown"


IP_PORT_RE = re.compile(r"^\d{1,3}(?:\.\d{1,3}){3}:\d{1,5}$")

PROXY_TXT_SOURCES = [
    ("Proxifly HTTPS", "https://cdn.jsdelivr.net/gh/proxifly/free-proxy-list@main/proxies/protocols/https/data.txt", 40),
    ("Proxifly HTTP",  "https://cdn.jsdelivr.net/gh/proxifly/free-proxy-list@main/proxies/protocols/http/data.txt",  35),
    ("TheSpeedX",      "https://cdn.jsdelivr.net/gh/TheSpeedX/PROXY-List@master/http.txt",                          35),
    ("Monosans",       "https://cdn.jsdelivr.net/gh/monosans/proxy-list@main/proxies/http.txt",                     35),
    ("ProxyScrape",    "https://api.proxyscrape.com/v2/?request=getproxies&protocol=http&timeout=3500&country=all&ssl=yes&anonymity=all", 30),
]


def _fetch_geonode_source() -> Tuple[str, List[str]]:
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
    return ("Geonode API", out)


def _fetch_txt_source(item: Tuple[str, str, int]) -> Tuple[str, List[str]]:
    name, url, limit = item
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
    return (name, out)


def fetch_proxy_candidates() -> List[str]:
    """Fetch candidate proxies in parallel from Geonode, Proxifly, TheSpeedX, Monosans, and ProxyScrape."""
    print(f"{C.C}[*] Fetching proxies in parallel from top repos & APIs...{C.RST}")
    candidates = []
    executor = concurrent.futures.ThreadPoolExecutor(max_workers=len(PROXY_TXT_SOURCES) + 1)
    try:
        futures = [executor.submit(_fetch_geonode_source)]
        futures.extend(executor.submit(_fetch_txt_source, src) for src in PROXY_TXT_SOURCES)
        try:
            for fut in concurrent.futures.as_completed(futures, timeout=4.5):
                try:
                    name, items = fut.result()
                    if items:
                        candidates.extend(items)
                        print(f"{C.D}  [+] {name}: loaded {len(items)} proxies{C.RST}")
                except Exception:
                    pass
        except concurrent.futures.TimeoutError:
            pass
    finally:
        executor.shutdown(wait=False, cancel_futures=True)

    return list(dict.fromkeys(candidates))[:150]


def test_proxy_speed(proxy: str) -> Optional[Tuple[str, float, str]]:
    """Test proxy hit against real HTTPS endpoint within 2.5s and return reported exit IP."""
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


def get_top_3_proxies(real_ip: str) -> List[Tuple[str, str]]:
    """Test candidate proxies concurrently and return the TOP 3 fastest live proxies with exit IPs."""
    candidates = fetch_proxy_candidates()
    if not candidates:
        print(f"{C.R}[!] Could not fetch proxy candidates from web sources.{C.RST}")
        return []

    print(f"{C.Y}[*] Testing {len(candidates)} proxies concurrently (takes ~3-4s)...{C.RST}")
    live_results = []

    executor = concurrent.futures.ThreadPoolExecutor(max_workers=80)
    try:
        futures = [executor.submit(test_proxy_speed, p) for p in candidates]
        try:
            for fut in concurrent.futures.as_completed(futures, timeout=4.5):
                try:
                    res = fut.result()
                    if res:
                        live_results.append(res)
                        if len(live_results) >= 6:
                            break
                except Exception:
                    pass
        except concurrent.futures.TimeoutError:
            pass
    finally:
        executor.shutdown(wait=False, cancel_futures=True)

    if not live_results:
        print(f"{C.Y}[!] No fast responsive proxies found in this batch.{C.RST}")
        return []

    # Sort by response time (fastest first)
    live_results.sort(key=lambda x: x[1])
    top_3 = live_results[:3]

    print(f"\n{C.G}{C.BOLD}[OK] FOUND TOP {len(top_3)} LIVE WORKING PROXIES:{C.RST}")
    verified_proxies = []
    for idx, (p, latency, exit_ip) in enumerate(top_3, 1):
        ip_status = f"{C.G}(Real IP Changed -> {exit_ip}){C.RST}" if exit_ip != real_ip else f"{C.Y}(Direct Match){C.RST}"
        print(f"{C.G}  Rank #{idx}: {p} | Speed: {latency}s | {ip_status}")
        verified_proxies.append((p, exit_ip))
    print()

    return verified_proxies


def submit_order_direct(target_url: str, post_link: str, quantity: Optional[str] = "20", proxy: Optional[str] = None) -> Dict[str, Any]:
    proxies = {"http": f"http://{proxy}", "https": f"http://{proxy}"} if proxy else None
    session = requests.Session()
    session.headers.update({
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Referer": target_url,
    })

    # Step 1: GET page to obtain CSRF / form token
    try:
        resp = session.get(target_url, proxies=proxies, timeout=DEFAULT_TIMEOUT)
    except Exception as e:
        return {"status": "connection_error", "detail": f"Connection failed: {str(e)[:60]}"}

    if resp.status_code != 200:
        return {"status": "http_error", "detail": f"HTTP status {resp.status_code}"}

    soup = BeautifulSoup(resp.text, "html.parser")
    form = soup.find("form", id="free-form")
    if not form:
        return {"status": "no_form", "detail": "Target form not found on page"}

    token_el = form.find("input", {"name": "token"})
    token = token_el.get("value", "") if token_el else ""

    # Step 2: Build Payload
    payload = {
        "token": token,
        "timezone_offset": "Asia/Calcutta",
        "timezone_offset_2": "1234",
        "free_link": post_link,
    }
    if quantity:
        payload["quantity"] = str(quantity)

    # Step 3: Direct API Submission (bypasses fake 50s countdown)
    api_url = f"{target_url}?api=1"
    try:
        post_resp = session.post(api_url, data=payload, proxies=proxies, timeout=DEFAULT_TIMEOUT)
    except Exception as e:
        return {"status": "submission_error", "detail": f"POST failed: {str(e)[:60]}"}

    try:
        data = post_resp.json()
        if "success" in data:
            return {"status": "success", "detail": str(data["success"])}
        elif "error" in data:
            err = str(data["error"])
            if "wait" in err.lower() or "limit" in err.lower() or "already" in err.lower():
                return {"status": "cooldown", "detail": err}
            return {"status": "error", "detail": err}
        return {"status": "unknown", "detail": str(data)[:80]}
    except Exception:
        text = post_resp.text.lower()
        if "success" in text:
            return {"status": "success", "detail": "Success"}
        elif "wait" in text or "limit" in text:
            return {"status": "cooldown", "detail": "Cooldown detected in response"}
        return {"status": "error", "detail": f"Unexpected response (HTTP {post_resp.status_code})"}


def run_service(choice: str, post_link: str, force_proxy: bool = False):
    if choice not in TARGETS:
        print(f"{C.R}Invalid option: {choice}. Valid options: 1-5{C.RST}")
        return False

    real_ip = get_my_ip()
    print(f"{C.D}[*] Your Current Public IP: {C.W}{real_ip}{C.RST}")

    service_name, target_url, quantity = TARGETS[choice]
    print(f"{C.C}Target Service : {C.BOLD}{service_name.upper()}{C.RST}")
    print(f"{C.C}Instagram Link : {C.W}{post_link}{C.RST}")

    print()
    slow_print(f"{C.Y}[*] Connecting to Leofame{C.RST}...", 0.02)
    loading_dots(1)
    slow_print(f"{C.G}[+] Connected successfully{C.RST}\n", 0.02)

    # Try fast direct connection first (if not forced to proxy)
    if not force_proxy:
        print(f"{C.D}[*] Mode: Fast Direct (IP: {real_ip})...{C.RST}")
        res = submit_order_direct(target_url, post_link, quantity=quantity, proxy=None)
        if res["status"] == "success":
            print(f"{C.G}{C.BOLD}[SUCCESS] Order submitted directly! Response: {res['detail']}{C.RST}")
            print_conclusion(service_name, True)
            return True
        elif res["status"] == "cooldown":
            print(f"{C.Y}[!] Direct IP limit detected: {res['detail']}{C.RST}")
            print(f"{C.Y}[*] Activating Proxy Rotation to change IP and bypass limit...{C.RST}\n")
        else:
            print(f"{C.Y}[!] Direct attempt returned: {res['status']} ({res['detail']}){C.RST}")
            print(f"{C.Y}[*] Activating Proxy Rotation to change IP and bypass limit...{C.RST}\n")
    else:
        print(f"{C.Y}[*] Proxy Mode enabled: Skipping direct attempt to use fresh IP...{C.RST}\n")

    # Fetch from 3 web sources and select TOP 3
    top_proxies = get_top_3_proxies(real_ip)
    if not top_proxies:
        print(f"{C.R}[!] No live proxies could be verified right now.{C.RST}")
        print_conclusion(service_name, False)
        return False

    # Attempt submission with Top 3 Proxies
    for rank, (proxy, exit_ip) in enumerate(top_proxies, 1):
        print(f"{C.C}[Hit #{rank}/{len(top_proxies)}] Submitting via Proxy {proxy} (Server sees IP: {exit_ip})...{C.RST}")
        res = submit_order_direct(target_url, post_link, quantity=quantity, proxy=proxy)

        if res["status"] == "success":
            print(f"{C.G}{C.BOLD}[SUCCESS] Order submitted successfully via {exit_ip}! Detail: {res['detail']}{C.RST}")
            print_conclusion(service_name, True)
            return True
        elif res["status"] == "cooldown":
            print(f"{C.Y}  -> Cooldown message from server: {res['detail']}{C.RST}")
        else:
            print(f"{C.D}  -> {res['status']}: {res['detail']}{C.RST}")

        time.sleep(1)

    print_conclusion(service_name, False)
    return False


def print_conclusion(service_name: str, success: bool):
    print()
    print(f"{C.D}------------------------------------------------------------{C.RST}")
    if success:
        print(f"{C.G}{C.BOLD}{service_name.upper()} ORDER COMPLETED!{C.RST}")
        print(f"{C.W}Please wait a few minutes for Instagram to update engagement.{C.RST}")
    else:
        print(f"{C.Y}{service_name.upper()} ATTEMPT FINISHED{C.RST}")
        print(f"{C.W}The free trial might be cooldown-limited for this link or IP.{C.RST}")
        print(f"{C.D}Tip: Try a different post link or wait for the 24-hour reset.{C.RST}")
    print(f"{C.D}------------------------------------------------------------{C.RST}")


def main():
    parser = argparse.ArgumentParser(description="Insta Loot by Ayush - Fast Leofame Engagement Tool")
    parser.add_argument("--service", "-s", choices=["1", "2", "3", "4", "5"], help="Service number (1: Likes, 2: Views, 3: Shares, 4: Saves, 5: Story Views)")
    parser.add_argument("--link", "-l", help="Instagram post or reel URL")
    parser.add_argument("--proxy", action="store_true", help="Force using top 3 proxies instead of direct attempt first")
    args = parser.parse_args()

    # CLI Non-interactive mode (for background tasks or automation)
    if args.service and args.link:
        print(BANNER)
        run_service(args.service, args.link.strip(), force_proxy=args.proxy)
        return

    # Interactive Menu Mode
    os.system("cls" if os.name == "nt" else "clear")
    print(BANNER)

    slow_print(f"{C.W}welcome to insta loot by AYUSH{C.RST}\n", 0.02)
    print(f"{C.D}------------------------------------------------------------{C.RST}")
    print(f"{C.G}1.{C.RST} insta likes")
    print(f"{C.G}2.{C.RST} insta views")
    print(f"{C.G}3.{C.RST} insta shares")
    print(f"{C.G}4.{C.RST} insta saves")
    print(f"{C.G}5.{C.RST} insta story views")
    print(f"{C.D}------------------------------------------------------------{C.RST}")

    choice = input(f"\n{C.Y}choose and send 1,2,3,4,5 : {C.RST}").strip()
    if choice not in TARGETS:
        print(f"{C.R}invalid option. run again.{C.RST}")
        return

    post_link = input(f"\n{C.Y}send post link : {C.RST}").strip()
    if not post_link:
        print(f"{C.R}no link provided.{C.RST}")
        return

    mode_choice = input(f"\n{C.Y}use proxy to change IP? (y/n, default=n) : {C.RST}").strip().lower()
    force_proxy = mode_choice in ["y", "yes", "1"]

    run_service(choice, post_link, force_proxy=force_proxy)


if __name__ == "__main__":
    main()

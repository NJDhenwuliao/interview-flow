"""Isolated acquisition subprocess. No database, session or model credentials.

stdin contains one validated task; stdout contains only bounded structured output.
The parent owns the temporary directory and validates all returned artifact names.
"""
import json
import os
from pathlib import Path
import sys
import time

from backend.core.errors import ApiError
from backend.modules.link_imports.network import egress_proxy, SafeHTTP
from backend.modules.link_imports.parsers import parse_post
from backend.modules.link_imports.urls import identify, checked_url
from backend.modules.link_imports.browser_health import PageHealth, access_denied_visible


def handle_request(route, platform: str, main_frame) -> None:
    """Allow approved page dependencies, including album audio and video.

    A media request does not establish the post's content type. The platform
    parser decides that; the shared proxy still pins public IPs on every socket.
    """
    try:
        request = route.request
        navigation = request.is_navigation_request() and request.frame == main_frame
        checked_url(request.url, platform, media=not navigation)
    except Exception:
        route.abort()
        return
    route.continue_()


def acquire(task: dict) -> dict:
    from playwright.sync_api import sync_playwright
    link = identify(task['url'])
    profile = Path(task['profile']); profile.mkdir(parents=True,exist_ok=True)
    if os.name == 'nt':
        import subprocess
        import getpass
        # Profiles contain login state; restrict inheritance before launching.
        acl = subprocess.run(['icacls',str(profile),'/inheritance:r','/grant:r',f'{getpass.getuser()}:(OI)(CI)F'],
                             capture_output=True, timeout=10)
        if acl.returncode: raise ApiError(503,'LINK_PROFILE_PERMISSIONS','无法保护浏览器登录目录，请检查本机目录权限')
    else: profile.chmod(0o700)
    with egress_proxy(link.platform) as proxy:
        http = SafeHTTP(link.platform,proxy['url'])
        context = None
        try:
            # Public text/embedded data can avoid starting Chromium entirely.
            try:
                if task['interactive']:
                    raise ApiError(409,'LINK_NEEDS_LOGIN','Open the dedicated browser requested by the owner')
                raw, final_url = http.get(link.fetch_url,limit=6*1024**2)
                parsed = parse_post(raw.decode('utf-8',errors='replace'),final_url)
            except Exception as exc:
                if isinstance(exc,ApiError) and exc.code in ('LINK_VIDEO_PHASE_TWO','LINK_TEXT_LIMIT','LINK_IMAGE_LIMIT','LINK_UNAVAILABLE','LINK_RATE_LIMITED'):
                    raise
                with sync_playwright() as pw:
                    browser_proxy = {k:v for k,v in proxy.items() if k != 'url'}
                    # Use the installed Windows browser without its personal
                    # profile. Bundled CFT can fail with SxS error 14001 on some
                    # Windows installations even when download succeeded.
                    edge = Path(os.environ.get('PROGRAMFILES(X86)', 'C:/Program Files (x86)'))/'Microsoft/Edge/Application/msedge.exe'
                    options = {'channel':'msedge'} if os.name == 'nt' and edge.is_file() else {}
                    context = pw.chromium.launch_persistent_context(str(profile), headless=not task['interactive'],
                        proxy=browser_proxy, accept_downloads=False, service_workers='block', chromium_sandbox=True,
                        args=['--proxy-bypass-list=<-loopback>', '--disable-quic',
                              '--force-webrtc-ip-handling-policy=disable_non_proxied_udp', '--disable-background-networking'], **options)
                    page = context.pages[0] if context.pages else context.new_page()
                    page.set_default_timeout(10000)
                    health = PageHealth(link.platform)
                    context.on('requestfailed', health.failure)
                    context.on('response', health.response)
                    response_states = []
                    def observe(response):
                        # Read only JSON fetched by this normally-rendered post;
                        # never construct/sign private API calls or scrape feeds.
                        from urllib.parse import urlsplit
                        path = urlsplit(response.url).path
                        if not any(x in path for x in ('/aweme/detail','/aweme/post','/note/detail','/feed')): return
                        if response.request.resource_type not in ('xhr','fetch') or response.status != 200: return
                        if len(response_states) >= 4: return
                        try:
                            checked_url(response.url,link.platform,media=True)
                            length = int(response.headers.get('content-length','0'))
                            if not 0 < length <= 2*1024**2: return
                            raw = response.body()
                            if len(raw) <= 2*1024**2: response_states.append(json.loads(raw))
                        except Exception: pass
                    page.on('response',observe)
                    def guard(route):
                        handle_request(route, link.platform, page.main_frame)
                    context.route('**/*',guard)
                    try: page.goto(link.fetch_url,wait_until='domcontentloaded',timeout=30000)
                    except Exception:
                        # A broken initial connection is not an authentication
                        # requirement. A document that did render may still work
                        # after a navigation timeout, so only fail blank contexts.
                        if page.url in ('about:blank','chrome-error://chromewebdata/'):
                            raise ApiError(502,'LINK_PAGE_LOAD_FAILED','平台页面未能加载，请检查连接后重试') from None
                    deadline = time.monotonic() + (150 if task['interactive'] else 8)
                    parsed = None
                    while time.monotonic() < deadline:
                        if page.is_closed(): break
                        try:
                            if access_denied_visible(page):
                                raise ApiError(403,'LINK_PLATFORM_DENIED','平台已明确阻止本次访问，请改用有权使用的原文或截图录入')
                            checked_url(page.url,link.platform)
                            parsed = parse_post(page.content(),page.url,response_states)
                            break
                        except ApiError as error:
                            if error.code != 'LINK_NEEDS_LOGIN' and error.code != 'LINK_NOT_A_POST': raise
                        except Exception: pass
                        page.wait_for_timeout(1500)
                    if parsed is None:
                        code = health.error_code()
                        raise ApiError(409,code,'页面必要资源未加载，请重试获取' if code == 'LINK_PAGE_LOAD_FAILED'
                                       else '请在专用浏览器登录并打开原帖，然后继续获取')
                    # Download authenticated media while the context is alive.
                    download(parsed,http,task,context)
                    context.close(); context = None
                    return parsed
            download(parsed,http,task,None)
            return parsed
        finally:
            if context:
                try: context.close()
                except Exception: pass
            http.close()


def download(parsed: dict, http: SafeHTTP, task: dict, context):
    from backend.infrastructure.storage.images import MAX_IMAGE_BYTES
    total = 0; count = 0
    for ordinal,url in enumerate(parsed.pop('images')):
        headers = {'Referer':parsed['canonical_url']}
        if context:
            cookies = context.cookies([url])
            # context.cookies scopes cookies to this URL, never another platform.
            if cookies: headers['Cookie']='; '.join(f"{c['name']}={c['value']}" for c in cookies)
        raw,_ = http.get(url,limit=MAX_IMAGE_BYTES,media=True,headers=headers)
        total += len(raw)
        if total > 50*1024**2: raise ApiError(413,'LINK_SIZE_LIMIT','图集超过50 MiB，请选择图片手工录入')
        Path(task['output'],f'{ordinal}.image').write_bytes(raw)
        count += 1
    parsed['image_count'] = count


def main():
    try:
        task = json.loads(sys.stdin.buffer.readline(20000))
        result = acquire(task)
        print(json.dumps({'result':result},ensure_ascii=True))
    except ImportError:
        print(json.dumps({'error':'LINK_BROWSER_NOT_INSTALLED'}))
    except ApiError as error:
        print(json.dumps({'error':error.code}))
    except Exception as error:
        # External exceptions may contain cookies/URLs; never serialize them.
        import traceback
        frames = traceback.extract_tb(error.__traceback__)
        local = [f for f in frames if Path(f.filename).parent.name == 'link_imports']
        print(json.dumps({'error':'LINK_NETWORK_FAILED','diagnostic':{
            'type':type(error).__name__,'stage':local[-1].name if local else 'browser',
            'line':local[-1].lineno if local else 0}}))


if __name__ == '__main__': main()

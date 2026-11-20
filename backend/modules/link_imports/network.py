"""Credential-free acquisition egress: hostname allowlist and pinned public TCP.

Chromium and HTTPX both use this authenticated CONNECT proxy. DNS is resolved by
the proxy, validated in full, then a numeric address is used for the socket.
"""
import base64
import ipaddress
import secrets
import select
import socket
import threading
import time
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit

import httpx
from backend.core.errors import ApiError
from backend.modules.link_imports.urls import EGRESS_HOSTS, checked_url, host_in


def public_addresses(host: str, port: int = 443) -> list[str]:
    try:
        addresses = {ipaddress.ip_address(x[4][0]) for x in socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)}
    except (OSError, ValueError):
        raise ApiError(422, 'LINK_NETWORK_FAILED', '平台地址暂时无法解析，请稍后重试') from None
    if not addresses or any(not a.is_global or getattr(a, 'ipv4_mapped', None) for a in addresses):
        raise ApiError(422, 'LINK_UNSAFE_ADDRESS', '已阻止访问非公网地址')
    return [str(a) for a in sorted(addresses, key=lambda a: (a.version, int(a)))]


@contextmanager
def egress_proxy(platform: str):
    password = secrets.token_urlsafe(24)
    auth = 'Basic ' + base64.b64encode(f'import:{password}'.encode()).decode()
    slots = threading.BoundedSemaphore(48)

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_): pass
        def do_CONNECT(self):
            if not secrets.compare_digest(self.headers.get('Proxy-Authorization', ''), auth):
                self.send_response(407); self.send_header('Proxy-Authenticate', 'Basic realm="import"'); self.end_headers(); return
            if not slots.acquire(blocking=False): self.send_error(503); return
            remote = None
            try:
                target = urlsplit('//' + self.path)
                host = (target.hostname or '').lower()
                if target.port != 443 or not host_in(host, EGRESS_HOSTS[platform]):
                    self.send_error(403); return
                addresses = public_addresses(host)
                for address in addresses:
                    try: remote = socket.create_connection((address, 443), timeout=8); break
                    except OSError: continue
                if remote is None: self.send_error(502); return
                self.send_response(200); self.end_headers()
                peers = [self.connection, remote]
                deadline = time.monotonic() + 190
                while time.monotonic() < deadline:
                    ready, _, _ = select.select(peers, [], [], 1)
                    for source in ready:
                        data = source.recv(65536)
                        if not data: return
                        (remote if source is self.connection else self.connection).sendall(data)
            except (OSError, ValueError, ApiError):
                pass
            finally:
                if remote: remote.close()
                slots.release()
        def do_GET(self): self.send_error(403)
        do_POST = do_GET

    server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
    server.daemon_threads = True
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    port = server.server_address[1]
    try:
        yield {'server': f'http://127.0.0.1:{port}', 'username': 'import', 'password': password,
               'url': f'http://import:{password}@127.0.0.1:{port}'}
    finally:
        server.shutdown(); server.server_close(); thread.join(timeout=2)


class SafeHTTP:
    def __init__(self, platform: str, proxy_url: str):
        self.platform = platform
        self.client = httpx.Client(proxy=proxy_url, trust_env=False, timeout=httpx.Timeout(15, connect=10),
                                   follow_redirects=False, headers={'User-Agent': 'Mozilla/5.0 InterviewFlow/1.0', 'Accept-Encoding': 'identity'})

    def get(self, url: str, *, limit: int, media: bool = False, headers: dict | None = None) -> tuple[bytes, str]:
        # Explicit per-hop checks; proxy pins every underlying network connection.
        headers = dict(headers or {})
        for _ in range(6):
            url = checked_url(url, self.platform, media=media)
            with self.client.stream('GET', url, headers=headers or {}) as response:
                if response.status_code in (301, 302, 303, 307, 308):
                    from urllib.parse import urljoin
                    url = urljoin(url, response.headers.get('location', ''))
                    headers.pop('Cookie', None)
                    headers.pop('Authorization', None)
                    continue
                if response.status_code == 429: raise ApiError(429, 'LINK_RATE_LIMITED', '平台限制了访问频率，请稍后再试')
                if response.status_code in (401, 403): raise ApiError(409, 'LINK_NEEDS_LOGIN', '请连接平台或在浏览器中完成验证')
                if response.status_code in (404, 410): raise ApiError(404, 'LINK_UNAVAILABLE', '原帖不存在或已被移除')
                if response.status_code != 200: raise ApiError(502, 'LINK_NETWORK_FAILED', '平台暂未返回可用内容')
                data = bytearray()
                for chunk in response.iter_bytes():
                    data.extend(chunk)
                    if len(data) > limit: raise ApiError(413, 'LINK_SIZE_LIMIT', '素材超过大小限制，请选择图片或手工录入')
                return bytes(data), url
        raise ApiError(422, 'LINK_REDIRECT_LIMIT', '链接跳转过多，请粘贴原帖完整链接')

    def close(self): self.client.close()

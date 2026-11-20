"""Bounded page-load diagnostics. Never retain paths, queries, headers or content."""
from urllib.parse import urlsplit
import re
from backend.modules.link_imports.urls import host_in

# These are essential code/stylesheet origins observed on the Douyin page.
# Analytics failures must not be mistaken for a broken login dialog.
ESSENTIAL_ORIGINS = {
    'douyin': ('douyinstatic.com', 'lf-ucenter-web.yhgfb-cn-static.com',
               'lf-rc1.yhgfb-cn-static.com', 'lf-rc2.yhgfb-cn-static.com'),
}

# Match an explicit platform refusal, not a normal verification/login request.
# Query visible UI nodes only: private post text is not copied to diagnostics.
ACCESS_DENIED_NOTICE = re.compile(
    r'(?:安全风险|账号安全|访问受限)[\s\S]{0,120}(?:已阻止此次访问|已阻止本次访问|禁止访问)'
)


def access_denied_visible(page) -> bool:
    notices = page.get_by_text(ACCESS_DENIED_NOTICE)
    for index in range(min(notices.count(), 8)):
        if notices.nth(index).is_visible():
            return True
    return False


class PageHealth:
    def __init__(self, platform: str):
        self.platform = platform
        self.failed: dict[tuple[str, str], str] = {}

    def failure(self, request) -> None:
        host = urlsplit(request.url).hostname or ''
        kind = request.resource_type
        if kind in ('script', 'stylesheet', 'document') and host_in(host, ESSENTIAL_ORIGINS.get(self.platform, ())):
            if len(self.failed) < 32:
                # Retain a URL hash to match a later successful retry, not a raw
                # signed URL that might accidentally be serialized or logged.
                import hashlib
                self.failed[(host, hashlib.sha256(request.url.encode()).hexdigest())] = kind

    def response(self, response) -> None:
        if response.status < 400:
            import hashlib
            host = urlsplit(response.url).hostname or ''
            self.failed.pop((host, hashlib.sha256(response.url.encode()).hexdigest()), None)
        elif response.request.resource_type in ('script', 'stylesheet', 'document'):
            self.failure(response.request)

    def error_code(self) -> str:
        return 'LINK_PAGE_LOAD_FAILED' if self.failed else 'LINK_NEEDS_LOGIN'

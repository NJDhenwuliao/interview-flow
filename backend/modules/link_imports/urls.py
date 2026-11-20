"""Platform identities are separate from short-lived, signed acquisition URLs."""
import re
from dataclasses import dataclass
from urllib.parse import parse_qs, urlsplit, urlunsplit

from backend.core.errors import ApiError

PAGE_HOSTS = {
    'nowcoder': ('nowcoder.com',),
    'xiaohongshu': ('xiaohongshu.com', 'xhslink.com', 'xhslink.cn'),
    'douyin': ('douyin.com', 'iesdouyin.com'),
}
# Browser/login/CDN destinations; all connections additionally require public DNS.
EGRESS_HOSTS = {
    'nowcoder': ('nowcoder.com', 'nowcoder.net', 'staticfile.org'),
    'xiaohongshu': PAGE_HOSTS['xiaohongshu'] + ('xhscdn.com', 'xiaohongshu.net', 'geetest.com', 'geevisit.com'),
    'douyin': ('douyin.com', 'iesdouyin.com', 'douyinpic.com', 'douyincdn.com', 'douyinvod.com',
               'byteimg.com', 'ibytedtos.com', 'bytedance.com', 'bytednsdoc.com', 'bytedstatic.com',
               'bytegoofy.com', 'bytecdn.cn', 'snssdk.com', 'amemv.com', 'pstatp.com', 'volcengine.com',
               'bytescm.com', 'bytetos.com', 'zijieapi.com', 'byteacctimg.com', 'bytegecko.com',
               # Observed dependencies of the normally rendered Douyin post and
               # its login dialog. Keep login/CDN access separate from post URLs.
               'douyinstatic.com', 'lf-ucenter-web.yhgfb-cn-static.com',
               'lf-rc1.yhgfb-cn-static.com', 'lf-rc2.yhgfb-cn-static.com'),
}


def host_in(host: str, roots: tuple[str, ...]) -> bool:
    return any(host == root or host.endswith('.' + root) for root in roots)


def checked_url(value: str, platform: str | None = None, *, media: bool = False) -> str:
    try:
        p = urlsplit(value)
        host = (p.hostname or '').lower()
        if (p.scheme not in ('http', 'https') or p.username or p.password or p.port not in (None, 80, 443)
                or '\\' in value or len(value) > 4096 or any(ord(c) < 33 for c in value)):
            raise ValueError()
        roots = EGRESS_HOSTS[platform] if media and platform else (
            PAGE_HOSTS[platform] if platform else tuple(h for hs in PAGE_HOSTS.values() for h in hs))
        if not host_in(host, roots):
            raise ValueError()
    except (ValueError, KeyError):
        raise ApiError(422, 'LINK_URL_UNSUPPORTED', '请粘贴牛客、小红书或抖音的单篇帖子链接') from None
    return urlunsplit(('https', host, p.path or '/', p.query, ''))


@dataclass(frozen=True)
class PostLink:
    platform: str
    fetch_url: str
    canonical_url: str
    external_id: str | None


def identify(value: str) -> PostLink:
    url = checked_url(value)
    p = urlsplit(url)
    platform = next(k for k, hs in PAGE_HOSTS.items() if host_in(p.hostname or '', hs))
    external_id = None
    if platform == 'nowcoder':
        feed = re.search(r'/feed/main/detail/([a-fA-F0-9]{32})(?:/|$)',p.path)
        match = re.search(r'/(?:discuss|discussion)/(\d+)(?:/|$)', p.path)
        external_id = feed[1].lower() if feed else (match[1] if match else parse_qs(p.query).get('discussId', [None])[0])
        if external_id and not re.fullmatch(r'(?:\d{1,30}|[a-f0-9]{32})', external_id): external_id = None
        canonical = (f'https://www.nowcoder.com/feed/main/detail/{external_id}' if feed else f'https://www.nowcoder.com/discuss/{external_id}') if external_id else urlunsplit((p.scheme,p.netloc,p.path,'',''))
    elif platform == 'xiaohongshu':
        match = re.search(r'/(?:explore|discovery/item|user/profile/[^/]+)/([a-fA-F0-9]{24})(?:/|$)', p.path)
        external_id = match[1].lower() if match else None
        canonical = f'https://www.xiaohongshu.com/explore/{external_id}' if external_id else urlunsplit((p.scheme,p.netloc,p.path,'',''))
    else:
        match = re.search(r'/(?:video|note|share/video|share/note)/(\d+)(?:/|$)', p.path)
        external_id = match[1] if match else parse_qs(p.query).get('modal_id', [None])[0]
        if external_id and not re.fullmatch(r'\d{1,30}', external_id): external_id = None
        canonical = f'https://www.douyin.com/video/{external_id}' if external_id else urlunsplit((p.scheme,p.netloc,p.path,'',''))
    return PostLink(platform, url, canonical, external_id)


def from_share(value: str) -> PostLink:
    values = re.findall(r'https?://[^\s<>"\u3000]+', value)
    found: dict[str, PostLink] = {}
    for raw in values:
        raw = raw.rstrip('.,;!?。，；！？）)]}》」')
        try:
            item = identify(raw)
            found[item.canonical_url] = item
        except ApiError:
            continue
    if not found:
        raise ApiError(422, 'LINK_URL_UNSUPPORTED', '未找到支持的平台链接，可直接粘贴整段分享文案')
    if len(found) > 1:
        raise ApiError(422, 'LINK_MULTIPLE', '一次导入一篇帖子，请只保留一个链接')
    return next(iter(found.values()))

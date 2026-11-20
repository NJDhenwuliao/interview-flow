"""Parse platform-owned post containers/embedded JSON, never execute page data."""
import json
import re
from dataclasses import dataclass, field
from html.parser import HTMLParser
from urllib.parse import unquote, urljoin

from backend.core.errors import ApiError
from backend.modules.link_imports.urls import identify, checked_url

BARE_LITERAL = re.compile(r'(?:undefined|NaN)(?![\w$])')
PACE_PUSH = re.compile(r'(?:self|window)\.__pace_f\.push\(\s*')


def streamed_states(raw: str):
    """Decode data records embedded by the current Douyin server renderer.

    Only literal JSON arguments are accepted. Never run the surrounding JS,
    reconstruct component references, or treat arbitrary strings as instructions.
    """
    for match in list(PACE_PUSH.finditer(raw))[:32]:
        try:
            payload = json.JSONDecoder().raw_decode(raw[match.end():])[0]
            if (not isinstance(payload,list) or len(payload)!=2 or payload[0]!=1
                    or not isinstance(payload[1],str) or len(payload[1])>6*1024**2):
                continue
            value = payload[1]
            if value.startswith('%7B') or value.startswith('%5B'):
                decoded = json.loads(unquote(value))
                if isinstance(decoded,(dict,list)): yield decoded
                continue
            for record in value.splitlines()[:64]:
                item = re.match(r'^[0-9a-fA-F]+:([\[{].*)$',record)
                if item:
                    decoded=json.loads(item[1])
                    if isinstance(decoded,(dict,list)): yield decoded
        except (ValueError,RecursionError):
            continue


@dataclass
class Node:
    tag: str
    attrs: dict = field(default_factory=dict)
    children: list = field(default_factory=list)

    def text(self) -> str:
        if self.tag in ('script', 'style', 'nav', 'button'): return ''
        value = ''.join(x if isinstance(x, str) else x.text() for x in self.children)
        return value + ('\n' if self.tag in ('p','div','br','li','pre','h1','h2','h3','tr') else '')


class Page(HTMLParser):
    def __init__(self, html: str):
        super().__init__(convert_charrefs=True)
        self.root = Node('root'); self.stack = [self.root]; self.nodes = []
        self.feed(html)
    def handle_starttag(self, tag, attrs):
        n = Node(tag, dict(attrs)); self.stack[-1].children.append(n); self.nodes.append(n)
        if tag not in ('img','br','hr','meta','link','input','source','wbr','area','base','embed'): self.stack.append(n)
    def handle_endtag(self, tag):
        for i in range(len(self.stack)-1, 0, -1):
            if self.stack[i].tag == tag: del self.stack[i:]; break
    def handle_data(self, data): self.stack[-1].children.append(data)


def json_value(raw: str):
    # Platform initial states sometimes contain the JS literal undefined. Only
    # convert bare literals outside quoted strings; never eval or execute JS.
    out = []; i = 0
    while i < len(raw):
        if raw[i] == '"':
            start = i; i += 1
            while i < len(raw):
                if raw[i] == '\\': i += 2; continue
                if raw[i] == '"': i += 1; break
                i += 1
            out.append(raw[start:i]); continue
        match = BARE_LITERAL.match(raw,i) if raw[i] in 'uN' else None
        if match: out.append('null'); i += len(match[0])
        else: out.append(raw[i]); i += 1
    return json.JSONDecoder().raw_decode(''.join(out).lstrip())[0]


def states(page: Page):
    for node in page.nodes:
        if node.tag != 'script': continue
        raw = ''.join(x for x in node.children if isinstance(x,str)).strip()
        if len(raw) > 6 * 1024**2: continue
        try:
            if node.attrs.get('id') == 'RENDER_DATA': yield json.loads(unquote(raw)); continue
            if '__pace_f' in raw:
                yield from streamed_states(raw)
                continue
            match = re.search(r'(?:window\.)?(?:__INITIAL_STATE__|_ROUTER_DATA|__NEXT_DATA__)\s*=\s*', raw)
            if match: yield json_value(raw[match.end():]); continue
            if node.attrs.get('type') in ('application/json','application/ld+json'): yield json.loads(raw)
        except (ValueError, RecursionError): continue


def walk(value, depth=0):
    if depth > 24: return
    if isinstance(value, dict):
        yield value
        for item in value.values(): yield from walk(item, depth+1)
    elif isinstance(value, list):
        for item in value[:1000]: yield from walk(item, depth+1)


def image_url(item: dict) -> str | None:
    if isinstance(item.get('urlDefault'),str): return item['urlDefault']
    for key in ('display_image','origin_image','download_url','displayImage'):
        nested = item.get(key)
        if isinstance(nested,dict):
            result = image_url(nested)
            if result: return result
    for key in ('url_list','urlList'):
        urls = item.get(key)
        if isinstance(urls,list) and urls and isinstance(urls[0],str): return urls[0]
    info = item.get('infoList',[])
    if isinstance(info,list):
        urls = [x.get('url') for x in info if isinstance(x,dict) and x.get('url')]
        if urls: return urls[-1]
    return None


def parse_post(html: str, url: str, response_states: list | None = None) -> dict:
    link = identify(url)
    if not link.external_id: raise ApiError(422, 'LINK_NOT_A_POST', '请打开并分享单篇帖子，暂不支持主页或搜索结果')
    page = Page(html)
    title = next((n.text().strip() for n in page.nodes if n.tag == 'h1'), '')
    body = ''; images = []; video = False; found = False
    for state in [*states(page), *(response_states or [])]:
        for obj in walk(state):
            if link.platform == 'xiaohongshu' and str(obj.get('noteId',obj.get('id',''))) == link.external_id:
                if not ('desc' in obj or 'imageList' in obj): continue
                title = obj.get('title') or title; body = obj.get('desc') or ''
                images = [image_url(x) for x in obj.get('imageList',[]) if isinstance(x,dict)]
                video = obj.get('type') == 'video'; found = True; break
            if link.platform == 'douyin' and str(obj.get('aweme_id',obj.get('awemeId',''))) == link.external_id:
                # A renderer wrapper also has awemeId, but its actual content is
                # under aweme.detail. Keep walking until a real content object.
                if not any(key in obj for key in ('desc','images','image_post_info','imagePostInfo','video')):
                    continue
                body = obj.get('desc') or ''; title = obj.get('preview_title') or body.split('\n')[0] or title
                info = obj.get('image_post_info') or obj.get('imagePostInfo') or {}
                items = obj.get('images') or info.get('images') or []
                expected = obj.get('image_count') or obj.get('imageCount') or info.get('image_count') or info.get('imageCount')
                if (obj.get('aweme_type',obj.get('awemeType')) in (68,150) and not items) or (isinstance(expected,int) and expected>len(items)):
                    raise ApiError(422,'LINK_IMAGES_INCOMPLETE','原帖图集尚未完整加载，请在浏览器打开原帖或补传图片')
                images = [image_url(x) for x in items if isinstance(x,dict)]
                video = not items and bool(obj.get('video')); found = True; break
        # XHS initial map sometimes omits noteId inside the selected note itself.
        if not found and link.platform == 'xiaohongshu' and isinstance(state,dict):
            note = state.get('note',{}).get('noteDetailMap',{}).get(link.external_id,{}).get('note')
            if isinstance(note,dict) and ('desc' in note or 'imageList' in note):
                title = note.get('title') or title; body = note.get('desc') or ''
                images = [image_url(x) for x in note.get('imageList',[]) if isinstance(x,dict)]
                video = note.get('type') == 'video'; found = True
        if found: break
    if link.platform == 'nowcoder':
        markers = ('post-topic-des','discuss-content','post-content','content-text','nc-post-content','feed-main-content','feed-content-text')
        root = next((n for n in page.nodes if n.attrs.get('id') in ('js-nc-pop-image','discuss-content')
                     or any(x in (n.attrs.get('class') or '').split() for x in markers)), None)
        if root:
            body = root.text().strip(); found = bool(body)
            def descend(n):
                yield n
                for child in n.children:
                    if isinstance(child,Node): yield from descend(child)
            for n in descend(root):
                if n.tag == 'img': images.append(n.attrs.get('data-original') or n.attrs.get('data-src') or n.attrs.get('src'))
            video = any(n.tag in ('video','iframe') for n in descend(root))
    if video: raise ApiError(422, 'LINK_VIDEO_PHASE_TWO', '这是视频帖子，视频转录将在第二阶段提供；本轮可录入文字或图文帖')
    if not found:
        visible = page.root.text()
        if any(x in visible for x in ('内容已删除','作品已删除','笔记不存在','内容不存在','该内容无法展示')):
            raise ApiError(404, 'LINK_UNAVAILABLE', '原帖已删除或不可访问')
        raise ApiError(409, 'LINK_NEEDS_LOGIN', '尚未取得完整帖子，请连接平台并在浏览器中打开原帖')
    if not isinstance(body,str) or not isinstance(title,str): raise ApiError(422,'LINK_CONTENT_INVALID','帖子结构暂不支持，请手工录入')
    if len(body) > (5000 if images else 20000):
        raise ApiError(413,'LINK_TEXT_LIMIT','原帖文字超过当前导入上限，请选择必要内容手工录入；未截断正文')
    if len(images) > 10: raise ApiError(413,'LINK_IMAGE_LIMIT','原帖超过10张图片，请选择需要的图片手工录入；未截断图集')
    if any(not x for x in images): raise ApiError(422,'LINK_IMAGES_INCOMPLETE','部分图片地址不可用，请在浏览器完整加载或补传图片')
    ordered = []
    for item in images:
        checked = checked_url(urljoin(url,item),link.platform,media=True)
        # Exact repeated image URLs may be meaningful positions; retain ordering.
        ordered.append(checked)
    if not body.strip() and not ordered: raise ApiError(422,'LINK_CONTENT_EMPTY','未取得正文或图片，请核对原帖')
    return {'title': (title.strip() or '面经链接导入')[:120], 'body': body.strip(),
            'canonical_url':link.canonical_url,'external_id':link.external_id,'images':ordered}

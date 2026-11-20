"""Server-side RTC tickets; no LiveKit dependency in the existing API environment."""
import base64
import hashlib
import hmac
import json
import time
from urllib.parse import urlsplit
from uuid import uuid4

import httpx
from backend.core.errors import ApiError


def jwt_token(key, secret, identity, grants, *, metadata='', seconds=120):
    def encode(value):
        return base64.urlsafe_b64encode(json.dumps(value, separators=(',', ':')).encode()).rstrip(b'=').decode()
    now = int(time.time())
    head = encode({'alg': 'HS256', 'typ': 'JWT'})
    payload = encode({'iss': key, 'sub': identity, 'iat': now, 'nbf': now-5, 'exp': now+seconds,
                      'jti': str(uuid4()), 'video': grants, 'metadata': metadata})
    signed = f'{head}.{payload}'
    signature = base64.urlsafe_b64encode(hmac.new(secret.encode(), signed.encode(), hashlib.sha256).digest()).rstrip(b'=').decode()
    return f'{signed}.{signature}'


class RTC:
    def __init__(self, settings, transport=None):
        self.settings, self.transport = settings, transport

    def check(self):
        s = self.settings
        parsed = urlsplit(s.livekit_url)
        if (not s.livekit_api_key or not s.livekit_api_secret or parsed.scheme not in ('ws', 'wss')
                or not parsed.hostname or parsed.username or parsed.password or parsed.query or parsed.fragment
                or parsed.path not in ('', '/') or (parsed.scheme == 'ws' and parsed.hostname not in ('localhost', '127.0.0.1', '::1'))):
            raise ApiError(503, 'VOICE_NOT_CONFIGURED', '实时语音尚未配置：请设置 API 的 LIVEKIT_URL、LIVEKIT_API_KEY、LIVEKIT_API_SECRET')

    def ticket(self, room, identity, epoch):
        self.check()
        s = self.settings
        return jwt_token(s.livekit_api_key, s.livekit_api_secret, identity,
                         {'roomJoin': True, 'room': room, 'canPublish': True, 'canSubscribe': True,
                          'canPublishData': True, 'canPublishSources': ['microphone']},
                         metadata=json.dumps({'epoch': epoch}))

    def dispatch(self, room, metadata):
        self.check()
        s = self.settings
        token = jwt_token(s.livekit_api_key, s.livekit_api_secret, 'interviewflow-api', {'roomAdmin': True, 'room': room})
        base = s.livekit_url.replace('wss://', 'https://', 1).replace('ws://', 'http://', 1).rstrip('/')
        try:
            with httpx.Client(timeout=5, trust_env=False, follow_redirects=False, transport=self.transport) as client:
                response = client.post(base+'/twirp/livekit.AgentDispatchService/CreateDispatch',
                    headers={'Authorization': 'Bearer '+token},
                    json={'room': room, 'agent_name': 'interviewflow-voice', 'metadata': json.dumps(metadata)})
                if response.status_code != 200:
                    raise ValueError()
        except (httpx.HTTPError, ValueError):
            raise ApiError(503, 'VOICE_MEDIA_UNAVAILABLE', '语音媒体服务未就绪，请检查 LiveKit；尚未开始模型调用') from None

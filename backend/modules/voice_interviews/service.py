from uuid import uuid4
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from backend.core.errors import ApiError
from backend.modules.sources.service import lock_workspace
from backend.modules.voice_interviews.rtc import RTC

PUBLIC = 'id,ws_url,asr_model,tts_model,voice,key_hint,chat_model_id,enabled,row_version'
ERRORS = {
    'VOICE_UNAVAILABLE': (404, '语音会话不存在或已经结束'),
    'VOICE_CONFIG_CHANGED': (409, '个人背景或语音配置已变化，请重新连接'),
    'VOICE_ALREADY_CONNECTED': (409, '本场面试已在其他页面连接，可选择接管'),
    'VOICE_RUNTIME_UNAVAILABLE': (503, '语音运行器未启动或当前没有空闲容量，请启动后再连接'),
    'VOICE_STALE_CONNECTION': (409, '连接已经更新，请重新连接'),
    'VOICE_RECONNECT_REQUIRED': (409, '需要重新连接语音'),
    'VOICE_INVALID_COMMAND': (409, '当前状态不能执行此操作'),
    'VOICE_CORRECTION_CONFLICT': (409, '转录已变化，请重新读取后修改'),
    'VOICE_CORRECTION_LIMIT': (422, '单次修订请保持在8000字以内'),
}


def voice_rpc(c, sql, params):
    try:
        return c.scalar(text(sql), params)
    except DBAPIError as exc:
        name = str(getattr(getattr(exc.orig, 'diag', None), 'message_primary', ''))
        if name in ERRORS:
            status, message = ERRORS[name]
            raise ApiError(status, name, message) from None
        raise


class VoiceService:
    def __init__(self, db, vault, settings, mock_service):
        self.db, self.vault, self.rtc, self.mock = db, vault, RTC(settings), mock_service

    def configuration(self, token):
        with self.db.authenticated(token) as (c, _):
            row = c.execute(text(f'SELECT {PUBLIC} FROM app.speech_configs')).mappings().first()
            return dict(row) if row else None

    def save_configuration(self, token, payload):
        key = payload.api_key.get_secret_value() if payload.api_key else None
        encrypted = self.vault.encrypt(key) if key else None
        with self.db.authenticated(token) as (c, who):
            lock_workspace(c, who)
            c.execute(text('SELECT app.personalization_init()'))
            current = c.execute(text('SELECT row_version FROM app.speech_configs FOR UPDATE')).scalar()
            if (current or 0) != payload.row_version:
                raise ApiError(409, 'VERSION_CONFLICT', '配置已变化，请重新读取')
            if not current and not encrypted:
                raise ApiError(422, 'VOICE_KEY_REQUIRED', '首次保存请填写语音 API Key')
            if payload.chat_model_id and not c.scalar(text("SELECT id FROM app.model_configs WHERE id=:id AND purpose='chat' AND enabled AND deleted_at IS NULL"), {'id': payload.chat_model_id}):
                raise ApiError(422, 'MODEL_NOT_FOUND', '请选择自己的可用聊天模型')
            values = payload.model_dump(exclude={'api_key', 'row_version'})
            values.update(w=who['workspace_id'], u=who['user_id'], key=encrypted, hint='••••'+key[-4:] if key else None)
            return dict(c.execute(text(f'''INSERT INTO app.speech_configs(workspace_id,owner_user_id,ws_url,asr_model,tts_model,voice,key_ciphertext,key_hint,chat_model_id,enabled)
              VALUES(:w,:u,:ws_url,:asr_model,:tts_model,:voice,:key,:hint,:chat_model_id,:enabled)
              ON CONFLICT(owner_user_id) DO UPDATE SET ws_url=excluded.ws_url,asr_model=excluded.asr_model,tts_model=excluded.tts_model,
              voice=excluded.voice,key_ciphertext=COALESCE(:key,app.speech_configs.key_ciphertext),key_hint=COALESCE(:hint,app.speech_configs.key_hint),
              chat_model_id=excluded.chat_model_id,enabled=excluded.enabled,row_version=app.speech_configs.row_version+1,updated_at=clock_timestamp()
              RETURNING {PUBLIC}'''), values).mappings().one())

    def connect(self, token, sid, payload, key):
        self.rtc.check()
        with self.db.authenticated(token) as (c, _):
            self.mock._session(c, sid)
            result = voice_rpc(c, 'SELECT app.voice_connect(:s,:key,:takeover)', {'s': sid, 'key': key, 'takeover': payload.takeover})
        self.rtc.dispatch(result['room'], {'session_id': str(sid), 'epoch': result['epoch'],
            'secret': result['claim_secret'], 'runtime_id': result['runtime_id']})
        identity = f'candidate-{sid}-{result["epoch"]}'
        return {'url': self.rtc.settings.livekit_url, 'room': result['room'], 'epoch': result['epoch'],
                'identity': identity, 'token': self.rtc.ticket(result['room'], identity, result['epoch'])}

    def snapshot(self, token, sid):
        with self.db.authenticated(token) as (c, _):
            self.mock._session(c, sid)
            state = c.scalar(text('SELECT app.voice_snapshot(:s)'), {'s': sid})
            if not state:
                raise ApiError(404, 'VOICE_UNAVAILABLE', '本场不是实时语音面试')
            state['transcripts'] = [dict(x) for x in c.execute(text('SELECT answer_id,body,revision,created_at FROM app.voice_transcripts WHERE session_id=:s ORDER BY created_at'), {'s': sid}).mappings()]
            return state

    def command(self, token, sid, payload, key):
        with self.db.authenticated(token) as (c, _):
            result = voice_rpc(c, 'SELECT app.voice_command(:s,:epoch,:cmd,:key)', {'s': sid, 'epoch': payload.epoch, 'cmd': payload.command, 'key': key})
        if payload.command == 'text':
            self.mock.continue_text(token, sid)
        if payload.command == 'finish':
            self.mock.wake()
        return result

    def correct(self, token, sid, payload):
        with self.db.authenticated(token) as (c, _):
            return voice_rpc(c, 'SELECT app.voice_correct(:s,:epoch,:answer,:rev,:body)',
                {'s': sid, 'epoch': payload.epoch, 'answer': payload.answer_id, 'rev': payload.revision, 'body': payload.body})

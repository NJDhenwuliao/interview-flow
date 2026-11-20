from typing import Annotated
from uuid import UUID
from fastapi import APIRouter, Header, Request
from backend.modules.voice_interviews.schemas import SpeechSave, VoiceConnect, VoiceCommand, TranscriptCorrection

Key = Annotated[UUID, Header(alias='Idempotency-Key')]


def voice_router(config):
    r = APIRouter(prefix='/api/v1')
    def svc(request, write=False):
        session = request.cookies.get(config.cookie_name)
        if write:
            user = request.app.state.auth.me(session)
            request.app.state.rates.check('voice-write', str(user['id']), 60, 60)
        return request.app.state.voice_interviews, session

    @r.get('/speech-config')
    def configuration(request: Request):
        service, token = svc(request)
        return service.configuration(token)

    @r.put('/speech-config')
    def save_configuration(payload: SpeechSave, request: Request):
        service, token = svc(request, True)
        return service.save_configuration(token, payload)

    @r.post('/mock-interviews/{sid}/voice/connect')
    def connect(sid: UUID, payload: VoiceConnect, request: Request, idempotency_key: Key):
        service, token = svc(request, True)
        return service.connect(token, sid, payload, idempotency_key)

    @r.get('/mock-interviews/{sid}/voice')
    def snapshot(sid: UUID, request: Request):
        service, token = svc(request)
        return service.snapshot(token, sid)

    @r.post('/mock-interviews/{sid}/voice/commands')
    def command(sid: UUID, payload: VoiceCommand, request: Request, idempotency_key: Key):
        service, token = svc(request, True)
        return service.command(token, sid, payload, idempotency_key)

    @r.put('/mock-interviews/{sid}/voice/transcript')
    def correct(sid: UUID, payload: TranscriptCorrection, request: Request):
        service, token = svc(request, True)
        return service.correct(token, sid, payload)
    return r

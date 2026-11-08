from typing import Annotated
from uuid import UUID
from fastapi import APIRouter, Request, Header
from backend.modules.profile.schemas import PersonalSave, ResumeCreate


def profile_router(config):
    router = APIRouter(prefix='/api/v1')
    def token(request):
        return request.cookies.get(config.cookie_name)
    def write(request):
        user = request.app.state.auth.me(token(request))
        request.app.state.rates.check('profile-write',str(user['id']),30,60)
    @router.get('/profile')
    def detail(request: Request):
        return request.app.state.profile.detail(token(request))
    @router.put('/profile')
    def save(payload: PersonalSave, request: Request):
        write(request)
        return request.app.state.profile.save(token(request), payload)
    @router.post('/profile/resume-jobs',status_code=202)
    def extract(payload: ResumeCreate, request: Request, idempotency_key: Annotated[UUID,Header(alias='Idempotency-Key')]):
        write(request)
        request.app.state.gateway.vault.cipher()
        return request.app.state.profile.create_resume(token(request),payload,idempotency_key)
    @router.get('/profile/resume-jobs/{jid}')
    def resume(jid: UUID, request: Request):
        return request.app.state.profile.resume(token(request),jid)
    @router.post('/profile/resume-jobs/{jid}/cancel',status_code=204)
    def cancel(jid: UUID, request: Request):
        write(request)
        request.app.state.profile.cancel_resume(token(request),jid)
    return router

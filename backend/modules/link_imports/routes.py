from typing import Annotated
from uuid import UUID
from fastapi import APIRouter, Header, Query, Request
from backend.modules.link_imports.schemas import LinkAction, LinkCreate


def link_router(config):
    router=APIRouter(prefix='/api/v1/link-imports')
    def token(request): return request.cookies.get(config.cookie_name)
    def write(request):
        user=request.app.state.auth.me(token(request))
        request.app.state.rates.check('link-write',str(user['id']),30,60)

    @router.post('',status_code=202)
    def create(payload: LinkCreate,request: Request,idempotency_key: Annotated[UUID,Header()]):
        write(request)
        return request.app.state.link_imports.create(token(request),payload,idempotency_key)

    @router.get('')
    def listing(request: Request,page: Annotated[int,Query(ge=1,le=100000)]=1):
        return request.app.state.link_imports.list(token(request),page)

    @router.post('/{job_id}/actions',status_code=204)
    def action(job_id: UUID,payload: LinkAction,request: Request):
        write(request)
        request.app.state.link_imports.action(token(request),job_id,payload)
    return router

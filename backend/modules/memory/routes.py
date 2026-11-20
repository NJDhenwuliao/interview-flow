from typing import Annotated
from uuid import UUID
from fastapi import APIRouter, Query, Request
from backend.modules.memory.schemas import MemoryInput, MemoryEdit, MemorySettings


def memory_router(config):
    r = APIRouter(prefix='/api/v1/memory')

    def token(request):
        return request.cookies.get(config.cookie_name)

    def service(request, write=False):
        if write:
            user = request.app.state.auth.me(token(request))
            request.app.state.rates.check('memory-write', str(user['id']), 90, 60)
        return request.app.state.memory

    @r.get('/settings')
    def settings(request: Request):
        return service(request).settings(token(request))

    @r.patch('/settings')
    def save_settings(payload: MemorySettings, request: Request):
        return service(request, True).write(token(request), 'settings', payload.model_dump())

    @r.get('/items')
    def listing(request: Request, q: Annotated[str, Query(max_length=200)] = '', state: str = '', kind: str = '', before: UUID | None = None):
        return service(request).list(token(request), q, state, kind, before)

    @r.post('/items/{mid}', status_code=201)
    def add(mid: UUID, payload: MemoryInput, request: Request):
        return service(request, True).write(token(request), 'add', payload.model_dump(), mid)

    @r.get('/items/{mid}')
    def detail(mid: UUID, request: Request):
        return service(request).detail(token(request), mid)

    @r.patch('/items/{mid}')
    def edit(mid: UUID, payload: MemoryEdit, request: Request):
        return service(request, True).write(token(request), 'edit', payload.model_dump(), mid)

    @r.delete('/items/{mid}')
    def remove(mid: UUID, request: Request, row_version: Annotated[int, Query(ge=1)]):
        return service(request, True).write(token(request), 'delete', {'row_version': row_version}, mid)

    @r.post('/forget-all')
    def clear(request: Request):
        return service(request, True).write(token(request), 'clear', {})

    @r.get('/jobs')
    def jobs(request: Request):
        return service(request).jobs(token(request))

    return r

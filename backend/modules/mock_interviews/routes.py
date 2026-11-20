import asyncio
import json
from typing import Annotated
from uuid import UUID
from fastapi import APIRouter, Header, Query, Request
from fastapi.responses import StreamingResponse
from backend.modules.mock_interviews.schemas import MockCreate, MockSend, MockVersion, MockDraft, ExplainInput

Key = Annotated[UUID, Header(alias='Idempotency-Key')]


def mock_interview_router(config):
    r = APIRouter(prefix='/api/v1/mock-interviews')

    def token(request):
        return request.cookies.get(config.cookie_name)

    def service(request, write=False):
        if write:
            user = request.app.state.auth.me(token(request))
            request.app.state.rates.check('mock-write', str(user['id']), 90, 60)
        return request.app.state.mock_interviews

    @r.post('', status_code=202)
    def create(payload: MockCreate, request: Request, idempotency_key: Key):
        return service(request,True).create(token(request),payload,idempotency_key)

    @r.get('')
    def listing(request: Request, before: UUID | None = None):
        return service(request).list(token(request),before)

    @r.get('/{sid}')
    def detail(sid: UUID, request: Request):
        return service(request).detail(token(request),sid)

    @r.post('/{sid}/messages',status_code=202)
    def send(sid: UUID,payload: MockSend,request: Request,idempotency_key: Key):
        return service(request,True).send(token(request),sid,payload,idempotency_key)

    @r.put('/{sid}/draft')
    def draft(sid: UUID,payload: MockDraft,request: Request):
        return service(request,True).draft(token(request),sid,payload)

    def action(path):
        def handler(sid: UUID,payload: MockVersion,request: Request,idempotency_key: Key):
            return service(request,True).action(token(request),sid,path,payload,idempotency_key)
        handler.__name__='mock_'+path
        r.add_api_route('/{sid}/'+path,handler,methods=['POST'],status_code=202)
    for path in ('pause','resume','finish','retry'):
        action(path)

    @r.get('/{sid}/report')
    def report(sid: UUID,request: Request):
        return service(request).report(token(request),sid)

    @r.post('/{sid}/report/{root_id}/retry',status_code=202)
    def report_retry(sid: UUID,root_id: UUID,request: Request,idempotency_key: Key):
        return service(request,True).retry_review(token(request),sid,root_id,idempotency_key)

    @r.post('/{sid}/explanations',status_code=202)
    def explain(sid: UUID,payload: ExplainInput,request: Request,idempotency_key: Key):
        return service(request,True).explain(token(request),sid,payload,idempotency_key)

    @r.get('/{sid}/explanations/{jid}')
    def explanation(sid: UUID,jid: UUID,request: Request):
        return service(request).explanation(token(request),sid,jid)

    @r.get('/{sid}/stream')
    async def stream(sid: UUID, request: Request, after_seq: Annotated[int,Query(ge=0)] = 0):
        svc=service(request);session=token(request)
        last=request.headers.get('last-event-id','')
        cursor=max(after_seq,int(last) if last.isdigit() and len(last)<20 else 0)
        initial=await asyncio.to_thread(svc.events,session,sid,cursor)

        async def events():
            nonlocal cursor
            rows=initial
            ticks=0
            while not await request.is_disconnected():
                for row in rows:
                    cursor=row['sequence_no']
                    yield f"id: {cursor}\ndata: {json.dumps(row,ensure_ascii=False,default=str)}\n\n"
                ticks+=1
                if ticks%15==0:yield ': heartbeat\n\n'
                await asyncio.sleep(0.4 if rows else 1)
                rows=await asyncio.to_thread(svc.events,session,sid,cursor)
        return StreamingResponse(events(),media_type='text/event-stream',headers={'Cache-Control':'no-cache, no-transform','X-Accel-Buffering':'no'})

    return r

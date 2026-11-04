from typing import Annotated
from uuid import UUID

import asyncio
import json

from fastapi import APIRouter, Header, Query, Request
from fastapi.responses import StreamingResponse

from backend.modules.study.schemas import StudyAnchor, StudyPreviewInput, StudySend, StudyVersion, StudyNote, StudyDelete

Key = Annotated[UUID, Header(alias="Idempotency-Key")]


def study_router(config):
    router = APIRouter(prefix="/api/v1/study")

    def token(request):
        return request.cookies.get(config.cookie_name)

    def rate(request):
        user = request.app.state.auth.me(token(request))
        request.app.state.rates.check("study-write", str(user["id"]), 60, 60)

    @router.get("/threads")
    def threads(request: Request, question_id: UUID, before: UUID | None = None):
        return request.app.state.study.threads(token(request), question_id, before)

    @router.post("/threads", status_code=201)
    def create(request: Request, payload: StudyAnchor, idempotency_key: Key):
        rate(request)
        return request.app.state.study.create(token(request), payload, idempotency_key)

    @router.get("/threads/{tid}")
    def thread(tid: UUID, request: Request):
        return request.app.state.study.thread(token(request), tid)

    @router.get("/threads/{tid}/messages")
    def messages(tid: UUID, request: Request, after_seq: Annotated[int, Query(ge=0)] = 0):
        return request.app.state.study.messages(token(request), tid, after_seq)

    @router.post("/threads/{tid}/previews", status_code=201)
    def prepare(tid: UUID, payload: StudyPreviewInput, request: Request, idempotency_key: Key):
        rate(request)
        return request.app.state.study.prepare(token(request), tid, payload, idempotency_key)

    @router.get("/previews/{pid}")
    def preview(pid: UUID, request: Request):
        return request.app.state.study.preview(token(request), pid)

    @router.post("/threads/{tid}/messages", status_code=202)
    def send(tid: UUID, payload: StudySend, request: Request, idempotency_key: Key):
        rate(request)
        return request.app.state.study.action(token(request), "send", tid, payload, idempotency_key)

    @router.get("/jobs/{jid}")
    def job(jid: UUID, request: Request):
        return request.app.state.study.job(token(request), jid)

    @router.get("/jobs/{jid}/stream")
    async def stream(jid: UUID, request: Request):
        session = token(request)
        initial = await asyncio.to_thread(request.app.state.study.progress, session, jid)

        async def events():
            previous = None
            value = initial
            while not await request.is_disconnected():
                payload = json.dumps(value, ensure_ascii=False)
                if payload != previous:
                    yield f"data: {payload}\n\n"
                    previous = payload
                if value["status"] not in ("queued", "running", "publishing"):
                    break
                await asyncio.sleep(0.25)
                if await request.is_disconnected():
                    break
                value = await asyncio.to_thread(request.app.state.study.progress, session, jid)

        return StreamingResponse(events(), media_type="text/event-stream", headers={
            "Cache-Control": "no-cache, no-transform", "X-Accel-Buffering": "no",
        })

    @router.post("/jobs/{jid}/retry", status_code=202)
    def retry(jid: UUID, payload: StudySend, request: Request, idempotency_key: Key):
        rate(request)
        return request.app.state.study.action(token(request), "retry", jid, payload, idempotency_key)

    @router.post("/jobs/{jid}/cancel")
    def cancel(jid: UUID, payload: StudyVersion, request: Request, idempotency_key: Key):
        rate(request)
        return request.app.state.study.action(token(request), "cancel", jid, payload, idempotency_key)

    @router.post("/messages/{mid}/note", status_code=201)
    def note(mid: UUID, payload: StudyNote, request: Request, idempotency_key: Key):
        rate(request)
        return request.app.state.study.action(token(request), "note", mid, payload, idempotency_key)

    @router.post("/notes/{nid}/independent")
    def independent(nid: UUID, payload: StudyNote, request: Request, idempotency_key: Key):
        rate(request)
        return request.app.state.study.action(token(request), "independent", nid, payload, idempotency_key)

    @router.post("/threads/{tid}/delete-preview")
    def impact(tid: UUID, request: Request):
        rate(request)
        return request.app.state.study.impact(token(request), tid)

    @router.delete("/threads/{tid}")
    def delete(tid: UUID, payload: StudyDelete, request: Request, idempotency_key: Key):
        rate(request)
        return request.app.state.study.action(token(request), "delete", tid, payload, idempotency_key)

    @router.get("/commands/{key}")
    def receipt(key: UUID, request: Request):
        return request.app.state.study.receipt(token(request), key)

    @router.get("/unavailable")
    def unavailable(request: Request):
        return request.app.state.study.unavailable(token(request))

    return router

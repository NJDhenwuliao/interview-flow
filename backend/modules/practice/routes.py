from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Header, Request, Response

from backend.modules.practice.schemas import PracticeChoice, PracticeDraft, PracticeSubmit

Key = Annotated[UUID, Header(alias="Idempotency-Key")]


def practice_router(config):
    r = APIRouter(prefix="/api/v1/practice")

    def context(request, write=False):
        token = request.cookies.get(config.cookie_name)
        if write:
            user = request.app.state.auth.me(token)
            request.app.state.rates.check("practice-write", str(user["id"]), 120, 60)
        return request.app.state.practice, token

    @r.get("")
    def listing(request: Request, before: UUID | None = None):
        service, token = context(request)
        return service.list(token, before)

    @r.post("/from-review/{sid}")
    def choose(sid: UUID, data: PracticeChoice, request: Request):
        service, token = context(request, True)
        return service.choose(token, sid, data)

    @r.get("/{target}")
    def detail(target: UUID, request: Request, attempt_id: UUID | None = None):
        service, token = context(request)
        return service.detail(token, target, attempt_id)

    @r.post("/{target}/attempts")
    def start(target: UUID, request: Request, idempotency_key: Key):
        service, token = context(request, True)
        return service.start(token, target, idempotency_key)

    @r.put("/{target}/attempts/{attempt}")
    def draft(target: UUID, attempt: UUID, data: PracticeDraft, request: Request):
        service, token = context(request, True)
        return service.draft(token, target, attempt, data)

    @r.post("/{target}/attempts/{attempt}/hints/{level}")
    def hint(target: UUID, attempt: UUID, level: Literal["1", "2"], request: Request):
        service, token = context(request, True)
        return service.hint(token, target, attempt, int(level))

    @r.post("/{target}/attempts/{attempt}/reference")
    def reference(target: UUID, attempt: UUID, request: Request):
        service, token = context(request, True)
        return service.reference(token, target, attempt)

    @r.post("/{target}/attempts/{attempt}/submit", status_code=202)
    def submit(target: UUID, attempt: UUID, data: PracticeSubmit, request: Request, idempotency_key: Key):
        service, token = context(request, True)
        return service.submit(token, target, attempt, data, idempotency_key)

    @r.delete("/{target}/attempts/{attempt}", status_code=204)
    def forget(target: UUID, attempt: UUID, request: Request):
        service, token = context(request, True)
        service.forget(token, target, attempt)
        return Response(status_code=204)

    @r.put("/{target}/{state}", status_code=204)
    def disposition(target: UUID, state: Literal["save", "archive"], request: Request):
        service, token = context(request, True)
        service.disposition(token, target, state == "save")
        return Response(status_code=204)

    return r

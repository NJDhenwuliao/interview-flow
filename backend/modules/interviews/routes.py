"""Cookie-authenticated interview API; clients cannot supply graph commands or state."""
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Header, Query, Request

from backend.modules.interviews.schemas import InterviewCreate, ScopePreview, InterviewAction, InterviewAnswer, InterviewDraft, ModelBinding

Key = Annotated[UUID, Header(alias="Idempotency-Key")]


def interview_router(config):
    router = APIRouter(prefix="/api/v1/interviews")

    def token(r):
        return r.cookies.get(config.cookie_name)

    def write(r):
        user = r.app.state.auth.me(token(r))
        r.app.state.rates.check("interview-write", str(user["id"]), 120, 60)

    @router.post("/scope-preview")
    def preview(payload: ScopePreview, request: Request):
        write(request)
        return request.app.state.interviews.preview(token(request), payload)

    @router.post("", status_code=201)
    def create(payload: InterviewCreate, request: Request, idempotency_key: Key):
        write(request)
        return request.app.state.interviews.create(token(request), payload, idempotency_key)

    @router.get("")
    def listing(request: Request, page: Annotated[int, Query(ge=1, le=100000)] = 1):
        return request.app.state.interviews.list(token(request), page)

    @router.get("/{sid}")
    def detail(sid: UUID, request: Request):
        return request.app.state.interviews.detail(token(request), sid)

    @router.get("/{sid}/plan")
    def plan(sid: UUID, request: Request):
        return request.app.state.interviews.plan(token(request), sid)

    @router.get("/{sid}/items")
    def items(sid: UUID, request: Request):
        return request.app.state.interviews.items(token(request), sid)

    # Registered fixed operations, never node/goto values from the caller.
    def register_action(path, kind):
        def handler(sid: UUID, payload: InterviewAction, request: Request, idempotency_key: Key):
            write(request)
            return request.app.state.interviews.action(token(request), sid, kind, payload, idempotency_key)
        handler.__name__ = "interview_" + kind
        router.add_api_route("/{sid}/"+path, handler, methods=["POST"], status_code=202)

    for path, kind in (("prepare", "prepare"), ("confirm-plan", "confirm"), ("pause", "pause"),
                       ("resume", "resume"), ("finish", "finish"), ("retry", "retry"),
                       ("continue-without-evaluation", "continue"), ("report/retry", "report_retry")):
        register_action(path, kind)

    @router.post("/{sid}/rebind-model", status_code=202)
    def rebind(sid: UUID, payload: ModelBinding, request: Request, idempotency_key: Key):
        write(request)
        return request.app.state.interviews.action(token(request), sid, "rebind", payload, idempotency_key)

    @router.post("/{sid}/items/{iid}/answers", status_code=202)
    def answer(sid: UUID, iid: UUID, payload: InterviewAnswer, request: Request, idempotency_key: Key):
        write(request)
        return request.app.state.interviews.answer(token(request), sid, iid, payload, idempotency_key)

    @router.post("/{sid}/items/{iid}/skip", status_code=202)
    def skip(sid: UUID, iid: UUID, payload: InterviewAction, request: Request, idempotency_key: Key):
        write(request)
        return request.app.state.interviews.answer(token(request), sid, iid, payload, idempotency_key, skip=True)

    @router.get("/{sid}/items/{iid}/draft")
    def get_draft(sid: UUID, iid: UUID, request: Request):
        return request.app.state.interviews.draft(token(request), sid, iid)

    @router.put("/{sid}/items/{iid}/draft")
    def draft(sid: UUID, iid: UUID, payload: InterviewDraft, request: Request):
        write(request)
        return request.app.state.interviews.draft(token(request), sid, iid, payload)

    @router.delete("/{sid}/items/{iid}/draft", status_code=204)
    def delete_draft(sid: UUID, iid: UUID, request: Request):
        write(request)
        request.app.state.interviews.draft(token(request), sid, iid, delete=True)

    @router.get("/{sid}/report")
    def report(sid: UUID, request: Request):
        return request.app.state.interviews.report(token(request), sid)

    @router.get("/{sid}/events")
    def events(sid: UUID, request: Request, after_seq: Annotated[int, Query(ge=0)] = 0):
        return request.app.state.interviews.events(token(request), sid, after_seq)

    @router.delete("/{sid}", status_code=204)
    def remove(sid: UUID, request: Request, row_version: Annotated[int, Query(ge=1)]):
        write(request)
        request.app.state.interviews.remove(token(request), sid, row_version)

    return router

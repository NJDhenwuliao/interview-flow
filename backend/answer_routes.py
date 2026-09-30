"""HTTP contracts for text references, retrieval previews and versioned answers."""
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Header, Query, Request

from .answer_schema import AnswerCreate, AnswerRevision, AnswerAction
from .reference_schema import ReferenceInput, ReferenceUpdate, PreviewInput
from .retrieval_schema import FixedAnswerCreate

Page = Annotated[int, Query(ge=1, le=100000)]
Key = Annotated[UUID, Header(alias="Idempotency-Key")]


def answer_router(config):
    router = APIRouter(prefix="/api/v1")

    def token(request):
        return request.cookies.get(config.cookie_name)

    def write(request):
        user = request.app.state.auth.me(token(request))
        request.app.state.rates.check("reference-answer-write", str(user["id"]), 60, 60)

    @router.get("/references")
    def references(request: Request, page: Page = 1, search: Annotated[str, Query(max_length=120)] = ""):
        return request.app.state.references.list(token(request), page, search)

    @router.post("/references", status_code=201)
    def create_reference(payload: ReferenceInput, request: Request, idempotency_key: Key):
        write(request)
        return request.app.state.references.save(token(request), payload, idempotency_key)

    @router.get("/references/{rid}")
    def reference(rid: UUID, request: Request):
        return request.app.state.references.detail(token(request), rid)

    @router.patch("/references/{rid}")
    def update_reference(rid: UUID, payload: ReferenceUpdate, request: Request, idempotency_key: Key):
        write(request)
        return request.app.state.references.save(token(request), payload, idempotency_key, rid)

    @router.delete("/references/{rid}", status_code=204)
    def remove_reference(rid: UUID, request: Request, row_version: Annotated[int, Query(ge=1)]):
        write(request)
        request.app.state.references.remove(token(request), rid, row_version)

    @router.get("/references/{rid}/versions")
    def reference_versions(rid: UUID, request: Request, page: Page = 1):
        return request.app.state.references.versions(token(request), rid, page)

    @router.get("/references/{rid}/versions/{number}")
    def reference_version(rid: UUID, number: int, request: Request):
        return request.app.state.references.version(token(request), rid, number)

    @router.get("/references/{rid}/chunks")
    def chunks(rid: UUID, request: Request, version: Annotated[int | None, Query(ge=1)] = None, page: Page = 1):
        return request.app.state.references.chunks(token(request), rid, version, page)

    @router.post("/questions/{qid}/answer-preview")
    def answer_preview(qid: UUID, payload: PreviewInput, request: Request):
        write(request)
        return request.app.state.retrieval.preview(token(request), qid, payload)

    @router.post("/questions/{qid}/answer-jobs", status_code=202)
    def create_job(qid: UUID, payload: FixedAnswerCreate | AnswerCreate, request: Request, idempotency_key: Key):
        write(request)
        request.app.state.gateway.vault.cipher()
        return request.app.state.answer_jobs.create(token(request), qid, payload, idempotency_key)

    @router.get("/questions/{qid}/answer-jobs")
    def question_jobs(qid: UUID, request: Request, page: Page = 1):
        return request.app.state.answer_jobs.list(token(request), qid, page)

    @router.get("/answer-jobs/{jid}")
    def job(jid: UUID, request: Request):
        return request.app.state.answer_jobs.detail(token(request), jid)

    @router.post("/answer-jobs/{jid}/cancel")
    def cancel(jid: UUID, payload: AnswerAction, request: Request):
        write(request)
        return request.app.state.answer_jobs.cancel(token(request), jid, payload.row_version)

    @router.get("/questions/{qid}/answers")
    def answers(qid: UUID, request: Request, page: Page = 1):
        return request.app.state.answers.list(token(request), qid, page)

    @router.get("/answers/{aid}")
    def answer(aid: UUID, request: Request):
        return request.app.state.answers.detail(token(request), aid)

    @router.post("/answers/{aid}/revisions", status_code=201)
    def revise(aid: UUID, payload: AnswerRevision, request: Request, idempotency_key: Key):
        write(request)
        return request.app.state.answers.revise(token(request), aid, payload, idempotency_key)

    @router.post("/answers/{aid}/adopt")
    def adopt(aid: UUID, payload: AnswerAction, request: Request):
        write(request)
        return request.app.state.answers.action(token(request), aid, payload)

    @router.post("/answers/{aid}/withdraw")
    def withdraw(aid: UUID, payload: AnswerAction, request: Request):
        write(request)
        return request.app.state.answers.action(token(request), aid, payload, withdraw=True)

    return router

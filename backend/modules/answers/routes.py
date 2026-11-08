"""HTTP boundary for answer generation jobs and versioned reference answers."""
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Header, Query, Request

from backend.modules.answers.schemas import AnswerCreate, GeneralAnswerCreate, BatchAnswerCreate, AnswerRevision, AnswerAction
from backend.modules.retrieval.schemas import FixedAnswerCreate

Page = Annotated[int, Query(ge=1, le=100000)]
Key = Annotated[UUID, Header(alias="Idempotency-Key")]


def answer_router(config):
    router = APIRouter(prefix="/api/v1")

    def token(request):
        return request.cookies.get(config.cookie_name)

    def write(request):
        user = request.app.state.auth.me(token(request))
        request.app.state.rates.check("reference-answer-write", str(user["id"]), 60, 60)

    @router.post("/answer-jobs/batch", status_code=202)
    def create_batch(payload: BatchAnswerCreate, request: Request, idempotency_key: Key):
        write(request)
        request.app.state.gateway.vault.cipher()
        return request.app.state.answer_jobs.create_batch(token(request), payload, idempotency_key)

    @router.get('/answer-jobs/status')
    def batch_status(request: Request, ids: Annotated[list[UUID], Query(min_length=1,max_length=20)]):
        return request.app.state.answer_jobs.batch_status(token(request), ids)

    @router.post("/questions/{qid}/answer-jobs", status_code=202)
    def create_job(qid: UUID, payload: GeneralAnswerCreate | FixedAnswerCreate | AnswerCreate, request: Request, idempotency_key: Key):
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

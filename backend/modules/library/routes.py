"""HTTP boundary for canonical questions, classifications and merge history."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Header, Query, Request

from backend.modules.library.schemas import LibraryFilter, QuestionEdit, ClassificationEdit, MergeInput, TermCreate


def library_router(config):
    router = APIRouter(prefix="/api/v1")

    def token(request):
        return request.cookies.get(config.cookie_name)

    def write(request, scope="extraction-write", limit=60, window=60):
        user = request.app.state.auth.me(token(request))
        request.app.state.rates.check(scope, str(user["id"]), limit, window)

    @router.get("/questions")
    def questions(request: Request, filters: Annotated[LibraryFilter, Query()]):
        return request.app.state.library.list(token(request), filters)

    @router.get("/library-terms")
    def terms(request: Request):
        return request.app.state.library.terms(token(request))

    @router.post("/library-terms", status_code=201)
    def create_term(request: Request, payload: TermCreate):
        write(request)
        return request.app.state.library.create_term(token(request), payload)

    @router.get("/questions/{qid}")
    def question(qid: UUID, request: Request, include_sources: bool = True):
        return request.app.state.library.detail(token(request), qid, include_sources=include_sources)

    @router.get("/questions/{qid}/sources")
    def question_sources(qid: UUID, request: Request, page: Annotated[int, Query(ge=1, le=100000)] = 1):
        return request.app.state.library.sources(token(request), qid, page)

    @router.get("/questions/{qid}/history")
    def history(qid: UUID, request: Request, page: Annotated[int, Query(ge=1, le=100000)] = 1):
        return request.app.state.library.history(token(request), qid, page)

    @router.get("/questions/{qid}/duplicates")
    def duplicates(qid: UUID, request: Request):
        return request.app.state.library.duplicates(token(request), qid)

    @router.get("/questions/{qid}/merge-learning-preview")
    def merge_learning_preview(qid: UUID, source_question_id: UUID, request: Request):
        return request.app.state.library.merge_learning_preview(token(request), qid, source_question_id)

    @router.patch("/questions/{qid}")
    def edit(qid: UUID, payload: QuestionEdit, request: Request, idempotency_key: Annotated[UUID, Header()]):
        write(request)
        return request.app.state.library.edit(token(request), qid, payload, idempotency_key)

    @router.post("/questions/{qid}/classifications")
    def classify(qid: UUID, payload: ClassificationEdit, request: Request, idempotency_key: Annotated[UUID, Header()]):
        write(request)
        return request.app.state.library.classify(token(request), qid, payload, idempotency_key)

    @router.post("/questions/{qid}/merge")
    def merge(qid: UUID, payload: MergeInput, request: Request, idempotency_key: Annotated[UUID, Header()]):
        write(request)
        return request.app.state.library.merge(token(request), qid, payload, idempotency_key)

    return router

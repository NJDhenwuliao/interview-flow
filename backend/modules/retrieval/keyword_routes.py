"""Synchronous keyword preview using the legacy answer-preview contract."""
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Header, Query, Request

from backend.modules.references.schemas import PreviewInput

Page = Annotated[int, Query(ge=1, le=100000)]
Key = Annotated[UUID, Header(alias="Idempotency-Key")]


def keyword_router(config):
    router = APIRouter(prefix="/api/v1")

    def token(request):
        return request.cookies.get(config.cookie_name)

    def write(request):
        user = request.app.state.auth.me(token(request))
        request.app.state.rates.check("reference-answer-write", str(user["id"]), 60, 60)

    @router.post("/questions/{qid}/answer-preview")
    def answer_preview(qid: UUID, payload: PreviewInput, request: Request):
        write(request)
        return request.app.state.retrieval.preview(token(request), qid, payload)

    return router

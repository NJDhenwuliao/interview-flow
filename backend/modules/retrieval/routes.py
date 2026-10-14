from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Header, Request

from backend.modules.answers.schemas import AnswerAction
from backend.infrastructure.models.embedding_gateway import SILICONFLOW
from backend.modules.retrieval.embedding_schemas import EmbeddingJobCreate
from backend.modules.retrieval.schemas import RetrievalPreviewCreate

Key = Annotated[UUID, Header(alias="Idempotency-Key")]


def retrieval_router(config):
    router = APIRouter(prefix="/api/v1")

    def token(request):
        return request.cookies.get(config.cookie_name)

    def write(request):
        user = request.app.state.auth.me(token(request))
        request.app.state.rates.check("retrieval-write", str(user["id"]), 60, 60)

    @router.get("/retrieval/capabilities")
    def capabilities(request: Request):
        request.app.state.auth.me(token(request))
        return {"strategies": ["keyword", "vector", "hybrid"], "providers": [
            {"provider": "openai_compatible", "model": "user_defined",
             "dimensions": "1..2000", "batch_size": 4, "preprocessing": SILICONFLOW.preprocessing}],
            "preview_ttl_minutes": 30}

    @router.post("/references/{rid}/embedding-jobs", status_code=202)
    def create_index(rid: UUID, payload: EmbeddingJobCreate, request: Request, idempotency_key: Key):
        write(request)
        request.app.state.embedding_gateway.vault.cipher()
        return request.app.state.embedding_jobs.create(token(request), rid, payload, idempotency_key)

    @router.get("/references/{rid}/index-status")
    def index_status(rid: UUID, request: Request):
        return request.app.state.embedding_jobs.status(token(request), rid)

    @router.get("/embedding-jobs/{jid}")
    def index_job(jid: UUID, request: Request):
        return request.app.state.embedding_jobs.detail(token(request), jid)

    @router.post("/embedding-jobs/{jid}/cancel", status_code=204)
    def cancel_index(jid: UUID, payload: AnswerAction, request: Request):
        write(request)
        request.app.state.embedding_jobs.cancel(token(request), jid, payload.row_version)

    @router.post("/questions/{qid}/retrieval-previews", status_code=202)
    def create_preview(qid: UUID, payload: RetrievalPreviewCreate, request: Request, idempotency_key: Key):
        write(request)
        return request.app.state.retrieval_previews.create(token(request), qid, payload, idempotency_key)

    @router.get("/questions/{qid}/retrieval-previews")
    def previews(qid: UUID, request: Request):
        return request.app.state.retrieval_previews.list(token(request), qid)

    @router.get("/retrieval-previews/{pid}")
    def preview(pid: UUID, request: Request):
        return request.app.state.retrieval_previews.detail(token(request), pid)

    return router

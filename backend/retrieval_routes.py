from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Header, Query, Request

from .answer_schema import AnswerAction
from .embedding_gateway import SILICONFLOW
from .embedding_schema import EmbeddingConfigInput, EmbeddingConfigUpdate, EmbeddingJobCreate
from .retrieval_schema import RetrievalPreviewCreate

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

    @router.get("/embedding-configs")
    def configs(request: Request):
        return request.app.state.embedding_configs.list(token(request))

    @router.post("/embedding-configs", status_code=201)
    def create_config(payload: EmbeddingConfigInput, request: Request):
        write(request)
        return request.app.state.embedding_configs.save(token(request), payload)

    @router.patch("/embedding-configs/{cid}")
    def update_config(cid: UUID, payload: EmbeddingConfigUpdate, request: Request):
        write(request)
        return request.app.state.embedding_configs.save(token(request), payload, cid)

    @router.delete("/embedding-configs/{cid}", status_code=204)
    def remove_config(cid: UUID, request: Request, row_version: Annotated[int, Query(ge=1)]):
        write(request)
        request.app.state.embedding_configs.remove(token(request), cid, row_version)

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

"""HTTP boundary for user-owned embedding model configurations."""
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query, Request

from backend.modules.model_configs.embedding_schemas import EmbeddingConfigInput, EmbeddingConfigUpdate
from backend.modules.model_configs.schemas import DefaultSelection
from backend.modules.model_configs.defaults import select_default


def embedding_router(config):
    router = APIRouter(prefix="/api/v1")

    def token(request):
        return request.cookies.get(config.cookie_name)

    def write(request):
        user = request.app.state.auth.me(token(request))
        request.app.state.rates.check("retrieval-write", str(user["id"]), 60, 60)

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

    @router.post("/embedding-configs/{cid}/default")
    def default_config(cid: UUID, payload: DefaultSelection, request: Request):
        write(request)
        return select_default(request.app.state.db, token(request), cid, payload.row_version, embedding=True)

    @router.delete("/embedding-configs/{cid}", status_code=204)
    def remove_config(cid: UUID, request: Request, row_version: Annotated[int, Query(ge=1)]):
        write(request)
        request.app.state.embedding_configs.remove(token(request), cid, row_version)

    return router

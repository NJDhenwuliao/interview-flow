"""HTTP boundary for user-owned chat and vision model configurations."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query, Request

from backend.modules.model_configs.schemas import ModelInput, ModelUpdate
from backend.core.schemas import PaidConsent


def chat_router(config):
    router = APIRouter(prefix="/api/v1")

    def token(request):
        return request.cookies.get(config.cookie_name)

    def write(request, scope="extraction-write", limit=60, window=60):
        user = request.app.state.auth.me(token(request))
        request.app.state.rates.check(scope, str(user["id"]), limit, window)

    @router.get("/model-configs")
    def models(request: Request):
        return request.app.state.models.list(token(request))

    @router.post("/model-configs", status_code=201)
    def create_model(payload: ModelInput, request: Request):
        write(request)
        return request.app.state.models.save(token(request), payload)

    @router.patch("/model-configs/{config_id}")
    def update_model(config_id: UUID, payload: ModelUpdate, request: Request):
        write(request)
        return request.app.state.models.save(token(request), payload, config_id)

    @router.delete("/model-configs/{config_id}", status_code=204)
    def delete_model(config_id: UUID, request: Request, row_version: Annotated[int, Query(ge=1)]):
        write(request)
        request.app.state.models.remove(token(request), config_id, row_version)

    @router.post("/model-configs/{config_id}/probe")
    def probe(config_id: UUID, payload: PaidConsent, request: Request):
        write(request, "model-probe", 3, 60)
        write(request, "model-probe-day", 20, 86400)
        return request.app.state.models.probe(token(request), config_id)

    return router

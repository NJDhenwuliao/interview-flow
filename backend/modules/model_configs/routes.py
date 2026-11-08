"""HTTP boundary for user-owned chat and vision model configurations."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query, Request

from backend.modules.model_configs.schemas import DefaultSelection, ModelInput, ModelUpdate
from backend.core.schemas import PaidConsent
from backend.core.errors import ApiError
from backend.modules.model_configs.defaults import select_default


PROBE_MINUTE_LIMIT = 10
PROBE_DAY_LIMIT = 100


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

    @router.post("/model-configs/{config_id}/default")
    def default_model(config_id: UUID, payload: DefaultSelection, request: Request):
        write(request)
        return select_default(request.app.state.db, token(request), config_id, payload.row_version)

    @router.delete("/model-configs/{config_id}", status_code=204)
    def delete_model(config_id: UUID, request: Request, row_version: Annotated[int, Query(ge=1)]):
        write(request)
        request.app.state.models.remove(token(request), config_id, row_version)

    @router.post("/model-configs/{config_id}/probe")
    def probe(config_id: UUID, payload: PaidConsent, request: Request):
        try:
            write(request, "model-probe", PROBE_MINUTE_LIMIT, 60)
            write(request, "model-probe-day", PROBE_DAY_LIMIT, 86400)
        except ApiError as error:
            if error.status != 429:
                raise
            seconds = error.headers.get("Retry-After", "60")
            raise ApiError(
                429, "RATE_LIMITED",
                f"模型测试达到本站限额，请在 {seconds} 秒后重试。"
                f"当前账号所有模型共用每分钟 {PROBE_MINUTE_LIMIT} 次、每天 {PROBE_DAY_LIMIT} 次测试额度；"
                "失败的测试也计次。本次已拦截，未调用供应商。",
                error.headers,
            ) from None
        return request.app.state.models.probe(token(request), config_id)

    return router

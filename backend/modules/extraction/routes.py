"""HTTP boundary for the private extraction workflow."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Header, Query, Request

from backend.modules.extraction.schemas import ExtractionCreate, ReviewInput
from backend.modules.library.schemas import WithdrawInput
from backend.modules.image_imports.schemas import PublicationRetry


def extraction_router(config):
    router = APIRouter(prefix="/api/v1")

    def token(request):
        return request.cookies.get(config.cookie_name)

    def write(request, scope="extraction-write", limit=60, window=60):
        user = request.app.state.auth.me(token(request))
        request.app.state.rates.check(scope, str(user["id"]), limit, window)

    @router.post("/sources/{source_id}/extractions", status_code=202)
    def create(source_id: UUID, payload: ExtractionCreate, request: Request,
               idempotency_key: Annotated[UUID, Header()]):
        write(request)
        request.app.state.gateway.vault.cipher()
        return request.app.state.extractions.create(token(request), source_id, payload, idempotency_key)

    @router.get("/extractions")
    def jobs(request: Request, source: UUID | None = None,
             page: Annotated[int, Query(ge=1, le=100000)] = 1):
        return request.app.state.extractions.list(token(request), source, page)

    @router.get("/extractions/{job_id}")
    def detail(job_id: UUID, request: Request):
        return request.app.state.extractions.detail(token(request), job_id)

    @router.post("/extractions/{job_id}/review")
    def review(job_id: UUID, payload: ReviewInput, request: Request):
        write(request)
        return request.app.state.extractions.review(token(request), job_id, payload)

    @router.delete("/extractions/{job_id}", status_code=204)
    def cancel(job_id: UUID, request: Request, row_version: Annotated[int, Query(ge=1)]):
        write(request)
        request.app.state.extractions.cancel(token(request), job_id, row_version)

    @router.post("/extractions/{job_id}/withdraw")
    def withdraw(job_id: UUID, payload: WithdrawInput, request: Request):
        write(request)
        return request.app.state.extractions.withdraw(token(request), job_id, payload)

    @router.post("/extractions/{job_id}/confirm-automatic")
    def confirm_automatic(job_id: UUID, payload: PublicationRetry, request: Request):
        write(request)
        return request.app.state.extractions.confirm_automatic(token(request), job_id, payload.row_version)

    return router

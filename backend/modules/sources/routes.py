"""HTTP boundary for interview source documents and their versions."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Header, Query, Request

from backend.modules.sources.schemas import SourceCreate, SourceDetail, SourcePage, SourceUpdate


def source_router(config):
    router = APIRouter()

    def session(request: Request) -> str | None:
        return request.cookies.get(config.cookie_name)

    def address(request: Request) -> str:
        # Do not trust a caller-supplied X-Forwarded-For header.
        return request.client.host if request.client else "unknown"

    def write_rate(request: Request):
        request.app.state.rates.check("source-write:ip", address(request), 60, 60)

    @router.get("/api/v1/sources", response_model=SourcePage)
    def list_sources(
        request: Request, page: Annotated[int, Query(ge=1, le=100000)] = 1,
        page_size: Annotated[int, Query(ge=1, le=100)] = 20,
        search: Annotated[str, Query(max_length=120)] = "",
    ):
        return request.app.state.sources.list(session(request), page, page_size, search)

    @router.post("/api/v1/sources", response_model=SourceDetail, status_code=201)
    def create_source(payload: SourceCreate, request: Request, idempotency_key: Annotated[UUID, Header()]):
        write_rate(request)
        return request.app.state.sources.create(session(request), payload, idempotency_key)

    @router.post("/api/v1/sources/check-duplicate")
    def duplicate_source(payload: SourceCreate, request: Request):
        write_rate(request)
        return request.app.state.sources.duplicates(session(request), payload.raw_text)

    @router.get("/api/v1/sources/{source_id}", response_model=SourceDetail)
    def get_source(source_id: UUID, request: Request):
        return request.app.state.sources.detail(session(request), source_id)

    @router.patch("/api/v1/sources/{source_id}", response_model=SourceDetail)
    def update_source(source_id: UUID, payload: SourceUpdate, request: Request,
                      idempotency_key: Annotated[UUID, Header()]):
        write_rate(request)
        return request.app.state.sources.update(session(request), source_id, payload, idempotency_key)

    @router.delete("/api/v1/sources/{source_id}", status_code=204)
    def delete_source(source_id: UUID, request: Request, row_version: Annotated[int, Query(ge=1)]):
        write_rate(request)
        request.app.state.sources.remove(session(request), source_id, row_version)

    @router.get("/api/v1/sources/{source_id}/versions")
    def versions(source_id: UUID, request: Request, page: Annotated[int, Query(ge=1)] = 1):
        return request.app.state.sources.versions(session(request), source_id, page)

    @router.get("/api/v1/sources/{source_id}/versions/{number}")
    def version(source_id: UUID, number: int, request: Request):
        return request.app.state.sources.version(session(request), source_id, number)

    return router

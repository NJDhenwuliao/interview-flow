"""HTTP boundary for versioned reference documents and their chunks."""
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Header, Query, Request, UploadFile

from backend.modules.references.schemas import ReferenceInput, ReferenceUpdate

Page = Annotated[int, Query(ge=1, le=100000)]
Key = Annotated[UUID, Header(alias="Idempotency-Key")]


def reference_router(config):
    router = APIRouter(prefix="/api/v1")

    def token(request):
        return request.cookies.get(config.cookie_name)

    def write(request):
        user = request.app.state.auth.me(token(request))
        request.app.state.rates.check("reference-answer-write", str(user["id"]), 60, 60)

    @router.get("/references")
    def references(request: Request, page: Page = 1, search: Annotated[str, Query(max_length=120)] = ""):
        return request.app.state.references.list(token(request), page, search)

    @router.post("/references", status_code=201)
    def create_reference(payload: ReferenceInput, request: Request, idempotency_key: Key):
        write(request)
        return request.app.state.references.save(token(request), payload, idempotency_key)

    @router.post("/references/import-word")
    def import_word(request: Request, file: UploadFile):
        from backend.modules.references.word_import import extract_word, MAX_WORD_BYTES
        write(request)
        try:
            return extract_word(file.file.read(MAX_WORD_BYTES + 1), file.filename or "")
        finally:
            file.file.close()

    @router.get("/references/{rid}")
    def reference(rid: UUID, request: Request):
        return request.app.state.references.detail(token(request), rid)

    @router.patch("/references/{rid}")
    def update_reference(rid: UUID, payload: ReferenceUpdate, request: Request, idempotency_key: Key):
        write(request)
        return request.app.state.references.save(token(request), payload, idempotency_key, rid)

    @router.delete("/references/{rid}", status_code=204)
    def remove_reference(rid: UUID, request: Request, row_version: Annotated[int, Query(ge=1)]):
        write(request)
        request.app.state.references.remove(token(request), rid, row_version)

    @router.get("/references/{rid}/versions")
    def reference_versions(rid: UUID, request: Request, page: Page = 1):
        return request.app.state.references.versions(token(request), rid, page)

    @router.get("/references/{rid}/versions/{number}")
    def reference_version(rid: UUID, number: int, request: Request):
        return request.app.state.references.version(token(request), rid, number)

    @router.get("/references/{rid}/chunks")
    def chunks(rid: UUID, request: Request, version: Annotated[int | None, Query(ge=1)] = None, page: Page = 1):
        return request.app.state.references.chunks(token(request), rid, version, page)

    return router

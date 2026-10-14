from typing import Annotated
from uuid import UUID
from fastapi import APIRouter, Header, Query, Request, UploadFile, File
from starlette.responses import FileResponse
from backend.modules.image_imports.schemas import ImageImportCreate, ImageRetry
from backend.modules.image_imports.schemas import PublicationRetry
from backend.infrastructure.storage.images import MAX_IMAGE_BYTES
from backend.core.errors import ApiError




def image_router(config):
    router = APIRouter(prefix="/api/v1")

    def token(request):
        return request.cookies.get(config.cookie_name)

    def write(request):
        user = request.app.state.auth.me(token(request))
        request.app.state.rates.check("image-write", str(user["id"]), 60, 60)

    @router.post("/image-assets", status_code=201)
    def upload(request: Request, file: Annotated[UploadFile, File()],
               idempotency_key: Annotated[UUID, Header()]):
        write(request)
        try:
            raw = file.file.read(MAX_IMAGE_BYTES + 1)
            if len(raw) > MAX_IMAGE_BYTES:
                raise ApiError(413, "IMAGE_SIZE_LIMIT", "每张图片不能超过10 MiB")
            return request.app.state.image_imports.upload(token(request), raw, idempotency_key)
        finally:
            file.file.close()

    @router.get("/image-assets/{asset_id}")
    def image(asset_id: UUID, request: Request, original: bool = False):
        path, mime = request.app.state.image_imports.asset(token(request), asset_id, original)
        return FileResponse(path, media_type=mime, filename=f"{asset_id}.image" if original else None,
                            headers={"Content-Security-Policy": "default-src 'none'; sandbox"})

    @router.delete("/image-assets/{asset_id}", status_code=204)
    def remove_image(asset_id: UUID, request: Request):
        write(request)
        request.app.state.image_imports.remove_asset(token(request), asset_id)

    @router.post("/image-imports", status_code=202)
    def create(payload: ImageImportCreate, request: Request, idempotency_key: Annotated[UUID, Header()]):
        write(request)
        request.app.state.gateway.vault.cipher()
        return request.app.state.image_imports.create(token(request), payload, idempotency_key)

    @router.get("/image-imports")
    def imports(request: Request, page: Annotated[int, Query(ge=1, le=100000)] = 1):
        return request.app.state.image_imports.list(token(request), page)

    @router.get("/image-imports/{import_id}")
    def detail(import_id: UUID, request: Request):
        return request.app.state.image_imports.detail(token(request), import_id)

    @router.post("/image-imports/{import_id}/retry", status_code=204)
    def retry(import_id: UUID, payload: ImageRetry, request: Request):
        write(request)
        request.app.state.image_imports.retry(token(request), import_id, payload)

    @router.delete("/image-imports/{import_id}", status_code=204)
    def cancel(import_id: UUID, request: Request, row_version: Annotated[int, Query(ge=1)], remove: bool = False):
        write(request)
        request.app.state.image_imports.cancel(token(request), import_id, row_version, remove)

    @router.post("/image-imports/{import_id}/publish")
    def publish(import_id: UUID, payload: PublicationRetry, request: Request):
        from sqlalchemy import text
        write(request)
        with request.app.state.db.authenticated(token(request)) as (c, _):
            ok = c.scalar(text("SELECT app.retry_image_publication(:id,:version)"),
                          {"id": import_id, "version": payload.row_version})
            if not ok:
                raise ApiError(409, "PUBLICATION_NOT_READY", "入库未完成，请刷新状态并通过人工审核核对结果")
            return {"ok": True}

    @router.get("/sources/{source_id}/images")
    def source_images(source_id: UUID, request: Request):
        from sqlalchemy import text
        from backend.modules.sources.service import get_detail
        with request.app.state.db.authenticated(token(request)) as (c, _):
            get_detail(c, source_id)
            return [dict(r) for r in c.execute(text("""SELECT l.asset_id,l.ordinal,a.width,a.height
              FROM app.documents d JOIN app.document_asset_links l ON l.document_version_id=d.current_version_id
              JOIN app.assets a ON a.id=l.asset_id AND a.deleted_at IS NULL WHERE d.id=:id ORDER BY l.ordinal"""),
              {"id": source_id}).mappings()]

    return router

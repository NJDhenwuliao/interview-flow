"""Application factory. No DB connections, migrations or real calls on import."""

from contextlib import asynccontextmanager
import logging
from typing import Annotated
from uuid import UUID

from anyio import to_thread
from fastapi import FastAPI, Header, Query, Request, Response
from fastapi.exceptions import RequestValidationError
from sqlalchemy.exc import SQLAlchemyError
from starlette.exceptions import HTTPException
from starlette.middleware.trustedhost import TrustedHostMiddleware
from starlette.responses import JSONResponse

from .app_config import Settings
from .app_db import Database
from .errors import ApiError
from .http_security import RequestGuard
from .redis_client import RateLimiter
from .schemas import LoginInput, RegisterInput, SourceCreate, SourceDetail, SourcePage, SourceUpdate, UserOut
from .services.auth import AuthService
from .services.sources import SourceService
from .extraction_routes import extraction_router
from .model_gateway import KeyVault, ModelGateway
from .services.models import ModelService
from .services.extractions import ExtractionService
from .services.library import LibraryService
from .task_signal import TaskSignal
from .answer_routes import answer_router
from .services.references import ReferenceService
from .services.retrieval import RetrievalService
from .services.answer_jobs import AnswerJobService
from .services.answers import AnswerService
from .embedding_gateway import EmbeddingGateway
from .services.embedding_configs import EmbeddingConfigService
from .services.embedding_jobs import EmbeddingJobService
from .services.retrieval_previews import RetrievalPreviewService
from .retrieval_routes import retrieval_router
from .image_routes import image_router
from .image_storage import LocalImageStorage
from .services.image_imports import ImageImportService
from .interview_routes import interview_router
from .services.interviews import InterviewService

logger = logging.getLogger("interviewflow")


def create_app(settings: Settings | None = None, *, database=None, limiter=None) -> FastAPI:
    config = settings or Settings.from_env()

    @asynccontextmanager
    async def lifespan(application):
        config.validate()
        db = database or Database(config)
        rates = limiter or RateLimiter(config)
        signal = TaskSignal(config)
        answer_signal = TaskSignal(config, purpose="answer")
        retrieval_signal = TaskSignal(config, purpose="retrieval")
        interview_signal = TaskSignal(config, purpose="interview")
        try:
            try:
                await to_thread.run_sync(db.verify_runtime)
            except Exception:
                raise RuntimeError(
                    "数据库初始化失败：请检查独立运行角色、APP_DB_* 配置和待执行迁移；未启动 API。"
                ) from None
            application.state.db = db
            application.state.rates = rates
            application.state.auth = AuthService(db, config)
            storage = LocalImageStorage(config.upload_root)
            application.state.sources = SourceService(db, storage)
            application.state.image_imports = ImageImportService(db, storage, signal)
            application.state.gateway = ModelGateway(KeyVault(config.model_encryption_key))
            application.state.models = ModelService(db, application.state.gateway)
            application.state.extractions = ExtractionService(db, signal)
            application.state.library = LibraryService(db)
            application.state.references = ReferenceService(db)
            application.state.retrieval = RetrievalService(db)
            application.state.answer_jobs = AnswerJobService(db, answer_signal)
            application.state.answers = AnswerService(db)
            application.state.embedding_gateway = EmbeddingGateway(application.state.gateway.vault)
            application.state.embedding_configs = EmbeddingConfigService(db, application.state.embedding_gateway)
            application.state.embedding_jobs = EmbeddingJobService(db, retrieval_signal)
            application.state.retrieval_previews = RetrievalPreviewService(db, retrieval_signal)
            application.state.interviews = InterviewService(db, interview_signal)
            yield
        finally:
            await to_thread.run_sync(db.close)
            await to_thread.run_sync(rates.close)
            await to_thread.run_sync(signal.close)
            await to_thread.run_sync(answer_signal.close)
            await to_thread.run_sync(retrieval_signal.close)
            await to_thread.run_sync(interview_signal.close)

    application = FastAPI(title="InterviewFlow API", version="0.3.0", lifespan=lifespan)
    application.include_router(extraction_router(config))
    application.include_router(answer_router(config))
    application.include_router(retrieval_router(config))
    application.include_router(image_router(config))
    application.include_router(interview_router(config))
    application.add_middleware(RequestGuard, settings=config)
    application.add_middleware(TrustedHostMiddleware, allowed_hosts=list(config.allowed_hosts))

    def error_response(request, code, message, status, headers=None):
        return JSONResponse(
            {"error": {"code": code, "message": message,
                       "request_id": getattr(request.state, "request_id", "")}},
            status_code=status, headers={"Cache-Control": "no-store", **(headers or {})},
        )

    @application.exception_handler(ApiError)
    async def api_error(request: Request, exc: ApiError):
        return error_response(request, exc.code, exc.message, exc.status, exc.headers)

    @application.exception_handler(RequestValidationError)
    async def validation_error(request: Request, exc: RequestValidationError):
        # Pydantic error.input may contain passwords or source bodies. Never echo it.
        return error_response(request, "INVALID_INPUT", "输入不符合要求，请检查字段格式、长度及必填项", 422)

    @application.exception_handler(HTTPException)
    async def http_error(request: Request, exc: HTTPException):
        return error_response(request, "HTTP_ERROR", "请求的资源或方法不可用", exc.status_code)

    @application.exception_handler(SQLAlchemyError)
    async def database_error(request: Request, exc: SQLAlchemyError):
        logger.error("database_error request_id=%s type=%s", getattr(request.state, "request_id", ""), type(exc).__name__)
        return error_response(request, "DATABASE_UNAVAILABLE", "数据库操作暂未完成，请稍后重试", 503)

    @application.exception_handler(Exception)
    async def unexpected_error(request: Request, exc: Exception):
        logger.error("request_error request_id=%s type=%s", getattr(request.state, "request_id", ""), type(exc).__name__)
        return error_response(request, "INTERNAL_ERROR", "操作未完成，请稍后重试", 500)

    def session(request: Request) -> str | None:
        return request.cookies.get(config.cookie_name)

    def address(request: Request) -> str:
        # Do not trust a caller-supplied X-Forwarded-For header.
        return request.client.host if request.client else "unknown"

    def auth_rate(request: Request, email: str, operation: str):
        request.app.state.rates.check(f"{operation}:ip", address(request), 30)
        request.app.state.rates.check(f"{operation}:email", email, 10)

    def write_rate(request: Request):
        request.app.state.rates.check("source-write:ip", address(request), 60, 60)

    def set_session(response: Response, token, expires):
        response.set_cookie(
            config.cookie_name, token, expires=expires, path="/", httponly=True,
            secure=config.secure_cookie, samesite="lax",
        )

    @application.get("/health/live")
    def live():
        return {"api": "ok"}

    @application.get("/health")
    @application.get("/health/ready")
    def ready(request: Request, response: Response):
        results = {"database": "error", "redis": "error"}
        for name, dependency in (("database", request.app.state.db), ("redis", request.app.state.rates)):
            try:
                results[name] = "ok" if dependency.ping() else "error"
            except Exception:
                pass
        if "error" in results.values():
            response.status_code = 503
        return results

    @application.post("/api/v1/auth/register", response_model=UserOut, status_code=201)
    def register(payload: RegisterInput, request: Request, response: Response):
        auth_rate(request, payload.email, "register")
        user, token, expires = request.app.state.auth.register(payload, session(request))
        set_session(response, token, expires)
        return user

    @application.post("/api/v1/auth/login", response_model=UserOut)
    def login(payload: LoginInput, request: Request, response: Response):
        auth_rate(request, payload.email, "login")
        user, token, expires = request.app.state.auth.login(payload, session(request))
        set_session(response, token, expires)
        return user

    @application.post("/api/v1/auth/logout", status_code=204)
    def logout(request: Request, response: Response):
        # Works during a Redis outage; session revocation remains authoritative.
        request.app.state.auth.logout(session(request))
        response.delete_cookie(config.cookie_name, path="/", secure=config.secure_cookie, httponly=True, samesite="lax")

    @application.get("/api/v1/auth/me", response_model=UserOut)
    def me(request: Request):
        return request.app.state.auth.me(session(request))

    @application.get("/api/v1/workspaces/current")
    def workspace(request: Request):
        user = request.app.state.auth.me(session(request))
        return {"id": user["workspace_id"], "kind": "personal", "owner_user_id": user["id"]}

    @application.get("/api/v1/sources", response_model=SourcePage)
    def list_sources(
        request: Request, page: Annotated[int, Query(ge=1, le=100000)] = 1,
        page_size: Annotated[int, Query(ge=1, le=100)] = 20,
        search: Annotated[str, Query(max_length=120)] = "",
    ):
        return request.app.state.sources.list(session(request), page, page_size, search)

    @application.post("/api/v1/sources", response_model=SourceDetail, status_code=201)
    def create_source(payload: SourceCreate, request: Request, idempotency_key: Annotated[UUID, Header()]):
        write_rate(request)
        return request.app.state.sources.create(session(request), payload, idempotency_key)

    @application.post("/api/v1/sources/check-duplicate")
    def duplicate_source(payload: SourceCreate, request: Request):
        write_rate(request)
        return request.app.state.sources.duplicates(session(request), payload.raw_text)

    @application.get("/api/v1/sources/{source_id}", response_model=SourceDetail)
    def get_source(source_id: UUID, request: Request):
        return request.app.state.sources.detail(session(request), source_id)

    @application.patch("/api/v1/sources/{source_id}", response_model=SourceDetail)
    def update_source(source_id: UUID, payload: SourceUpdate, request: Request,
                      idempotency_key: Annotated[UUID, Header()]):
        write_rate(request)
        return request.app.state.sources.update(session(request), source_id, payload, idempotency_key)

    @application.delete("/api/v1/sources/{source_id}", status_code=204)
    def delete_source(source_id: UUID, request: Request, row_version: Annotated[int, Query(ge=1)]):
        write_rate(request)
        request.app.state.sources.remove(session(request), source_id, row_version)

    @application.get("/api/v1/sources/{source_id}/versions")
    def versions(source_id: UUID, request: Request, page: Annotated[int, Query(ge=1)] = 1):
        return request.app.state.sources.versions(session(request), source_id, page)

    @application.get("/api/v1/sources/{source_id}/versions/{number}")
    def version(source_id: UUID, number: int, request: Request):
        return request.app.state.sources.version(session(request), source_id, number)

    return application


app = create_app()

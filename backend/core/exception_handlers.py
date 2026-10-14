"""Register sanitized API errors without exposing credentials or user content."""

import logging

from fastapi import Request
from fastapi.exceptions import RequestValidationError
from sqlalchemy.exc import SQLAlchemyError
from starlette.exceptions import HTTPException
from starlette.responses import JSONResponse

from backend.core.errors import ApiError

logger = logging.getLogger("interviewflow")


def register_exception_handlers(application):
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

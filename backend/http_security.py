"""Same-origin browser writes, bounded bodies, sanitized failures and request IDs."""

from uuid import uuid4

from starlette.datastructures import Headers, MutableHeaders
from starlette.responses import JSONResponse

from .app_config import Settings


class RequestGuard:
    def __init__(self, app, settings: Settings):
        self.app = app
        self.settings = settings

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        request_id = uuid4().hex
        scope.setdefault("state", {})["request_id"] = request_id

        async def secured_send(message):
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                headers["X-Request-ID"] = request_id
                headers["Cache-Control"] = "no-store"
                headers["X-Content-Type-Options"] = "nosniff"
            await send(message)

        async def reject(status, code, message):
            await JSONResponse({"error": {"code": code, "message": message, "request_id": request_id}},
                               status_code=status)(scope, receive, secured_send)

        headers = Headers(scope=scope)
        write = scope["method"] not in {"GET", "HEAD", "OPTIONS"}
        if write:
            if (headers.get("origin") not in self.settings.allowed_origins
                    or headers.get("x-interviewflow-request") != "1"
                    or headers.get("sec-fetch-site") == "cross-site"):
                return await reject(403, "UNTRUSTED_REQUEST", "请从本站页面发起操作")
            if scope["method"] in {"POST", "PATCH", "PUT"} and (
                    headers.get("content-type", "").split(";")[0].lower() != "application/json"):
                return await reject(415, "JSON_REQUIRED", "请使用 JSON 请求")
        try:
            if int(headers.get("content-length", "0")) > self.settings.max_body_bytes:
                return await reject(413, "BODY_TOO_LARGE", "请求内容过大")
        except ValueError:
            return await reject(400, "INVALID_LENGTH", "请求长度无效")
        # Check actual bytes as well, so chunked transfer cannot bypass the limit.
        body = bytearray()
        while True:
            message = await receive()
            if message["type"] == "http.disconnect":
                return
            body.extend(message.get("body", b""))
            if len(body) > self.settings.max_body_bytes:
                return await reject(413, "BODY_TOO_LARGE", "请求内容过大")
            if not message.get("more_body"):
                break
        delivered = False

        async def buffered_receive():
            nonlocal delivered
            if not delivered:
                delivered = True
                return {"type": "http.request", "body": bytes(body), "more_body": False}
            return await receive()

        await self.app(scope, buffered_receive, secured_send)

"""Same-origin browser writes, bounded bodies, sanitized failures and request IDs."""

from uuid import uuid4
from tempfile import SpooledTemporaryFile

from starlette.datastructures import Headers, MutableHeaders
from starlette.responses import JSONResponse

from backend.core.config import Settings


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
        word_upload = scope["path"] == "/api/v1/references/import-word" and scope["method"] == "POST"
        upload = (scope["path"] == "/api/v1/image-assets" and scope["method"] == "POST") or word_upload
        limit = (6 if word_upload else 11) * 1024 * 1024 if upload else self.settings.max_body_bytes
        write = scope["method"] not in {"GET", "HEAD", "OPTIONS"}
        if write:
            if (headers.get("origin") not in self.settings.allowed_origins
                    or headers.get("x-interviewflow-request") != "1"
                    or headers.get("sec-fetch-site") == "cross-site"):
                return await reject(403, "UNTRUSTED_REQUEST", "请从本站页面发起操作")
            wanted = "multipart/form-data" if upload else "application/json"
            if scope["method"] in {"POST", "PATCH", "PUT"} and (
                    headers.get("content-type", "").split(";")[0].lower() != wanted):
                return await reject(415, "JSON_REQUIRED", "请使用 JSON 请求")
        try:
            if int(headers.get("content-length", "0")) > limit:
                return await reject(413, "BODY_TOO_LARGE", "请求内容过大")
        except ValueError:
            return await reject(400, "INVALID_LENGTH", "请求长度无效")
        # Check actual bytes as well, so chunked transfer cannot bypass the limit.
        # Spill multipart to a temporary file; count chunked requests before invoking a write.
        from anyio import to_thread
        with SpooledTemporaryFile(max_size=1024 * 1024) as body:
            size = 0
            while True:
                message = await receive()
                if message["type"] == "http.disconnect":
                    return
                chunk = message.get("body", b"")
                size += len(chunk)
                if size > limit:
                    return await reject(413, "BODY_TOO_LARGE", "请求内容过大")
                await to_thread.run_sync(body.write, chunk)
                if not message.get("more_body"):
                    break
            body.seek(0)
            delivered = 0

            async def buffered_receive():
                nonlocal delivered
                if delivered < size or (size == 0 and delivered == 0):
                    chunk = await to_thread.run_sync(body.read, 65536)
                    delivered += len(chunk) or 1
                    return {"type": "http.request", "body": chunk, "more_body": delivered < size}
                return await receive()

            await self.app(scope, buffered_receive, secured_send)

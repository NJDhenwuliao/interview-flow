"""Liveness and dependency readiness endpoints."""
from fastapi import APIRouter, Request, Response


def health_router(config):
    router = APIRouter()

    @router.get("/health/live")
    def live():
        return {"api": "ok"}

    @router.get("/health")
    @router.get("/health/ready")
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

    return router

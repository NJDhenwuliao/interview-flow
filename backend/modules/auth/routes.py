"""Authentication, cookie sessions and the user's personal workspace."""

from fastapi import APIRouter, Request, Response

from backend.modules.auth.schemas import LoginInput, RegisterInput, UserOut


def auth_router(config):
    router = APIRouter()

    def session(request: Request) -> str | None:
        return request.cookies.get(config.cookie_name)

    def address(request: Request) -> str:
        # Do not trust a caller-supplied X-Forwarded-For header.
        return request.client.host if request.client else "unknown"

    def auth_rate(request: Request, email: str, operation: str):
        request.app.state.rates.check(f"{operation}:ip", address(request), 30)
        request.app.state.rates.check(f"{operation}:email", email, 10)

    def set_session(response: Response, token, expires):
        response.set_cookie(
            config.cookie_name, token, expires=expires, path="/", httponly=True,
            secure=config.secure_cookie, samesite="lax",
        )

    @router.post("/api/v1/auth/register", response_model=UserOut, status_code=201)
    def register(payload: RegisterInput, request: Request, response: Response):
        auth_rate(request, payload.email, "register")
        user, token, expires = request.app.state.auth.register(payload, session(request))
        set_session(response, token, expires)
        return user

    @router.post("/api/v1/auth/login", response_model=UserOut)
    def login(payload: LoginInput, request: Request, response: Response):
        auth_rate(request, payload.email, "login")
        user, token, expires = request.app.state.auth.login(payload, session(request))
        set_session(response, token, expires)
        return user

    @router.post("/api/v1/auth/logout", status_code=204)
    def logout(request: Request, response: Response):
        # Works during a Redis outage; session revocation remains authoritative.
        request.app.state.auth.logout(session(request))
        response.delete_cookie(config.cookie_name, path="/", secure=config.secure_cookie, httponly=True, samesite="lax")

    @router.get("/api/v1/auth/me", response_model=UserOut)
    def me(request: Request):
        return request.app.state.auth.me(session(request))

    @router.get("/api/v1/workspaces/current")
    def workspace(request: Request):
        user = request.app.state.auth.me(session(request))
        return {"id": user["workspace_id"], "kind": "personal", "owner_user_id": user["id"]}

    return router

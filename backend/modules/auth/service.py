from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from backend.infrastructure.database.session import Database
from backend.core.config import Settings
from backend.core.errors import ApiError
from backend.modules.auth.schemas import LoginInput, RegisterInput
from backend.core.security import expiry, hash_password, new_token, token_hash, valid_token, verify_password


def user_out(identity) -> dict:
    return {"id": identity["user_id"], **{k: identity[k] for k in (
        "workspace_id", "display_name", "locale", "timezone"
    )}}


class AuthService:
    def __init__(self, db: Database, settings: Settings):
        self.db = db
        self.settings = settings
        self.dummy_hash = hash_password("dummy password for equal-work unknown identities")

    def register(self, payload: RegisterInput, old_token: str | None):
        token = new_token()
        expires = expiry(self.settings.session_days)
        password_hash = hash_password(payload.password)  # Outside the DB transaction.
        try:
            with self.db.anonymous() as c:
                c.execute(text("""SELECT app.register_personal(
                  :name,:email,:password,:token,:expires,:old_token)"""), {
                    "name": payload.display_name, "email": payload.email,
                    "password": password_hash, "token": token_hash(token), "expires": expires,
                    "old_token": token_hash(old_token) if valid_token(old_token) else None,
                })
                row = c.execute(text("SELECT * FROM app.session_identity(:hash)"), {"hash": token_hash(token)}).mappings().one()
                user = user_out(row)
        except IntegrityError as exc:
            if getattr(exc.orig, "sqlstate", None) == "23505":
                raise ApiError(409, "ACCOUNT_EXISTS", "该邮箱无法注册，请登录或使用其他邮箱") from None
            raise
        return user, token, expires

    def login(self, payload: LoginInput, old_token: str | None):
        with self.db.anonymous() as c:
            expected = c.scalar(text("SELECT password_hash FROM app.lookup_password(:email)"), {"email": payload.email})
        correct = verify_password(payload.password, expected or self.dummy_hash)
        if not expected or not correct:
            raise ApiError(401, "INVALID_CREDENTIALS", "邮箱或密码错误")
        token = new_token()
        expires = expiry(self.settings.session_days)
        with self.db.anonymous() as c:
            issued = c.scalar(text("SELECT app.issue_session(:email,:expected,:token,:expires,:old_token)"), {
                "email": payload.email, "expected": expected, "token": token_hash(token),
                "expires": expires, "old_token": token_hash(old_token) if valid_token(old_token) else None,
            })
            if not issued:
                raise ApiError(401, "INVALID_CREDENTIALS", "邮箱或密码错误")
            row = c.execute(text("SELECT * FROM app.session_identity(:hash)"), {"hash": token_hash(token)}).mappings().one()
            user = user_out(row)
        return user, token, expires

    def me(self, token: str | None) -> dict:
        with self.db.authenticated(token) as (_, identity):
            return user_out(identity)

    def logout(self, token: str | None) -> None:
        if valid_token(token):
            with self.db.anonymous() as c:
                c.execute(text("SELECT app.revoke_session(:hash)"), {"hash": token_hash(token)})

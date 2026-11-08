from contextlib import contextmanager

from sqlalchemy import create_engine, text

from backend.core.config import Settings
from backend.core.errors import ApiError
from backend.core.security import token_hash, valid_token

HEAD = "0031_resume_asset_retention"


class Database:
    def __init__(self, settings: Settings):
        self.engine = create_engine(
            settings.database_url, pool_pre_ping=True, pool_size=5, max_overflow=5,
            pool_timeout=5, hide_parameters=True,
        )

    def verify_runtime(self) -> None:
        with self.engine.connect() as connection:
            role = connection.execute(text("""SELECT current_user AS name,rolsuper,rolbypassrls,
              rolcreatedb,rolcreaterole FROM pg_roles WHERE rolname=current_user""")).mappings().one()
            if role["name"] != "interviewflow_app" or any(role[x] for x in (
                "rolsuper", "rolbypassrls", "rolcreatedb", "rolcreaterole"
            )):
                raise RuntimeError("API requires the restricted interviewflow_app role")
            inherited = connection.scalar(text("""SELECT EXISTS(SELECT 1 FROM pg_auth_members
              WHERE member=(SELECT oid FROM pg_roles WHERE rolname=current_user))"""))
            owner = connection.scalar(text("""SELECT EXISTS(SELECT 1 FROM pg_class c
              JOIN pg_namespace n ON n.oid=c.relnamespace JOIN pg_roles r ON r.oid=c.relowner
              WHERE n.nspname='app' AND r.rolname=current_user)"""))
            if inherited or owner:
                raise RuntimeError("API role must not inherit roles or own application tables")
            revision = connection.scalar(text("SELECT version_num FROM public.alembic_version"))
            if revision != HEAD:
                raise RuntimeError(
                    f"数据库版本不匹配：当前 {revision}，代码要求 {HEAD}。"
                    "请停止 API/Worker，备份核验后执行前向迁移，再重新启动；"
                    "操作说明见 backend/DATABASE.md。"
                )

    @contextmanager
    def anonymous(self):
        with self.engine.begin() as connection:
            connection.execute(text("SELECT set_config('app.session_hash','',true)"))
            connection.execute(text("SET LOCAL statement_timeout='10s'"))
            # These short RLS-heavy queries can otherwise spend longer compiling
            # nested policy plans than executing them. Scope to this transaction.
            connection.execute(text("SET LOCAL jit=off"))
            yield connection

    @contextmanager
    def authenticated(self, token: str | None):
        if not valid_token(token):
            raise ApiError(401, "AUTH_REQUIRED", "请先登录")
        with self.anonymous() as connection:
            digest = token_hash(token)
            connection.execute(text("SELECT set_config('app.session_hash',:hash,true)"), {"hash": digest})
            identity = connection.execute(
                text("SELECT * FROM app.session_identity(:hash)"), {"hash": digest}
            ).mappings().first()
            if not identity:
                raise ApiError(401, "SESSION_EXPIRED", "登录已失效，请重新登录")
            yield connection, identity

    def ping(self) -> bool:
        with self.engine.connect() as connection:
            return connection.scalar(text("SELECT 1")) == 1

    def close(self) -> None:
        self.engine.dispose()

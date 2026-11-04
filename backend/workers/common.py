"""Shared restricted-role and schema-version checks for all workers."""
from sqlalchemy import text
from backend.infrastructure.database.session import HEAD


def verify_worker(engine):
    with engine.connect() as c:
        role = c.execute(text("""SELECT current_user AS name,rolsuper,rolbypassrls,rolcreatedb,rolcreaterole,
          EXISTS(SELECT 1 FROM pg_auth_members WHERE member=r.oid) AS inherited,
          EXISTS(SELECT 1 FROM pg_class t JOIN pg_namespace n ON n.oid=t.relnamespace
            WHERE n.nspname='app' AND t.relowner=r.oid) AS owns_tables
          FROM pg_roles r WHERE rolname=current_user""")).mappings().one()
        if role["name"] != "interviewflow_worker" or any(role[k] for k in (
                "rolsuper", "rolbypassrls", "rolcreatedb", "rolcreaterole", "inherited", "owns_tables")):
            raise RuntimeError("Worker requires the restricted interviewflow_worker role")
        revision = c.scalar(text("SELECT version_num FROM public.alembic_version"))
        if revision != HEAD:
            raise RuntimeError(
                f"数据库版本不匹配：当前 {revision}，代码要求 {HEAD}。"
                "请停止 API/Worker，备份核验后执行前向迁移，再重新启动；"
                "操作说明见 backend/DATABASE.md。"
            )

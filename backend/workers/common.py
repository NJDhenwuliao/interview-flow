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
        if c.scalar(text("SELECT version_num FROM public.alembic_version")) != HEAD:
            raise RuntimeError("Apply pending migrations first")

"""Explicitly enable the migration-created runtime role, without storing secrets."""

import argparse
from getpass import getpass
import os

from sqlalchemy import create_engine, text

from backend.infrastructure.database.migration_config import database_url


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rotate", action="store_true", help="Explicitly rotate an existing LOGIN role's password")
    parser.add_argument("--worker", action="store_true", help="Provision the restricted extraction worker instead")
    args = parser.parse_args()
    role_name = "interviewflow_worker" if args.worker else "interviewflow_app"
    password = os.getenv("WORKER_DB_PASSWORD" if args.worker else "APP_DB_PASSWORD") or getpass(
        f"为 {role_name} 设置独立密码（至少 16 位）: ")
    if len(password) < 16 or password == os.getenv("PGPASSWORD") or (
            args.worker and password == os.getenv("APP_DB_PASSWORD")):
        raise SystemExit("运行角色密码须至少 16 位，且不能与迁移管理员密码相同。")
    engine = create_engine(database_url(), hide_parameters=True)
    try:
        with engine.begin() as c:
            role = c.execute(text("""SELECT rolcanlogin,rolsuper,rolbypassrls,rolcreatedb,rolcreaterole,
              shobj_description(oid,'pg_authid') AS comment
              FROM pg_roles WHERE rolname=:role"""), {"role": role_name}).mappings().first()
            if not role or role["comment"] != "InterviewFlow managed role" or any(
                    role[x] for x in ("rolsuper", "rolbypassrls", "rolcreatedb", "rolcreaterole")):
                raise SystemExit("请先执行所需迁移；拒绝修改不受管理或具有额外权限的角色。")
            if role["rolcanlogin"] and not args.rotate:
                raise SystemExit("运行角色已经启用；如确需更换密码，请显式添加 --rotate。")
            if c.scalar(text("SELECT current_database()")) != "InterviewFlow":
                raise SystemExit("仅允许配置 InterviewFlow 本机开发数据库。")
            # Send a SCRAM verifier, not the plaintext password in ALTER ROLE.
            from psycopg import sql
            raw = c.connection.driver_connection
            verifier = raw.pgconn.encrypt_password(password.encode(), role_name.encode(), b"scram-sha-256").decode()
            with raw.cursor() as cursor:
                cursor.execute(sql.SQL("ALTER ROLE {} LOGIN PASSWORD {}").format(sql.Identifier(role_name), sql.Literal(verifier)))
                cursor.execute(sql.SQL('GRANT CONNECT ON DATABASE "InterviewFlow" TO {}').format(sql.Identifier(role_name)))
        print("独立运行角色已配置；密码没有写入文件。")
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()

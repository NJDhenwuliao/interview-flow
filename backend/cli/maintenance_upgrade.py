"""Explicit administrator CLI: verified backup, forward migration, old-column audit.

Not imported by the API. Credentials come only from the process environment.
Does not provision or rotate any runtime role or encryption key.
"""
import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
from backend.core.paths import PROJECT_ROOT
import subprocess
import sys

from sqlalchemy import create_engine, text
from sqlalchemy.pool import NullPool
from backend.infrastructure.database.migration_config import database_url

ROOT = PROJECT_ROOT


def disconnect_idle_pgadmin(engine, pid):
    """Explicit, one-PID maintenance action; never terminate an open transaction."""
    with engine.begin() as c:
        c.execute(text("SET LOCAL statement_timeout='5s'"))
        candidate = c.execute(text("""SELECT pid,backend_start FROM pg_stat_activity
          WHERE pid=:pid AND pid<>pg_backend_pid() AND datname=current_database()
          AND usename=current_user AND backend_type='client backend'
          AND application_name LIKE 'pgAdmin 4%' AND state='idle' AND xact_start IS NULL"""),
          {"pid": pid}).mappings().first()
        if not candidate:
            # The normal exclusive-connection check still rejects other clients.
            return False
        c.execute(text("SELECT pg_stat_clear_snapshot()"))
        stopped = c.scalar(text("""SELECT pg_terminate_backend(pid,2000) FROM pg_stat_activity
          WHERE pid=:pid AND backend_start=:started AND pid<>pg_backend_pid()
          AND datname=current_database() AND usename=current_user
          AND backend_type='client backend' AND application_name LIKE 'pgAdmin 4%'
          AND state='idle' AND xact_start IS NULL"""),
          {"pid": pid, "started": candidate["backend_start"]})
    if stopped:
        print(f"已断开指定 pgAdmin 空闲连接 PID={pid}（无打开事务）。", flush=True)
    return bool(stopped)


def require_exclusive_database(engine, *, backup_verified=False):
    with engine.connect() as c:
        connections = c.execute(text("""SELECT pid,usename,application_name,state,backend_type
          FROM pg_stat_activity WHERE datname=current_database() AND pid<>pg_backend_pid()
          ORDER BY pid""")).mappings().all()
    if not connections:
        return
    # Connection metadata only: never print queries, addresses or credentials.
    def label(value):
        return "".join(ch for ch in str(value or "未标记") if ch.isprintable())[:80]
    details = "\n".join(
        f"  PID={row['pid']} 用户={label(row['usename'])} 客户端={label(row['application_name'])}"
        f" 状态={label(row['state'])} 类型={label(row['backend_type'])}"
        for row in connections
    )
    status = "备份已核验并保留，未执行升级。" if backup_verified else "未执行备份或升级。"
    raise SystemExit(
        f"数据库仍有 {len(connections)} 个其他连接，{status}\n{details}\n"
        "请停止 API/Worker，并断开 PyCharm Database、DataGrip、pgAdmin 或其他数据库控制台连接；"
        "idle 连接也需要断开。不要停止 PostgreSQL 服务。"
    )


def audit(engine, columns=None):
    with engine.connect() as c:
        result = {"captured_at": datetime.now(timezone.utc).isoformat(),
                  "revision": c.scalar(text("SELECT version_num FROM public.alembic_version")), "tables": {}}
        tables = c.execute(text("""SELECT relname,relrowsecurity,relforcerowsecurity FROM pg_class c
          JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname='app' AND c.relkind='r' ORDER BY relname""")).all()
        result["table_count"] = len(tables)
        result["rls_all_enabled_forced"] = all(r[1] and r[2] for r in tables)
        result["unvalidated_constraints"] = c.scalar(text("""SELECT count(*) FROM pg_constraint x
          JOIN pg_namespace n ON n.oid=x.connamespace WHERE n.nspname='app' AND NOT x.convalidated"""))
        projection = columns or {}
        for table, _, _ in tables:
            if columns is not None and table not in columns:
                continue
            names = projection.get(table) or list(c.scalars(text("""SELECT a.attname FROM pg_attribute a
              WHERE a.attrelid=CAST(:table AS regclass) AND a.attnum>0 AND NOT a.attisdropped ORDER BY a.attnum"""),
              {"table": f"app.{table}"}))
            quote = c.dialect.identifier_preparer.quote
            source = "app." + quote(table)
            fields = ",".join(quote(n) for n in names)
            row = c.execute(text(f"""SELECT count(*) AS rows,
              md5(COALESCE(string_agg(row_hash,'' ORDER BY row_hash),'')) AS digest FROM (
                SELECT md5(to_jsonb(r)::text) AS row_hash FROM (SELECT {fields} FROM {source}) r) hashes""")).mappings().one()
            result["tables"][table] = dict(row) | {"columns": names}
        return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pg-bin", required=True)
    parser.add_argument("--expected", required=True, help="Required current revision")
    parser.add_argument("--target", help="Forward revision; defaults to current code head")
    parser.add_argument("--output", default=".local-backups", help="Workspace-relative archive directory")
    parser.add_argument("--disconnect-idle-pgadmin-pid", type=int,
                        help="Disconnect only this pgAdmin PID if idle with no open transaction")
    parser.add_argument("--disconnect-idle-pgadmin", action='store_true',
                        help="Explicitly disconnect idle same-user pgAdmin clients with no open transactions")
    args = parser.parse_args()
    if args.disconnect_idle_pgadmin_pid is not None and args.disconnect_idle_pgadmin_pid <= 0:
        parser.error("pgAdmin PID must be positive")
    url = database_url()
    tools = Path(args.pg_bin).resolve()
    engine = create_engine(url, hide_parameters=True, poolclass=NullPool)
    if args.disconnect_idle_pgadmin:
        with engine.connect() as c:
            ids=list(c.scalars(text("""SELECT pid FROM pg_stat_activity WHERE datname=current_database()
              AND pid<>pg_backend_pid() AND usename=current_user AND application_name LIKE 'pgAdmin 4%'
              AND backend_type='client backend' AND state='idle' AND xact_start IS NULL""")))
        for pid in ids:
            disconnect_idle_pgadmin(engine,pid)
    if args.disconnect_idle_pgadmin_pid:
        disconnect_idle_pgadmin(engine, args.disconnect_idle_pgadmin_pid)
    require_exclusive_database(engine)
    before = audit(engine)
    if before["revision"] != args.expected:
        raise SystemExit("数据库版本与预期不符，未执行迁移。")
    if not before["rls_all_enabled_forced"] or before["unvalidated_constraints"]:
        raise SystemExit("数据库约束/RLS需要检查，未执行迁移。")
    directory = (ROOT / args.output).resolve()
    if not directory.is_relative_to(ROOT):
        raise SystemExit("备份目录必须位于项目工作区内。")
    directory.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    from backend.infrastructure.database.session import HEAD
    target = args.target or HEAD
    prefix = f"{url.database}-before-{target.split('_', 1)[0]}-{stamp}"
    archive = directory / f"{prefix}.dump"
    roles = directory / f"{prefix}-roles.sql.backup"
    common = ["-h", url.host, "-p", str(url.port), "-U", url.username, "--no-password"]

    def run(tool, command, **kwargs):
        completed = subprocess.run([str(tools / f"{tool}.exe"), *command], cwd=ROOT, **kwargs)
        if completed.returncode:
            raise SystemExit(f"{tool}失败，停止后续操作。")

    before_path = directory / f"{prefix}-audit-before.json"
    before_path.write_text(json.dumps(before, indent=2, ensure_ascii=False), encoding="utf-8")
    run("pg_dump", [*common, "-d", url.database, "-Fc", "-f", str(archive)])
    run("pg_dumpall", [*common, "--roles-only", "--no-role-passwords", "-f", str(roles)])
    run("pg_restore", ["-l", str(archive)], stdout=subprocess.DEVNULL)
    run("pg_restore", ["-f", "-", str(archive)], stdout=subprocess.DEVNULL)
    if " PASSWORD " in roles.read_text(encoding="utf-8"):
        raise SystemExit("角色备份含密码DDL，停止升级。")
    with archive.open("rb") as source:
        digest = hashlib.file_digest(source, "sha256").hexdigest()
    require_exclusive_database(engine, backup_verified=True)
    # Leave no idle administrator pool connections when invoking Alembic.
    engine.dispose()
    command = [sys.executable, "-m", "alembic", "-c", "backend/alembic.ini", "upgrade", target]
    for _ in range(2):
        if subprocess.run(command, cwd=ROOT).returncode:
            raise SystemExit("迁移失败；备份已保留，请检查。")
    columns = {t: r["columns"] for t, r in before["tables"].items()}
    after = audit(engine, columns)
    after_path = directory / f"{prefix}-audit-after.json"
    after_path.write_text(json.dumps(after, indent=2, ensure_ascii=False), encoding="utf-8")
    if after["tables"] != before["tables"] or not after["rls_all_enabled_forced"] or after["unvalidated_constraints"]:
        raise SystemExit("升级已执行，但内容或权限核查不一致；保留报告，停止启动。")
    if after["revision"] != target:
        raise SystemExit("升级后版本不匹配，停止启动。")
    with engine.connect() as c:
        for role in ("interviewflow_app", "interviewflow_worker"):
            r = c.execute(text("SELECT rolsuper,rolbypassrls FROM pg_roles WHERE rolname=:r"), {"r": role}).one()
            if any(r):
                raise SystemExit("运行角色权限异常。")
        if c.scalar(text("SELECT has_table_privilege('interviewflow_worker','app.model_configs','SELECT')")):
            raise SystemExit("Worker凭据权限异常。")
        if c.scalar(text("SELECT to_regclass('app.study_messages') IS NOT NULL")):
            if c.scalar(text("SELECT has_table_privilege('interviewflow_worker','app.study_messages','SELECT')")):
                raise SystemExit("Worker学习正文权限异常。")
            if not c.scalar(text("SELECT has_function_privilege('interviewflow_worker','app.claim_study()','EXECUTE')")):
                raise SystemExit("Worker学习任务函数权限缺失。")
            if c.scalar(text("""SELECT EXISTS(SELECT 1 FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace,
              LATERAL aclexplode(COALESCE(p.proacl,acldefault('f',p.proowner))) a
              WHERE n.nspname='app' AND p.proname='claim_study' AND a.grantee=0 AND a.privilege_type='EXECUTE')""")):
                raise SystemExit("PUBLIC学习任务权限异常。")
    engine.dispose()
    print(json.dumps({"archive": str(archive), "sha256": digest, "revision": after["revision"],
                      "table_count": after["table_count"], "old_tables_unchanged": len(columns),
                      "archive_decoded": True, "roles_password_free": True}, ensure_ascii=False))


if __name__ == "__main__":
    main()

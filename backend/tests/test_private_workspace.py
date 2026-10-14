"""Opt-in PostgreSQL service/RLS tests. All fixture writes are rolled back.

Requires head 0006 and a migration administrator able to SET ROLE.
These are sequential tests, not a multi-connection concurrency/load test.
"""

from contextlib import contextmanager
import os
import unittest
from uuid import uuid4

from sqlalchemy import create_engine, text
from sqlalchemy.exc import DBAPIError

from backend.core.config import Settings
from backend.infrastructure.database.session import Database, HEAD
from backend.infrastructure.database.migration_config import database_url
from backend.core.errors import ApiError
from backend.modules.auth.schemas import RegisterInput, LoginInput
from backend.modules.sources.schemas import SourceCreate, SourceUpdate
from backend.core.security import token_hash
from backend.modules.auth.service import AuthService
from backend.modules.sources.service import SourceService


class RollbackDatabase(Database):
    def __init__(self, connection):
        self.connection = connection

    @contextmanager
    def anonymous(self):
        with self.connection.begin_nested():
            self.connection.execute(text("SET LOCAL ROLE interviewflow_app"))
            self.connection.execute(text("SELECT set_config('app.session_hash','',true)"))
            yield self.connection
            # Force deferred FKs to be checked even though outer transaction rolls back.
            self.connection.execute(text("SET CONSTRAINTS ALL IMMEDIATE"))
            self.connection.execute(text("RESET ROLE"))


@unittest.skipUnless(os.getenv("INTERVIEWFLOW_DB_TEST") == "1", "Opt-in real PostgreSQL tests")
class PrivateWorkspaceTests(unittest.TestCase):
    def setUp(self):
        engine = create_engine(database_url(), hide_parameters=True)
        self.addCleanup(engine.dispose)
        self.connection = engine.connect()
        self.addCleanup(self.connection.close)
        transaction = self.connection.begin()
        self.addCleanup(transaction.rollback)
        self.assertEqual(self.connection.scalar(text("SELECT version_num FROM public.alembic_version")), HEAD)
        self.database = RollbackDatabase(self.connection)
        self.auth = AuthService(self.database, Settings())
        self.sources = SourceService(self.database)
        self.email = f"{uuid4()}@example.test"
        self.a, self.token_a, _ = self.auth.register(RegisterInput(
            email=self.email, display_name="测试 A", password="test password A 123"), None)
        self.b, self.token_b, _ = self.auth.register(RegisterInput(
            email=f"{uuid4()}@example.test", display_name="测试 B", password="test password B 123"), None)
        self.payload = SourceCreate(title="自编测试", raw_text="解释事务隔离。", authorization_ack=True, is_demo=True)

    def assert_api_error(self, code, callback):
        with self.assertRaises(ApiError) as raised:
            callback()
        self.assertEqual(raised.exception.status, code)

    def test_authentication_and_revocation(self):
        self.assertEqual(self.auth.me(self.token_a)["id"], self.a["id"])
        _, replacement, _ = self.auth.login(LoginInput(
            email=self.email, password="test password A 123"), self.token_a)
        self.assert_api_error(401, lambda: self.auth.me(self.token_a))
        self.assertEqual(self.auth.me(replacement)["id"], self.a["id"])
        self.auth.logout(replacement)
        self.assert_api_error(401, lambda: self.auth.me(replacement))

    def test_private_crud_idempotency_and_history(self):
        key = uuid4()
        source = self.sources.create(self.token_a, self.payload, key)
        self.assertEqual(self.sources.create(self.token_a, self.payload, key)["id"], source["id"])
        self.assertEqual(self.sources.list(self.token_a, 1, 20, "")["total"], 1)
        self.assertEqual(self.sources.list(self.token_b, 1, 20, "")["total"], 0)
        self.assert_api_error(404, lambda: self.sources.detail(self.token_b, source["id"]))
        changed = self.payload.model_copy(update={"raw_text": "不同正文"})
        self.assert_api_error(409, lambda: self.sources.create(self.token_a, changed, key))
        edit = SourceUpdate(title=source["title"], raw_text="新的版本", row_version=source["row_version"])
        edit_key = uuid4()
        updated = self.sources.update(self.token_a, source["id"], edit, edit_key)
        self.assertEqual(updated["version_no"], 2)
        self.assertEqual(self.sources.update(self.token_a, source["id"], edit, edit_key)["id"], source["id"])
        self.assert_api_error(409, lambda: self.sources.update(self.token_a, source["id"], edit, uuid4()))
        self.assertEqual(self.sources.version(self.token_a, source["id"], 1)["raw_text"], self.payload.raw_text)
        self.assert_api_error(404, lambda: self.sources.update(self.token_b, source["id"], edit, uuid4()))
        self.assert_api_error(404, lambda: self.sources.remove(self.token_b, source["id"], updated["row_version"]))
        self.sources.remove(self.token_a, source["id"], updated["row_version"])
        self.sources.remove(self.token_a, source["id"], updated["row_version"])
        self.assert_api_error(410, lambda: self.sources.create(self.token_a, self.payload, key))
        self.assert_api_error(404, lambda: self.sources.version(self.token_a, source["id"], 1))
        with self.database.authenticated(self.token_a) as (c, _):
            self.assertEqual(c.scalar(text("SELECT count(*) FROM app.document_versions")), 0)

    def test_forged_uuid_context_cannot_switch_user(self):
        self.sources.create(self.token_a, self.payload, uuid4())
        with self.database.authenticated(self.token_b) as (c, _):
            c.execute(text("SELECT set_config('app.user_id',:id,true)"), {"id": str(self.a["id"])})
            c.execute(text("SELECT set_config('app.workspace_id',:id,true)"), {"id": str(self.a["workspace_id"])})
            self.assertEqual(c.scalar(text("SELECT app.request_user_id()")), self.b["id"])
            self.assertEqual(c.scalar(text("SELECT count(*) FROM app.documents")), 0)

    def test_runtime_cannot_read_credentials_or_change_memberships(self):
        for query in (
            "SELECT * FROM app.auth_identities",
            "SELECT * FROM app.auth_sessions",
            "UPDATE app.workspace_memberships SET role='owner'",
        ):
            with self.assertRaises(DBAPIError):
                with self.database.authenticated(self.token_a) as (c, _):
                    c.execute(text(query))

    def test_disabled_membership_and_expired_session_fail_closed(self):
        self.connection.execute(text("UPDATE app.workspace_memberships SET status='revoked' WHERE user_id=:id"),
                                {"id": self.a["id"]})
        self.assert_api_error(401, lambda: self.auth.me(self.token_a))
        self.connection.execute(text("""UPDATE app.auth_sessions SET
            created_at=now()-interval '2 days',expires_at=now()-interval '1 day'
            WHERE token_hash=:hash"""), {"hash": token_hash(self.token_b)})
        self.assert_api_error(401, lambda: self.auth.me(self.token_b))

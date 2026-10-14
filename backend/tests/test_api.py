"""Offline tests: no PostgreSQL, Redis, external models or listening server."""

from dataclasses import replace
from unittest import TestCase
from unittest.mock import Mock

from fastapi.testclient import TestClient
from pydantic import ValidationError
from redis.exceptions import ConnectionError as RedisConnectionError

from backend.core.config import Settings
from backend.core.errors import ApiError
from backend.main import create_app
from backend.infrastructure.redis.rate_limiter import RateLimiter
from backend.modules.auth.schemas import RegisterInput
from backend.modules.sources.schemas import SourceCreate
from backend.core.security import hash_password, new_token, token_hash, valid_token, verify_password


HEADERS = {"Origin": "http://localhost:5173", "X-InterviewFlow-Request": "1"}


class SecurityTests(TestCase):
    def test_password_preserves_whitespace(self):
        encoded = hash_password(" twelve characters ")
        self.assertTrue(verify_password(" twelve characters ", encoded))
        self.assertFalse(verify_password("twelve characters", encoded))
        self.assertFalse(verify_password("x", encoded.replace("$32768$", "$1073741824$")))
        self.assertFalse(verify_password("x", "not-a-hash"))

    def test_token_format_and_digest(self):
        token = new_token()
        self.assertTrue(valid_token(token))
        self.assertFalse(valid_token(None))
        self.assertFalse(valid_token("x" * 44))
        self.assertEqual(len(token_hash(token)), 64)
        self.assertNotEqual(token, new_token())

    def test_source_validation_and_normalization(self):
        value = SourceCreate(title=" Title ", raw_text=" a\r\nb ", authorization_ack=True)
        self.assertEqual(value.title, "Title")
        self.assertEqual(value.raw_text, " a\nb ")
        for patch in ({"title": "\x00"}, {"raw_text": "  "}, {"authorization_ack": False},
                      {"owner_user_id": "untrusted"}, {"raw_text": "x" * 20001}):
            with self.assertRaises(ValidationError):
                SourceCreate(**({"title": "a", "raw_text": "b", "authorization_ack": True} | patch))

    def test_registration_normalizes_only_identity(self):
        value = RegisterInput(display_name=" Name ", email=" A@Example.com ", password=" password123 ")
        self.assertEqual(value.email, "a@example.com")
        self.assertEqual(value.password, " password123 ")

    def test_production_requires_https_and_restricted_role(self):
        config = Settings(db_password="test-only")
        config.validate()
        with self.assertRaises(ValueError):
            replace(config, db_user="postgres").validate()
        with self.assertRaises(ValueError):
            replace(config, environment="production").validate()
        production = replace(config, environment="production", allowed_origins=("https://example.test",))
        production.validate()
        self.assertTrue(production.secure_cookie)
        self.assertTrue(production.cookie_name.startswith("__Host-"))
        self.assertNotIn("test-only", repr(config))

    def test_redis_limits_and_outage(self):
        rates = RateLimiter(Settings())
        self.addCleanup(rates.close)
        rates.client = Mock()
        rates.client.eval.return_value = (2, 40)
        rates.check("login", "private@example.test", 2)
        self.assertNotIn("private@example.test", rates.client.eval.call_args.args[2])
        rates.client.eval.return_value = (3, 0)
        with self.assertRaises(ApiError) as raised:
            rates.check("login", "private@example.test", 2)
        self.assertEqual(raised.exception.status, 429)
        self.assertEqual(raised.exception.headers["Retry-After"], "1")
        rates.client.eval.side_effect = RedisConnectionError("secret connection")
        with self.assertRaises(ApiError) as raised:
            rates.check("login", "private@example.test", 2)
        self.assertEqual(raised.exception.status, 503)
        self.assertNotIn("secret", raised.exception.message)


class HttpTests(TestCase):
    def setUp(self):
        self.database = Mock()
        self.database.ping.return_value = True
        self.limiter = Mock()
        self.limiter.ping.return_value = True
        self.app = create_app(Settings(db_password="offline-test"), database=self.database, limiter=self.limiter)
        self.client = self.enterContext(TestClient(self.app, raise_server_exceptions=False))
        self.auth = Mock()
        self.app.state.auth = self.auth

    def test_health_headers_and_degraded_status(self):
        response = self.client.get("/health/ready")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers["cache-control"], "no-store")
        self.assertIn("x-request-id", response.headers)
        self.limiter.ping.side_effect = RuntimeError("secret")
        response = self.client.get("/health/ready")
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json()["redis"], "error")
        self.assertEqual(self.client.get("/health/live").status_code, 200)

    def test_learning_inputs_filter_validation_and_key_are_bounded(self):
        self.auth.me.return_value = {"id": "user"}
        service = Mock()
        service.overview.return_value = {"due": 0}
        service.reviews.return_value = {"items": []}
        service.questions.return_value = {"items": []}
        service.notes.return_value = {"items": []}
        self.app.state.learning = service
        self.assertEqual(self.client.get("/api/v1/learning/overview?search=%00").status_code, 422)
        self.assertEqual(self.client.get("/api/v1/learning/overview?company_id=bad").status_code, 422)
        self.assertEqual(self.client.get("/api/v1/learning/overview").status_code, 200)
        for path in ("/reviews?view=due&search=hello","/questions?tab=favorites",
                     "/notes?question_id=00000000-0000-0000-0000-000000000001"):
            self.assertEqual(self.client.get("/api/v1/learning"+path).status_code,200,path)
        response = self.client.post("/api/v1/learning/reviews", headers=HEADERS, json={
            "question_id":"00000000-0000-0000-0000-000000000001",
            "question_version_id":"00000000-0000-0000-0000-000000000002",
        })
        self.assertEqual(response.status_code, 422)  # durable key required
        service.write.assert_not_called()
        response = self.client.post("/api/v1/learning/reviews", headers=HEADERS | {
            "Idempotency-Key":"00000000-0000-0000-0000-000000000003",
        }, json={"question_id":"00000000-0000-0000-0000-000000000001",
                 "question_version_id":"00000000-0000-0000-0000-000000000002",
                 "owner_user_id":"untrusted"})
        self.assertEqual(response.status_code, 422)
        service.write.assert_not_called()

    def test_csrf_checks(self):
        for headers in ({}, HEADERS | {"Origin": "https://evil.test"},
                        HEADERS | {"Sec-Fetch-Site": "cross-site"},
                        {"Origin": HEADERS["Origin"]}):
            response = self.client.post("/api/v1/auth/logout", json={}, headers=headers)
            self.assertEqual(response.status_code, 403)
        self.auth.logout.assert_not_called()

    def test_logout_does_not_require_redis(self):
        self.limiter.check.side_effect = ApiError(503, "DOWN", "Unavailable")
        response = self.client.post("/api/v1/auth/logout", json={}, headers=HEADERS)
        self.assertEqual(response.status_code, 204)
        self.assertIn("Max-Age=0", response.headers["set-cookie"])
        self.auth.logout.assert_called_once()
        self.limiter.check.assert_not_called()

    def test_json_and_body_limits(self):
        response = self.client.post("/api/v1/auth/login", content="x", headers=HEADERS)
        self.assertEqual(response.status_code, 415)
        response = self.client.post("/api/v1/auth/login", json={"x": "x" * 140000}, headers=HEADERS)
        self.assertEqual(response.status_code, 413)
        response = self.client.post("/api/v1/auth/login", content=iter([b"x" * 70000, b"x" * 70000]),
                                    headers=HEADERS | {"Content-Type": "application/json"})
        self.assertEqual(response.status_code, 413)

    def test_validation_never_echoes_password(self):
        response = self.client.post("/api/v1/auth/register", json={
            "email": "invalid", "password": "secret", "display_name": "Name",
        }, headers=HEADERS)
        self.assertEqual(response.status_code, 422)
        self.assertNotIn("secret", response.text)
        self.auth.register.assert_not_called()

    def test_unauthorized_and_rate_failure(self):
        self.auth.me.side_effect = ApiError(401, "AUTH_REQUIRED", "请先登录")
        self.assertEqual(self.client.get("/api/v1/auth/me").status_code, 401)
        self.limiter.check.side_effect = ApiError(503, "RATE_SERVICE_UNAVAILABLE", "暂不可用")
        response = self.client.post("/api/v1/auth/login", json={
            "email": "a@example.test", "password": "wrong",
        }, headers=HEADERS)
        self.assertEqual(response.status_code, 503)
        self.auth.login.assert_not_called()

    def test_conflict_passes_through_without_draft_echo(self):
        self.app.state.sources = Mock()
        self.app.state.sources.update.side_effect = ApiError(409, "VERSION_CONFLICT", "重新加载")
        response = self.client.patch("/api/v1/sources/00000000-0000-0000-0000-000000000001",
            headers=HEADERS | {"Idempotency-Key": "00000000-0000-0000-0000-000000000002"},
            json={"title": "Title", "raw_text": "private draft", "row_version": 1})
        self.assertEqual(response.status_code, 409)
        self.assertNotIn("private draft", response.text)

import json
import asyncio
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, MagicMock
from uuid import uuid4

from pydantic import ValidationError

from backend.modules.study.schemas import StudyAnchor, StudySend, StudyResult
from backend.modules.study.runtime import completed_sections, streaming_sections, process_one
from backend.tests.test_study_database import RESULT
from backend.core.errors import ApiError
from backend.modules.study.routes import study_router


class StudyContractTests(TestCase):
    def test_stream_does_not_treat_json_examples_inside_body_as_fields(self):
        body = '示例 {"body":"文字", "title":"示例"}'
        content = json.dumps({"status": "answered", "sections": [
            {"title": "正文", "body": body, "evidence": [{"title": "不能显示"}]}]}, ensure_ascii=False)
        self.assertEqual(streaming_sections(content), '## 正文\n\n' + body)

    def test_stream_exposes_partial_body_before_section_is_complete(self):
        prefix = '{"sections":[{"title":"原理","body":"正在解释\\n第二行'
        self.assertEqual(streaming_sections(prefix), '## 原理\n\n正在解释\n第二行')
        self.assertEqual(streaming_sections(prefix+'\\u4'), '## 原理\n\n正在解释\n第二行')

    def test_stream_authorizes_before_returning_streaming_response(self):
        service = Mock()
        service.progress.return_value = {"status": "running", "available": True, "text": ""}
        router = study_router(SimpleNamespace(cookie_name="session"))
        endpoint = next(route.endpoint for route in router.routes if route.path.endswith("/stream"))
        request = SimpleNamespace(
            cookies={"session": "session-token"},
            app=SimpleNamespace(state=SimpleNamespace(study=service)),
        )
        job_id = uuid4()

        response = asyncio.run(endpoint(job_id, request))

        service.progress.assert_called_once_with("session-token", job_id)
        self.assertEqual(response.media_type, "text/event-stream")

    def test_stream_authorization_failure_happens_before_response_creation(self):
        service = Mock()
        service.progress.side_effect = ApiError(404, "RESOURCE_NOT_FOUND", "missing")
        router = study_router(SimpleNamespace(cookie_name="session"))
        endpoint = next(route.endpoint for route in router.routes if route.path.endswith("/stream"))
        request = SimpleNamespace(
            cookies={"session": "session-token"},
            app=SimpleNamespace(state=SimpleNamespace(study=service)),
        )
        job_id = uuid4()

        with self.assertRaises(ApiError):
            asyncio.run(endpoint(job_id, request))

        service.progress.assert_called_once_with("session-token", job_id)

    def test_stream_parser_exposes_only_complete_json_sections(self):
        start = '{"status":"answered","sections":[{"title":"first","body":"quoted \\\"text\\\"","kind":"explanation","evidence":[]}'
        self.assertEqual([item["title"] for item in completed_sections(start)], ["first"])
        complete = start + ',{"title":"second","body":"body","kind":"example","evidence":[]}'
        self.assertEqual([item["title"] for item in completed_sections(complete)], ["first", "second"])

    def test_unicode_selection_and_strict_consent(self):
        base = dict(question_id=uuid4(), question_version_id=uuid4(), anchor_kind="question_title",
                    start_cp=0, end_cp=2, selected_text="😀字")
        self.assertEqual(StudyAnchor(**base).end_cp, 2)
        for changes in ({"end_cp": 3}, {"selected_text": "\0字"}, {"answer_version_id": uuid4()}, {"unknown": 1}):
            with self.assertRaises(ValidationError): StudyAnchor(**{**base, **changes})
        with self.assertRaises(ValidationError):
            StudySend(row_version=1, preview_id=uuid4(), preview_hash="a"*64, consent="true")

    def test_citation_mode_and_output_limit(self):
        result = StudyResult.model_validate(RESULT)
        result.validate_evidence("grounded", {"E1"})
        for mode, labels in (("general", {"E1"}), ("grounded", set())):
            with self.assertRaises(ValueError): result.validate_evidence(mode, labels)
        general = StudyResult.model_validate({**RESULT, "mode": "general",
            "sections": [{**RESULT["sections"][0], "evidence": []}]})
        general.validate_evidence("general", set())
        with self.assertRaises(ValidationError):
            StudyResult.model_validate({**RESULT, "sections": [{**RESULT["sections"][0], "body": "x"*6001}]})

    def test_runtime_persistence_then_publication_and_unknown(self):
        engine, c, gateway = MagicMock(), Mock(), Mock()
        engine.begin.return_value.__enter__.return_value = c
        job = {"id": str(uuid4()), "lease_token": str(uuid4())}
        request = {**job, "mode": "grounded", "context": {"evidence": [{"label": "E1", "body": "source"}]}}
        c.scalar.side_effect = [job, request, True]
        gateway.call.return_value = (json.dumps(RESULT), {"total_tokens": 30})
        self.assertTrue(process_one(engine, gateway))
        self.assertEqual(gateway.call.call_count, 1)
        statements = [str(args[0]) for args, _ in c.execute.call_args_list]
        self.assertIn("SELECT app.publish_study(:id)", statements)
        c.reset_mock(); c.scalar.side_effect = [job, request, True]
        gateway.call.side_effect = ApiError(504, "MODEL_OUTCOME_UNKNOWN", "unknown")
        self.assertTrue(process_one(engine, gateway))
        persisted = c.scalar.call_args[0][1]
        self.assertEqual(persisted["e"], "MODEL_OUTCOME_UNKNOWN")
        self.assertNotIn("SELECT app.publish_study(:id)", [str(args[0]) for args, _ in c.execute.call_args_list])

    def test_saved_publication_recovery_never_calls_model(self):
        engine, c, gateway = MagicMock(), Mock(), Mock()
        engine.begin.return_value.__enter__.return_value = c
        c.scalar.return_value = {"id": str(uuid4()), "publish_only": True}
        self.assertTrue(process_one(engine, gateway))
        gateway.call.assert_not_called()

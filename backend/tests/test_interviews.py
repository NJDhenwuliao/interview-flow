"""Offline Unicode and rubric checks, no provider calls."""
import unittest
from unittest.mock import Mock
from uuid import uuid4

from pydantic import ValidationError

from backend.modules.interviews.schemas import EvaluationResult, validate_evaluation, TrainingEvaluationResult, validate_training_evaluation
from backend.tests import test_api as http_fixture


class InterviewSchemaTests(unittest.TestCase):
    def coaching(self, score=7.5):
        return {"overall_score": score, "overall_rationale": "主要概念正确，但没有解释原因和边界。",
                "assessments": [{"dimension": dimension, "state": "scored", "score": 7,
                    "basis": "answer_text" if dimension == "expression" else "model_knowledge",
                    "rationale": "方向正确，需补充核心条件。", "answer_evidence": [{"kind": "omission"}]}
                    for dimension in ("correctness", "coverage", "understanding", "tradeoffs", "expression")],
                "shortcomings": [{"issue": "缺少适用条件", "why": "条件决定结论是否成立", "improvement": "解释条件再给反例"}],
                "improved_answer": "我会先说明核心机制，再区分适用条件与例外，并结合例子解释。"}

    def test_training_scores_without_references_and_requires_coaching_below_eight(self):
        result = TrainingEvaluationResult.model_validate(self.coaching())
        validate_training_evaluation(result, "😀回答", set(), "concept")
        for patch in ({"shortcomings": []}, {"improved_answer": " "}, {"overall_score": True}, {"overall_score": 7.55}):
            with self.subTest(patch=patch), self.assertRaises(ValueError):
                TrainingEvaluationResult.model_validate({**self.coaching(), **patch})
        TrainingEvaluationResult.model_validate({**self.coaching(8), "shortcomings": [], "improved_answer": ""})

    def test_training_rejects_fabricated_reference_and_quote(self):
        value = self.coaching()
        value["assessments"][0].update(basis="reference", references=["E9"])
        with self.assertRaises(ValueError):
            validate_training_evaluation(TrainingEvaluationResult.model_validate(value), "回答", set(), "concept")
        value = self.coaching()
        value["assessments"][0]["answer_evidence"] = [{"kind": "quote", "start": 0, "end": 2, "quote": "伪造"}]
        with self.assertRaises(ValueError):
            validate_training_evaluation(TrainingEvaluationResult.model_validate(value), "回答", set(), "concept")

    def test_evaluation_has_room_for_five_dimensions(self):
        from backend.modules.interviews.runtime import InterviewRuntime
        runtime = InterviewRuntime(Mock(), {}, Mock())
        runtime.evidence = Mock(return_value=("bundle", []))
        runtime._model = Mock(return_value={"id": "call"})
        runtime.step = Mock()
        runtime.evaluation({"current_item": {"id": "i", "question_id": "q", "prompt_text": "题目", "depth": "basic"},
            "answer": {"body": "回答"}, "session": {"settings": {"target": {}}}, "history": [],
            "candidates": [{"question_id": "q", "kind": "concept"}]})
        self.assertEqual(runtime._model.call_args.args[4], 6000)

    def test_training_plan_uses_only_frozen_questions_without_model_call(self):
        from backend.modules.interviews.runtime import InterviewRuntime
        runtime = InterviewRuntime(Mock(), {}, Mock())
        runtime.step = Mock()
        runtime._model = Mock()
        runtime.plan({"session": {"question_limit": 1, "settings": {"target": {"topics": ["事务"]}}},
                      "candidates": [{"id": "b", "valid": True, "topics": []},
                                     {"id": "a", "valid": True, "topics": ["事务"]}]})
        runtime._model.assert_not_called()
        self.assertEqual(runtime.step.call_args.kwargs["items"][0]["candidate_id"], "a")
        self.assertEqual(runtime.step.call_args.kwargs["origin"], "training_rules")

    def assessment(self, **changes):
        value = {"dimension": "expression", "state": "scored", "score": 3,
                 "rationale": "组织清楚", "answer_evidence": [{"kind": "quote", "start": 0, "end": 2, "quote": "😀中"}]}
        return {**value, **changes}

    def test_unicode_quotes_use_code_points(self):
        r = EvaluationResult(assessments=[self.assessment()])
        validate_evaluation(r, "😀中文回答", set(), "concept")
        with self.assertRaises(ValueError):
            validate_evaluation(r, "另一份回答", set(), "concept")

    def test_no_technical_scores_without_reference(self):
        r = EvaluationResult(assessments=[self.assessment(dimension="correctness")])
        with self.assertRaises(ValueError):
            validate_evaluation(r, "😀中文回答", set(), "concept")

    def test_neutral_followup_and_no_fabricated_omission(self):
        r = EvaluationResult(assessments=[], suggested_action="follow_up", follow_up="你答错了，解释一下")
        validate_evaluation(r, "回答", set(), "concept")
        self.assertIn("适用条件", r.follow_up)
        r = EvaluationResult(assessments=[self.assessment(answer_evidence=[{"kind": "omission", "quote": "不存在"}])])
        with self.assertRaises(ValueError):
            validate_evaluation(r, "回答", set(), "concept")

    def test_unscored_is_not_zero_and_no_duplicate_dimensions(self):
        with self.assertRaises(ValidationError):
            EvaluationResult(assessments=[self.assessment(state="insufficient_evidence")])
        with self.assertRaises(ValidationError):
            EvaluationResult(assessments=[self.assessment(), self.assessment()])


class InterviewHttpTests(unittest.TestCase):
    setUp = http_fixture.HttpTests.setUp

    def test_commands_require_csrf_and_idempotency_and_reject_graph_input(self):
        sid = str(uuid4())
        self.auth.me.return_value = {"id": str(uuid4())}
        self.app.state.interviews = Mock()
        self.app.state.interviews.action.return_value = {"status": "preparing"}
        url = f"/api/v1/interviews/{sid}/prepare"
        payload = {"row_version": 1, "consent": True}
        self.assertEqual(self.client.post(url, json=payload).status_code, 403)
        self.assertEqual(self.client.post(url, json=payload, headers=http_fixture.HEADERS).status_code, 422)
        headers = {**http_fixture.HEADERS, "Idempotency-Key": str(uuid4())}
        self.assertEqual(self.client.post(url, json={**payload, "goto": "evaluate"}, headers=headers).status_code, 422)
        self.app.state.interviews.action.assert_not_called()
        self.assertEqual(self.client.post(url, json=payload, headers=headers).status_code, 202)
        self.assertEqual(self.app.state.interviews.action.call_args.args[2], "prepare")

    def test_read_routes_only_load_durable_data(self):
        self.app.state.interviews = Mock()
        self.app.state.interviews.detail.return_value = {"status": "waiting_user"}
        self.assertEqual(self.client.get(f"/api/v1/interviews/{uuid4()}").status_code, 200)
        self.app.state.interviews.action.assert_not_called()

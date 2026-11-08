"""Real PostgreSQL + real LangGraph + offline model replacement; fixture rollback."""
from contextlib import contextmanager
import json
import os
from threading import RLock
import unittest
from unittest.mock import patch
from uuid import uuid4

from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from backend.core.errors import ApiError
from backend.modules.extraction.schemas import ReviewInput, ExtractionResult
from backend.modules.interviews.runtime import process_one
from backend.modules.interviews.schemas import InterviewCreate, InterviewTarget, InterviewScope, InterviewAction, InterviewAnswer, InterviewDraft, ScopePreview
from backend.modules.interviews.service import InterviewService
from backend.modules.references.service import ReferenceService
from backend.modules.references.schemas import ReferenceInput
from backend.infrastructure.database.checkpoints import ScopedCheckpointSaver
from backend.modules.interviews.runtime import InterviewRuntime, ExecutionBlocked
from backend.tests import test_extraction_database as fixture
from backend.tests.test_extraction import RESULT
from backend.infrastructure.models.embedding_gateway import EmbeddingGateway
from backend.modules.model_configs.embedding_schemas import EmbeddingConfigInput
from backend.modules.retrieval.embedding_schemas import EmbeddingJobCreate
from backend.modules.model_configs.embedding_service import EmbeddingConfigService
from backend.modules.retrieval.embedding_jobs import EmbeddingJobService
from backend.modules.model_configs.schemas import ModelUpdate
from backend.modules.interviews.schemas import ModelBinding


class WorkerEngine:
    def __init__(self, c):
        self.c, self.lock = c, RLock()

    @contextmanager
    def begin(self):
        with self.lock, self.c.begin_nested():
            self.c.execute(text("SET LOCAL ROLE interviewflow_worker"))
            yield self.c
            self.c.execute(text("RESET ROLE"))


class FakeModel:
    def __init__(self, follow=False):
        self.calls, self.follow, self.fail = [], follow, None

    def call(self, config, messages, **kwargs):
        data = json.loads(messages[1]["content"])
        self.calls.append(data)
        if self.fail:
            raise ApiError(504, self.fail, "offline failure")
        if "candidates" in data:
            return json.dumps({"items": [{"candidate_id": q["id"], "depth": "principles", "reason": "匹配目标"}
                                        for q in data["candidates"][:data["question_limit"]]]}), {"total_tokens": 10}
        if "answer" in data:
            if data.get("rubric", {}).get("version") == "training_rubric_v2":
                from backend.tests.test_interviews import InterviewSchemaTests
                value = InterviewSchemaTests().coaching(getattr(self, "overall_score", 7.5))
                for assessment in value["assessments"]:
                    if data["evidence"] and assessment["dimension"] != "expression":
                        assessment.update(basis="reference", references=[data["evidence"][0]["label"]])
                value.update(suggested_action="follow_up" if self.follow else "next_question",
                             follow_up="请结合场景说明适用边界。" if self.follow else "")
                return json.dumps(value), {"total_tokens": 10}
            assessment = {"dimension": "expression", "state": "scored", "score": 3,
                "rationale": "表达明确", "answer_evidence": [{"kind": "quote", "start": 0, "end": len(data["answer"]),
                "quote": data["answer"]}]}
            if data["evidence"]:
                assessment["dimension"] = "correctness"
                assessment["references"] = [data["evidence"][0]["label"]]
            return json.dumps({"assessments": [assessment], "suggested_action": "follow_up" if self.follow else "next_question",
                "follow_up": "请详细解释" if self.follow else ""}), {"total_tokens": 10}
        return json.dumps({"suggestions": [{"text": "继续练习表达与适用条件",
                           "assessment_ids": [data["assessments"][0]["id"]]}]}), {"total_tokens": 10}


@unittest.skipUnless(os.getenv("INTERVIEWFLOW_DB_TEST") == "1", "Opt-in PostgreSQL tests")
class InterviewDatabaseTests(unittest.TestCase):
    setUp = fixture.ExtractionDatabaseTests.setUp
    create = fixture.ExtractionDatabaseTests.create
    worker = fixture.ExtractionDatabaseTests.worker
    finish = fixture.ExtractionDatabaseTests.finish
    ready = fixture.ExtractionDatabaseTests.ready
    assert_status = fixture.ExtractionDatabaseTests.assert_status

    def setup_interview(self, mode="simulation", followups=0, reference=False, hybrid=False):
        job = self.ready()
        self.jobs.review(self.ta, job["id"], ReviewInput(row_version=job["row_version"], action="approve",
                         result=ExtractionResult.model_validate(RESULT)))
        self.service = InterviewService(self.db)
        self.scope = InterviewScope(include_demo=True)
        refs = []
        if reference:
            self.refs = ReferenceService(self.db)
            self.ref = self.refs.save(self.ta, ReferenceInput(title="技术参考",
                raw_text="事务隔离用于并发控制。死锁排查需要分析锁依赖，查找等待环路。",
                authorization_ack=True, license_note="自编测试材料", is_demo=True), uuid4())
            refs = [self.ref["id"]]
        options = {}
        if hybrid:
            ec = EmbeddingConfigService(self.db, EmbeddingGateway(self.models.gateway.vault))
            self.embedding = ec.save(self.ta, EmbeddingConfigInput(name="离线3维",
                provider="openai_compatible", base_url="https://api.example.com/v1",
                model="offline-vector", dimensions=3, api_key="offline-key"))
            ej = EmbeddingJobService(self.db)
            jid = ej.create(self.ta, self.ref["id"], EmbeddingJobCreate(
                embedding_config_id=self.embedding["id"], config_version=1,
                source_row_version=self.ref["row_version"], consent=True), uuid4())["id"]
            while ej.detail(self.ta, jid)["status"] != "succeeded":
                claimed = self.worker("SELECT app.claim_embedding()")
                self.assertTrue(self.worker("SELECT app.finish_embedding(:id,:lease,CAST(:v AS jsonb),'{}',NULL)",
                    {"id": jid, "lease": claimed["lease_token"],
                     "v": json.dumps([[1, 0, 0] for _ in claimed["items"]])}))
            options = {"strategy": "hybrid", "embedding_config_id": self.embedding["id"],
                       "embedding_config_version": 1}
        scope = self.service.preview(self.ta, ScopePreview(scope=self.scope, reference_ids=refs, **options))
        payload = InterviewCreate(target=InterviewTarget(role="后端开发"), scope=self.scope,
            mode=mode, question_limit=1, followup_limit=followups, model_config_id=self.model["id"],
            model_config_version=self.model["row_version"], reference_ids=refs, scope_hash=scope["scope_hash"], **options)
        key = uuid4()
        self.s = self.service.create(self.ta, payload, key)
        self.assertEqual(self.s["id"], self.service.create(self.ta, payload, key)["id"])
        self.engine = WorkerEngine(self.c)
        self.fake = FakeModel()
        return self.s

    def action(self, kind, **kwargs):
        self.s = self.service.detail(self.ta, self.s["id"])
        self.s = self.service.action(self.ta, self.s["id"], kind, InterviewAction(row_version=self.s["row_version"], **kwargs), uuid4())
        return self.s

    def tick(self):
        return process_one(self.engine, self.fake)

    def start(self, mode="simulation", followups=0, reference=False):
        self.setup_interview(mode, followups, reference)
        # Existing tests below explicitly cover historical four-point sessions.
        self.c.execute(text("UPDATE app.interview_sessions SET policy_version='interview_policy_v1',rubric_version='interview_rubric_v1' WHERE id=:id"), {"id": self.s["id"]})
        self.action("prepare", consent=True)
        self.tick()
        self.s = self.service.detail(self.ta, self.s["id"])
        self.assertEqual(self.s["status"], "awaiting_confirmation")
        self.action("confirm", plan_hash=self.s["plan_hash"])
        self.tick()
        self.s = self.service.detail(self.ta, self.s["id"])
        self.assertEqual(self.s["status"], "waiting_user")

    def submit(self, text_body="😀我的回答"):
        self.s = self.service.detail(self.ta, self.s["id"])
        self.s = self.service.answer(self.ta, self.s["id"], self.s["current_item_id"],
             InterviewAnswer(row_version=self.s["row_version"], body=text_body), uuid4())

    def test_new_training_starts_without_plan_confirmation(self):
        self.setup_interview(mode="training")
        self.assertEqual(self.s["policy_version"], "training_policy_v1")
        self.assertEqual(self.s["maximum_chat_calls"], 2)
        self.action("prepare", consent=True)
        for _ in range(4):
            self.tick()
            self.s = self.service.detail(self.ta, self.s["id"])
            if self.s["status"] == "waiting_user":
                break
        self.assertEqual(self.s["status"], "waiting_user")
        self.assertEqual(self.s["plan_origin"], "training_rules")
        self.assertEqual(self.fake.calls, [])
        self.assertEqual(self.s["call_count"], 0)
        self.assertTrue(self.service.plan(self.ta, self.s["id"])["items"][0]["title"])

    def training_answer(self, reference=False, score=7.5):
        self.setup_interview(mode="training", reference=reference)
        self.fake.overall_score = score
        self.action("prepare", consent=True)
        for _ in range(3):
            self.tick()
            self.s = self.service.detail(self.ta, self.s["id"])
            if self.s["status"] == "waiting_user":
                break
        self.submit("事务隔离控制并发读写。")
        self.tick()
        self.tick()
        return self.service.items(self.ta, self.s["id"])["items"][0]["evaluations"][0]

    def test_training_without_references_scores_and_persists_coaching(self):
        evaluation = self.training_answer()
        self.assertEqual(evaluation["score_scale"], 10)
        self.assertEqual(evaluation["overall_score"], 7.5)
        self.assertTrue(evaluation["shortcomings"])
        self.assertTrue(evaluation["improved_answer"])
        self.assertEqual(len(evaluation["assessments"]), 5)
        self.assertTrue(all(a["score_scale"] == 10 and a["state"] == "scored" for a in evaluation["assessments"]))
        self.assertEqual(len(self.fake.calls), 1)  # Coaching is part of the same call.
        self.assert_status(404, lambda: self.service.items(self.tb, self.s["id"]))
        self.tick()
        self.assertEqual(self.service.report(self.ta, self.s["id"])["status"], "ready")

    def test_training_references_are_optional_assistance_and_revocation_hides_coaching(self):
        evaluation = self.training_answer(reference=True, score=8)
        self.assertTrue(any(a["basis"] == "reference" and a["references"] for a in evaluation["assessments"]))
        self.refs.remove(self.ta, self.ref["id"], self.ref["row_version"])
        self.assertEqual(self.service.items(self.ta, self.s["id"])["items"][0]["evaluations"], [])

    def test_database_rejects_low_score_without_improvement(self):
        self.setup_interview(mode="training")
        self.action("prepare", consent=True)
        self.tick(); self.tick()
        self.s = self.service.detail(self.ta, self.s["id"])
        self.submit()
        job = self.worker("SELECT app.claim_interview()")
        runtime = InterviewRuntime(self.engine, job, self.fake)
        runtime.evidence(runtime.read())
        invocation = runtime.rpc("interview_invocation", op="begin", data={"kind": "evaluation",
            "step_key": "evaluation:"+str(self.s["current_item_id"]), "input_hash": "f"*64, "model_snapshot": {}})
        from backend.tests.test_interviews import InterviewSchemaTests
        invalid = InterviewSchemaTests().coaching()
        invalid["score_scale"] = 10
        invalid["improved_answer"] = ""
        runtime.rpc("interview_invocation", op="finish", data={"id": invocation["id"], "status": "succeeded", "result": invalid, "usage": {}})
        with self.assertRaises(DBAPIError), self.c.begin_nested():
            runtime.step("evaluation", invocation_id=invocation["id"])

    def test_default_training_scope_matches_visible_demo_library(self):
        self.setup_interview()
        result=self.service.preview(self.ta,ScopePreview())
        self.assertGreaterEqual(result['candidate_count'],1)
        restricted=self.service.preview(self.ta,ScopePreview(scope=InterviewScope(include_demo=False)))
        self.assertEqual(restricted['candidate_count'],0)

    def test_full_graph_restart_and_simulation_feedback_gating(self):
        self.start()
        sid = self.s["id"]
        self.assertTrue({'ordinal', 'depth', 'state'} <= self.service.plan(self.ta, sid)["items"][0].keys())
        self.submit()
        self.tick()  # persist result + evaluation + checkpoint
        self.assertEqual(self.service.items(self.ta, sid)["items"][0]["evaluations"], [])
        self.tick()  # finish
        self.s = self.service.detail(self.ta, sid)
        self.assertEqual(self.s["status"], "completed")
        self.tick()  # independent report
        report = self.service.report(self.ta, sid)
        self.assertEqual(report["status"], "ready")
        self.assertEqual(report["facts"]["answered"], 1)
        self.assertEqual(len(self.fake.calls), 2)  # Planning is deterministic, only evaluation + report call models.
        self.assertEqual(len(self.service.items(self.ta, sid)["items"][0]["evaluations"]), 1)
        self.assertFalse(self.tick())
        # Graph and pending writes persisted across new Saver/runtime instances.
        self.assertGreater(self.c.scalar(text("SELECT count(*) FROM app.interview_checkpoints")), 0)
        self.assertGreater(self.c.scalar(text("SELECT count(*) FROM app.interview_checkpoint_writes")), 0)
        with self.assertRaises(DBAPIError), self.c.begin_nested():
            self.worker("SELECT count(*) FROM app.interview_checkpoints")
        self.assert_status(404, lambda: self.service.detail(self.tb, sid))

    def test_formal_answer_idempotency_and_draft_cas(self):
        self.start()
        sid, iid = self.s["id"], self.s["current_item_id"]
        first = self.service.draft(self.ta, sid, iid, InterviewDraft(body="草稿"))
        self.assert_status(409, lambda: self.service.draft(self.ta, sid, iid, InterviewDraft(body="过期草稿")))
        self.assertEqual(self.service.draft(self.ta, sid, iid)["body"], "草稿")
        key, payload = uuid4(), InterviewAnswer(row_version=self.s["row_version"], body="正式回答")
        self.service.answer(self.ta, sid, iid, payload, key)
        self.service.answer(self.ta, sid, iid, payload, key)
        self.assertEqual(self.c.scalar(text("SELECT count(*) FROM app.interview_answer_versions")), 1)
        self.assertEqual(self.service.draft(self.ta, sid, iid)["row_version"], 0)
        self.assert_status(409, lambda: self.service.answer(self.ta, sid, iid,
                           InterviewAnswer(row_version=payload.row_version, body="另一个回答"), key))

    def test_followup_limit_and_training_group_visibility(self):
        self.start("training", 1)
        self.fake.follow = True
        self.submit()
        self.tick()
        self.assertEqual(self.service.items(self.ta, self.s["id"])["items"][0]["evaluations"], [])
        self.tick()
        self.s = self.service.detail(self.ta, self.s["id"])
        self.assertEqual(self.s["current_item"]["kind"], "follow_up")
        self.submit("补充解释")
        self.tick()
        self.tick()
        self.assertEqual(self.service.detail(self.ta, self.s["id"])["status"], "completed")
        self.assertEqual(self.c.scalar(text("SELECT count(*) FROM app.interview_items")), 2)

    def test_unknown_does_not_recharge_and_can_continue(self):
        self.start()
        self.fake.fail = "MODEL_OUTCOME_UNKNOWN"
        self.submit()
        self.tick()
        self.assertEqual(self.service.detail(self.ta, self.s["id"])["status"], "blocked")
        calls = len(self.fake.calls)
        self.assertFalse(self.tick())
        self.assertEqual(len(self.fake.calls), calls)
        self.action("continue")
        self.tick()
        self.tick()  # no evaluations, deterministic report
        self.assertEqual(self.service.report(self.ta, self.s["id"])["status"], "partial")
        self.assertEqual(len(self.fake.calls), calls)

    def test_pause_fences_old_lease_and_resume_without_call(self):
        self.start()
        self.submit()
        job = self.worker("SELECT app.claim_interview()")
        self.action("pause")
        with self.assertRaises(DBAPIError), self.c.begin_nested():
            self.worker("SELECT app.interview_checkpoint(:r,:l,'get',CAST(:d AS jsonb))", {
                "r": job["run_id"], "l": job["lease"], "d": json.dumps({"thread_id": job["thread_id"]})})
        self.action("resume")
        self.tick()
        self.assertEqual(len(self.fake.calls), 2)

    def test_scope_defaults_and_delete_cleanup(self):
        self.setup_interview()
        preview = self.service.preview(self.ta, ScopePreview())
        self.assertEqual(preview["candidate_count"], 0)  # fixture is demonstrative
        self.action("prepare", consent=True)
        self.tick()
        self.s = self.service.detail(self.ta, self.s["id"])
        self.service.remove(self.ta, self.s["id"], self.s["row_version"])
        self.tick()  # maintenance still runs without a model job
        self.assert_status(404, lambda: self.service.detail(self.ta, self.s["id"]))
        self.assertEqual(self.c.scalar(text("SELECT count(*) FROM app.interview_checkpoints")), 0)

    def test_keyword_bundle_and_reference_revocation_hide_report(self):
        self.start(reference=True)
        self.submit()
        self.tick()
        count = self.c.scalar(text("SELECT count(*) FROM app.interview_evidence_chunks"))
        self.assertGreater(count, 0)
        self.tick()
        self.tick()
        self.assertIsNotNone(self.service.report(self.ta, self.s["id"])["report"])
        self.refs.remove(self.ta, self.ref["id"], self.ref["row_version"])
        self.assertIsNone(self.service.report(self.ta, self.s["id"])["report"])
        self.assertEqual(self.service.items(self.ta, self.s["id"])["items"][0]["evaluations"], [])

    def test_checkpoint_scope_list_and_private_payload(self):
        self.start()
        self.submit()
        job = self.worker("SELECT app.claim_interview()")
        saver = ScopedCheckpointSaver(self.engine, job["run_id"], job["lease"], job["thread_id"])
        saved = saver.get_tuple({"configurable": {"thread_id": job["thread_id"]}})
        self.assertIsNotNone(saved)
        self.assertTrue(list(saver.list(None, limit=3)))
        serialized = json.dumps(saved.checkpoint)
        for forbidden in ("key_ciphertext", "我的回答", "offline-only-key"):
            self.assertNotIn(forbidden, serialized)
        with self.assertRaises(ValueError):
            saver.get_tuple({"configurable": {"thread_id": str(uuid4())}})
        with self.assertRaises(DBAPIError), self.c.begin_nested():
            self.worker("SELECT app.interview_checkpoint(:r,:l,'get',CAST(:d AS jsonb))", {
                "r": job["run_id"], "l": job["lease"], "d": json.dumps({"thread_id": str(uuid4())})})

    def test_saved_result_survives_publish_failure_without_model_recall(self):
        self.start()
        self.submit()
        job = self.worker("SELECT app.claim_interview()")
        runtime = InterviewRuntime(self.engine, job, self.fake)
        original_step = runtime.step
        def fail_publish(op, **data):
            if op == "evaluation":
                raise RuntimeError("injected publication failure")
            return original_step(op, **data)
        runtime.step = fail_publish
        with self.assertRaises(RuntimeError):
            runtime.evaluation(runtime.read())
        self.assertEqual(len(self.fake.calls), 2)
        self.c.execute(text("UPDATE app.interview_runs SET lease_until=now()-interval '1 minute' WHERE id=:id"), {"id": job["run_id"]})
        self.tick()
        self.assertEqual(len(self.fake.calls), 2)
        self.assertEqual(self.c.scalar(text("SELECT count(*) FROM app.interview_evaluations")), 1)

    def test_expired_started_invocation_blocks_and_late_result_is_audit_only(self):
        self.start()
        self.submit()
        job = self.worker("SELECT app.claim_interview()")
        runtime = InterviewRuntime(self.engine, job, self.fake)
        attempt = runtime.rpc("interview_invocation", op="begin", data={"kind": "evaluation", "step_key": "evaluation:"+str(self.s["current_item_id"]),
            "input_hash": "0"*64, "model_snapshot": {"model": "offline"}})
        self.c.execute(text("UPDATE app.interview_runs SET lease_until=now()-interval '1 minute' WHERE id=:id"), {"id": job["run_id"]})
        self.assertFalse(self.tick())
        self.assertEqual(self.service.detail(self.ta, self.s["id"])["status"], "blocked")
        late = runtime.rpc("interview_invocation", op="finish", data={"id": attempt["id"], "status": "succeeded", "result": {}, "usage": {}})
        self.assertEqual(late["status"], "succeeded")
        self.assertEqual(self.c.scalar(text("SELECT count(*) FROM app.interview_evaluations")), 0)

    def test_source_withdrawal_and_delete_complete_session_remove_private_content(self):
        self.start()
        self.submit()
        self.tick()
        self.tick()
        self.tick()
        self.sources.remove(self.ta, self.source["id"], self.source["row_version"])
        data = self.service.items(self.ta, self.s["id"])["items"][0]
        self.assertFalse(data["available"])
        self.assertEqual(data["prompt_text"], "")
        self.assertEqual(data["evaluations"], [])
        self.assertIsNone(self.service.report(self.ta, self.s["id"])["report"])
        s = self.service.detail(self.ta, self.s["id"])
        self.service.remove(self.ta, s["id"], s["row_version"])
        self.tick()
        for table in ("interview_answer_versions", "interview_items", "interview_reports",
                      "interview_assessments", "interview_checkpoint_writes"):
            self.assertEqual(self.c.scalar(text(f"SELECT count(*) FROM app.{table}")), 0)
        self.assertEqual(self.c.scalar(text("SELECT count(*) FROM app.target_profiles WHERE profile_kind='session_target'")), 0)

    def test_no_answers_finish_has_fact_report_without_model_fee(self):
        self.setup_interview()
        self.action("finish")
        self.tick()
        result = self.service.report(self.ta, self.s["id"])
        self.assertEqual(result["status"], "partial")
        self.assertEqual(result["facts"]["answered"], 0)
        self.assertEqual(self.fake.calls, [])

    def test_completed_domain_without_checkpoint_recovers_and_releases_lease(self):
        self.start()
        self.submit()
        self.tick()
        job = self.worker("SELECT app.claim_interview()")
        runtime = InterviewRuntime(self.engine, job, self.fake)
        self.assertTrue(runtime.advance(runtime.read()))  # domain published, graph not saved
        with self.assertRaises(ExecutionBlocked):
            runtime.step("ask", step_key="forbidden", hash="0"*64)
        self.c.execute(text("UPDATE app.interview_runs SET lease_until=now()-interval '1 minute' WHERE id=:id"),
                       {"id": job["run_id"]})
        self.tick()
        self.tick()  # independent report may sort first when fixture timestamps tie
        self.assertEqual(self.c.scalar(text("SELECT status FROM app.interview_runs WHERE id=:id"),
                                       {"id": job["run_id"]}), "done")
        self.assertEqual(len(self.fake.calls), 3)
        self.assertEqual(self.service.report(self.ta, self.s["id"])["status"], "ready")

    def test_report_publish_before_done_recovers_without_recharge(self):
        self.start()
        self.submit()
        self.tick()
        self.tick()
        original = InterviewRuntime.step
        def crash(runtime, op, **data):
            if op == "done":
                raise RuntimeError("simulated worker crash")
            return original(runtime, op, **data)
        with patch.object(InterviewRuntime, "step", crash), self.assertRaises(RuntimeError):
            self.tick()
        self.assertEqual(self.service.report(self.ta, self.s["id"])["status"], "ready")
        self.c.execute(text("UPDATE app.interview_runs SET lease_until=now()-interval '1 minute' WHERE stage='report'"))
        self.tick()
        self.assertEqual(len(self.fake.calls), 3)
        self.assertEqual(self.c.scalar(text("SELECT count(*) FROM app.interview_reports")), 1)

    def test_disabled_chat_does_not_prevent_fact_only_report(self):
        self.setup_interview()
        self.models.save(self.ta, ModelUpdate(name="暂停模型", enabled=False, row_version=1), self.model["id"])
        self.action("finish")
        self.tick()
        self.assertEqual(self.service.report(self.ta, self.s["id"])["status"], "partial")
        self.assertEqual(self.fake.calls, [])

    def test_configuration_change_blocks_plan_and_rebind_retries_correct_stage(self):
        self.setup_interview()
        self.action("prepare", consent=True)
        changed = self.models.save(self.ta, ModelUpdate(name="新版本", row_version=1), self.model["id"])
        self.tick()
        self.assertEqual(self.service.detail(self.ta, self.s["id"])["blocked_stage"], "plan")
        self.assertEqual(self.fake.calls, [])
        current = self.service.detail(self.ta, self.s["id"])
        self.service.action(self.ta, current["id"], "rebind", ModelBinding(row_version=current["row_version"],
            consent=True, model_config_id=changed["id"], model_config_version=changed["row_version"]), uuid4())
        self.action("retry", consent=True)
        self.tick()
        self.assertEqual(self.service.detail(self.ta, self.s["id"])["status"], "awaiting_confirmation")
        self.assertEqual(len(self.fake.calls), 1)

    def test_withdrawn_question_before_report_is_never_sent_to_model(self):
        self.start()
        self.submit()
        self.tick()
        self.tick()
        self.sources.remove(self.ta, self.source["id"], self.source["row_version"])
        self.tick()
        self.assertEqual(len(self.fake.calls), 2)
        self.assertEqual(self.service.report(self.ta, self.s["id"])["status"], "failed")

    def test_configuration_changed_immediately_before_model_blocks_without_call(self):
        self.start()
        self.submit()
        job = self.worker("SELECT app.claim_interview()")
        self.models.save(self.ta, ModelUpdate(name="改版", row_version=1), self.model["id"])
        runtime = InterviewRuntime(self.engine, job, self.fake)
        with self.assertRaises(ExecutionBlocked):
            runtime.evaluation(runtime.read())
        self.assertEqual(len(self.fake.calls), 1)

    def test_hybrid_fixed_bundle_checks_dimensions_and_is_reused(self):
        self.setup_interview(reference=True, hybrid=True)
        self.action("prepare", consent=True)
        self.tick()
        self.s = self.service.detail(self.ta, self.s["id"])
        self.action("confirm", plan_hash=self.s["plan_hash"])
        self.tick()
        self.submit()
        job = self.worker("SELECT app.claim_interview()")
        class FakeEmbedding:
            calls = 0
            def embed(self, config, values):
                self.calls += 1
                return [[1, 0, 0]], {"total_tokens": 5}
        embeddings = FakeEmbedding()
        runtime = InterviewRuntime(self.engine, job, self.fake, embeddings)
        snap = runtime.read()
        with self.assertRaises(ExecutionBlocked):
            runtime.rpc("interview_retrieve", item=snap["current_item"]["id"], query="'事务'", vector="[1,0]")
        first = runtime.evidence(snap)
        second = runtime.evidence(runtime.read())
        self.assertEqual(first, second)
        self.assertTrue(first[1])
        self.assertEqual(first[0]["effective_strategy"], "hybrid")
        self.assertEqual(embeddings.calls, 1)
        runtime.evaluation(runtime.read())
        self.assertEqual(embeddings.calls, 1)

    def test_api_cannot_probe_other_users_item_visibility(self):
        self.start()
        with self.db.authenticated(self.tb) as (c, _):
            self.assertFalse(c.scalar(text("SELECT app.interview_item_visible(:id)"),
                                      {"id": self.s["current_item_id"]}))

    def test_time_limit_prevents_further_followups(self):
        self.start(followups=2)
        self.fake.follow = True
        self.submit()
        self.tick()
        self.c.execute(text("UPDATE app.interview_sessions SET started_at=now()-interval '2 hours' WHERE id=:id"),
                       {"id": self.s["id"]})
        self.tick()
        finished = self.service.detail(self.ta, self.s["id"])
        self.assertEqual(finished["status"], "completed")
        self.assertEqual(finished["end_reason"], "time_limit")

    def test_pausing_an_inflight_call_recovers_saved_result_without_recharge(self):
        self.start()
        self.submit()
        job = self.worker("SELECT app.claim_interview()")
        runtime = InterviewRuntime(self.engine, job, self.fake)
        runtime.evidence(runtime.read())
        snapshot = runtime.read()
        class InFlightModel:
            def call(inner, *args, **kwargs):
                self.action("pause")
                return self.fake.call(*args, **kwargs)
        runtime.gateway = InFlightModel()
        with self.assertRaises(ExecutionBlocked):
            runtime.evaluation(snapshot)
        self.assertEqual(self.service.detail(self.ta, self.s["id"])["status"], "paused")
        self.action("resume")
        self.tick()  # saved result can publish on the new lease without a second call
        self.assertEqual(len(self.fake.calls), 2)
        self.assertEqual(self.c.scalar(text("SELECT count(*) FROM app.interview_evaluations")), 1)

    def test_report_failure_retries_only_report_and_keeps_evaluations(self):
        self.start()
        self.submit()
        self.tick()
        self.tick()
        self.fake.fail = "MODEL_OUTCOME_UNKNOWN"
        self.tick()
        self.assertEqual(self.service.report(self.ta, self.s["id"])["status"], "failed")
        self.assertEqual(self.service.detail(self.ta, self.s["id"])["status"], "completed")
        self.assertEqual(self.c.scalar(text("SELECT count(*) FROM app.interview_evaluations")), 1)
        self.assertFalse(self.tick())
        self.fake.fail = None
        self.action("report_retry", consent=True)
        self.tick()
        self.assertEqual(len(self.fake.calls), 4)
        self.assertEqual(self.service.report(self.ta, self.s["id"])["status"], "ready")

    def test_completed_failed_report_can_rebind_changed_chat_model(self):
        self.start()
        self.submit()
        self.tick()
        self.tick()
        changed = self.models.save(self.ta, ModelUpdate(name="汇总模型新版", row_version=1), self.model["id"])
        self.tick()
        self.assertEqual(self.service.report(self.ta, self.s["id"])["status"], "failed")
        current = self.service.detail(self.ta, self.s["id"])
        self.service.action(self.ta, current["id"], "rebind", ModelBinding(
            row_version=current["row_version"], consent=True, model_config_id=changed["id"],
            model_config_version=changed["row_version"]), uuid4())
        self.action("report_retry", consent=True)
        self.tick()
        self.assertEqual(self.service.report(self.ta, self.s["id"])["status"], "ready")
        self.assertEqual(len(self.fake.calls), 3)

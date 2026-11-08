"""Real PostgreSQL library regression; inherited extraction fixtures remain rollback-only."""
import os
import unittest
from uuid import uuid4

from sqlalchemy import text

from backend.modules.extraction.schemas import ExtractionResult, ReviewInput
from backend.modules.library.schemas import LibraryFilter, QuestionEdit, ClassificationEdit, MergeInput, TermCreate, WithdrawInput
from backend.modules.sources.schemas import SourceCreate, SourceUpdate
from backend.modules.library.service import LibraryService
from backend.tests import test_extraction_database as fixtures
from backend.tests.test_extraction import RESULT, SOURCE


@unittest.skipUnless(os.getenv("INTERVIEWFLOW_DB_TEST") == "1", "Opt-in real PostgreSQL tests")
class LibraryDatabaseTests(unittest.TestCase):
    def test_source_images_include_document_attachments_without_segment_asset(self):
        _, questions = self.published()
        qid = questions[0]["id"]
        source = self.library.detail(self.ta, qid)["sources"][0]
        self.assertIsNone(source["asset_id"])
        aid = self.c.scalar(text("""INSERT INTO app.assets(workspace_id,owner_user_id,storage_backend,
          object_key,mime_type,byte_size,sha256,width,height,scan_state)
          VALUES(:w,:u,'local',:key,'image/png',10,:hash,2,2,'clean') RETURNING id"""),
          {"w": self.a["workspace_id"], "u": self.a["id"], "key": str(uuid4()), "hash": "a"*64})
        self.c.execute(text("""INSERT INTO app.document_asset_links(workspace_id,document_version_id,asset_id,ordinal,role)
          VALUES(:w,:v,:a,0,'original')"""), {"w": self.a["workspace_id"], "v": source["document_version_id"], "a": aid})
        self.assertEqual(self.library.sources(self.ta, qid, 1)["items"][0]["images"],
                         [{"asset_id": str(aid), "ordinal": 0}])
        self.assert_status(404, lambda: self.library.sources(self.tb, qid, 1))

    create = fixtures.ExtractionDatabaseTests.create
    worker = fixtures.ExtractionDatabaseTests.worker
    finish = fixtures.ExtractionDatabaseTests.finish
    ready = fixtures.ExtractionDatabaseTests.ready
    assert_status = fixtures.ExtractionDatabaseTests.assert_status

    def setUp(self):
        fixtures.ExtractionDatabaseTests.setUp(self)
        self.library = LibraryService(self.db)

    def published(self):
        job = self.ready()
        self.jobs.review(self.ta, job["id"], ReviewInput(row_version=job["row_version"],
            action="approve", result=ExtractionResult.model_validate(RESULT)))
        return job, self.library.list(self.ta, LibraryFilter())["items"]

    def test_library_edit_history_idempotency(self):
        _, questions = self.published()
        q = questions[0]
        self.assertTrue(q['source_titles'])
        self.assertEqual(q['source_titles'][0]['title'],self.source['title'])
        light = self.library.detail(self.ta, q["id"], include_sources=False)
        self.assertEqual(light["title"], q["title"])
        self.assertEqual(light["sources"], [])
        original = self.library.detail(self.ta, q["id"])["sources"][0]["raw_question"]
        edit = QuestionEdit(row_version=q["row_version"], title="标准题修正版", question_kind="scenario",
                            topic_labels=["事务", "数据库", "事务"], reason="统一学习表述")
        key = uuid4()
        new = self.library.edit(self.ta, q["id"], edit, key)
        self.assertEqual(self.library.edit(self.ta, q["id"], edit, key)["version_no"], 2)
        self.assertEqual(new["topic_labels"], ["事务", "数据库"])
        self.assert_status(409, lambda: self.library.edit(self.ta, q["id"], edit, uuid4()))
        self.assertEqual(self.library.detail(self.ta, q["id"])["sources"][0]["raw_question"], original)
        self.assertEqual(len(self.library.history(self.ta, q["id"], 1)["items"]), 1)
        self.assertEqual(self.library.list(self.ta, LibraryFilter(topic="事务"))["total"], 1)
        self.assert_status(404, lambda: self.library.detail(self.tb, q["id"]))

    def test_library_classification_and_unknown(self):
        _, questions = self.published()
        q = questions[0]
        detail = self.library.detail(self.ta, q["id"])
        source = detail["sources"][0]
        co = self.library.create_term(self.ta, TermCreate(kind="company", name="规范公司"))
        role = self.library.create_term(self.ta, TermCreate(kind="role", name="后端开发"))
        payload = ClassificationEdit(row_version=q["row_version"], occurrence_id=source["occurrence_id"],
            classification_version=source["classification_version"], company_id=co["id"], role_id=role["id"],
            employment="internship", recruitment="campus", reason="人工核对")
        key = uuid4()
        self.library.classify(self.ta, q["id"], payload, key)
        self.library.classify(self.ta, q["id"], payload, key)
        self.assertEqual(self.library.list(self.ta, LibraryFilter(company_id=co["id"], role_id=role["id"],
            employment="internship", recruitment="campus", demo=True, origin="directly_asked"))["total"], 1)
        self.assertEqual(self.library.list(self.ta, LibraryFilter(employment="unknown"))["total"], 1)
        self.assertEqual(self.library.list(self.ta, LibraryFilter(employment="regular"))["total"], 0)
        self.assertEqual(self.library.terms(self.tb), [])
        self.assert_status(409, lambda: self.library.classify(self.ta, q["id"], payload, uuid4()))

    def test_library_merge_survives_original_source_delete(self):
        _, first = self.published()
        original_source = self.source
        self.source = self.sources.create(self.ta, SourceCreate(title="另一份证据", raw_text=SOURCE+"补充",
            is_demo=True, authorization_ack=True), uuid4())
        _, all_questions = self.published()
        q = first[0]
        candidates = self.library.duplicates(self.ta, q["id"])["items"]
        self.assertEqual(len(candidates), 1)
        candidate = candidates[0]
        payload = MergeInput(row_version=q["row_version"], source_question_id=candidate["id"],
                             source_row_version=candidate["row_version"], reason="人工确认同题")
        key = uuid4()
        self.library.merge(self.ta, q["id"], payload, key)
        self.library.merge(self.ta, q["id"], payload, key)
        self.assertEqual(self.library.list(self.ta, LibraryFilter())["total"], len(all_questions)-1)
        self.assertEqual(len(self.library.detail(self.ta, q["id"])["sources"]), 2)
        self.sources.remove(self.ta, original_source["id"], original_source["row_version"])
        detail = self.library.detail(self.ta, q["id"])
        self.assertEqual(len(detail["sources"]), 1)
        self.assertEqual(str(detail["sources"][0]["document_id"]), str(self.source["id"]))
        with self.db.authenticated(self.ta) as (c, _):
            self.assertEqual(c.scalar(text("SELECT count(*) FROM app.questions WHERE id=:id"), {"id": q["id"]}), 1)

    def test_list_counts_all_sources_while_filtering_matching_sources(self):
        _, first = self.published()
        target = first[0]
        self.source = self.sources.create(self.ta, SourceCreate(title="非演示来源", raw_text=SOURCE+"补充来源",
            authorization_ack=True), uuid4())
        self.published()
        other = self.library.duplicates(self.ta, target["id"])["items"][0]
        self.library.merge(self.ta, target["id"], MergeInput(row_version=target["row_version"],
            source_question_id=other["id"], source_row_version=other["row_version"], reason="确认同题"), uuid4())
        for demo in (True, False):
            result = self.library.list(self.ta, LibraryFilter(demo=demo))
            item = next(q for q in result["items"] if q["id"] == target["id"])
            self.assertEqual(item["source_count"], 2)
            self.assertEqual(item["matched_source_count"], 1)
            self.assertFalse(item["is_demo"])
        all_sources = self.library.list(self.ta, LibraryFilter())
        item = next(q for q in all_sources["items"] if q["id"] == target["id"])
        self.assertEqual(item["matched_source_count"], 2)
        last_page = self.library.list(self.ta, LibraryFilter(page=2))
        self.assertEqual(last_page["total"], all_sources["total"])
        self.assertEqual(last_page["items"], [])
        self.assertEqual(self.library.list(self.tb, LibraryFilter())["total"], 0)

    def test_library_withdraw_then_reextract(self):
        job, questions = self.published()
        current = self.jobs.detail(self.ta, job["id"])
        payload = WithdrawInput(row_version=current["row_version"], reason="发现原文误读")
        self.jobs.withdraw(self.ta, job["id"], payload)
        self.jobs.withdraw(self.ta, job["id"], payload)
        self.assertEqual(self.library.list(self.ta, LibraryFilter())["total"], 0)
        self.assert_status(404, lambda: self.library.detail(self.ta, questions[0]["id"]))
        self.create()

    def test_source_duplicate_prompt_is_private_and_optional(self):
        payload = SourceCreate(title="标题不同但正文相同", raw_text=SOURCE, authorization_ack=True)
        self.assert_status(409, lambda: self.sources.create(self.ta, payload, uuid4()))
        self.assertEqual(len(self.sources.duplicates(self.ta, SOURCE)["items"]), 1)
        self.assertEqual(self.sources.duplicates(self.tb, SOURCE)["items"], [])
        self.sources.create(self.tb, payload, uuid4())
        payload = payload.model_copy(update={"allow_duplicate": True})
        key = uuid4()
        duplicate = self.sources.create(self.ta, payload, key)
        self.assertEqual(self.sources.create(self.ta, payload, key)["id"], duplicate["id"])

    def test_filters_do_not_cross_different_sources(self):
        _, first = self.published()
        self.source = self.sources.create(self.ta, SourceCreate(title="第二场", raw_text=SOURCE+"第二场",
            authorization_ack=True), uuid4())
        self.published()
        q = first[0]
        candidate = self.library.duplicates(self.ta, q["id"])["items"][0]
        co = self.library.create_term(self.ta, TermCreate(kind="company", name="A"))
        role = self.library.create_term(self.ta, TermCreate(kind="role", name="B"))
        for target, company, role_id in ((q, co["id"], None), (candidate, None, role["id"])):
            src = self.library.detail(self.ta, target["id"])["sources"][0]
            self.library.classify(self.ta, target["id"], ClassificationEdit(row_version=target["row_version"],
                occurrence_id=src["occurrence_id"], classification_version=1, company_id=company,
                role_id=role_id, reason="测试分类"), uuid4())
        q = self.library.detail(self.ta, q["id"])
        candidate = self.library.detail(self.ta, candidate["id"])
        self.library.merge(self.ta, q["id"], MergeInput(row_version=q["row_version"],
            source_question_id=candidate["id"], source_row_version=candidate["row_version"], reason="相同题干"), uuid4())
        self.assertEqual(self.library.list(self.ta, LibraryFilter(company_id=co["id"]))["total"], 1)
        self.assertEqual(self.library.list(self.ta, LibraryFilter(role_id=role["id"]))["total"], 1)
        self.assertEqual(self.library.list(self.ta, LibraryFilter(company_id=co["id"], role_id=role["id"]))["total"], 0)

    def test_library_rejects_other_users_terms_and_edits(self):
        _, questions = self.published()
        q = questions[0]
        source = self.library.detail(self.ta, q["id"])["sources"][0]
        private = self.library.create_term(self.tb, TermCreate(kind="company", name="B的私人公司"))
        payload = ClassificationEdit(row_version=q["row_version"], occurrence_id=source["occurrence_id"],
            classification_version=1, company_id=private["id"], reason="不得跨空间")
        self.assert_status(422, lambda: self.library.classify(self.ta, q["id"], payload, uuid4()))
        self.assert_status(404, lambda: self.library.edit(self.tb, q["id"], QuestionEdit(
            row_version=q["row_version"], title="篡改", question_kind="concept", reason="越权"), uuid4()))
        self.assert_status(404, lambda: self.library.history(self.tb, q["id"], 1))
        self.assert_status(404, lambda: self.library.duplicates(self.tb, q["id"]))

    def test_library_merge_refuses_different_title_and_stale_version(self):
        _, questions = self.published()
        first, second = questions
        self.assert_status(422, lambda: self.library.merge(self.ta, first["id"], MergeInput(
            row_version=first["row_version"], source_question_id=second["id"],
            source_row_version=second["row_version"], reason="不同题不可合并"), uuid4()))
        self.assert_status(409, lambda: self.library.merge(self.ta, first["id"], MergeInput(
            row_version=first["row_version"]+100, source_question_id=second["id"],
            source_row_version=second["row_version"], reason="旧版本"), uuid4()))
        self.assertEqual(self.library.list(self.ta, LibraryFilter())["total"], 2)

    def test_library_history_and_versions_cannot_be_overwritten(self):
        from sqlalchemy.exc import DBAPIError
        _, questions = self.published()
        q = questions[0]
        self.library.edit(self.ta, q["id"], QuestionEdit(row_version=q["row_version"],
            title="新题干", question_kind="concept", reason="人工修正"), uuid4())
        for table in ("question_changes", "occurrence_classifications", "library_terms"):
            with self.assertRaises(DBAPIError):
                with self.db.authenticated(self.ta) as (c, _):
                    c.execute(text(f"DELETE FROM app.{table}"))
        versions = self.c.scalar(text("SELECT count(*) FROM app.question_versions WHERE question_id=:q"), {"q": q["id"]})
        self.assertEqual(versions, 2)

    def test_library_literal_search_and_stable_pagination(self):
        # One source, 24 questions. This is fixture publication, not a paid call.
        self.c.execute(text("SET LOCAL plan_cache_mode='force_generic_plan'"))
        raw = "\n".join(f"测试题{i}：100%_匹配？" for i in range(24))
        self.source = self.sources.create(self.ta, SourceCreate(title="分页样本", raw_text=raw,
            authorization_ack=True, is_demo=True), uuid4())
        result = {"is_interview": True, "cases": [{"rounds": [{"questions": [
            {"text": line, "evidence": line} for line in raw.splitlines()]}]}]}
        jid = self.create()
        claim = self.worker("SELECT app.claim_extraction()")
        self.finish(claim, result)
        job = self.jobs.detail(self.ta, jid)
        self.jobs.review(self.ta, jid, ReviewInput(row_version=job["row_version"], action="approve",
                                                  result=ExtractionResult.model_validate(result)))
        # Match the API's actual query budget, also with a cached generic plan.
        self.c.execute(text("SET LOCAL statement_timeout='10s'"))
        one = self.library.list(self.ta, LibraryFilter(search="%_", page=1))
        two = self.library.list(self.ta, LibraryFilter(search="%_", page=2))
        self.assertEqual(one["total"], 24)
        self.assertEqual(len(one["items"]), 20)
        self.assertEqual(len(two["items"]), 4)
        self.assertFalse({q["id"] for q in one["items"]} & {q["id"] for q in two["items"]})
        self.assertEqual(one["items"], self.library.list(self.ta, LibraryFilter(search="%_", page=1))["items"])

    def test_merged_question_can_be_edited_after_initial_source_removed(self):
        job, questions = self.published()
        initial_source = self.source
        target = questions[0]
        self.source = self.sources.create(self.ta, SourceCreate(title="另一条来源", raw_text=SOURCE+"第三场",
            authorization_ack=True), uuid4())
        self.published()
        other = self.library.duplicates(self.ta, target["id"])["items"][0]
        self.library.merge(self.ta, target["id"], MergeInput(row_version=target["row_version"],
            source_question_id=other["id"], source_row_version=other["row_version"], reason="同题"), uuid4())
        self.sources.remove(self.ta, initial_source["id"], initial_source["row_version"])
        current = self.library.detail(self.ta, target["id"])
        self.library.edit(self.ta, target["id"], QuestionEdit(row_version=current["row_version"],
            title="保留的标准题修正", question_kind="concept", reason="仍有有效证据"), uuid4())
        self.assertEqual(self.library.detail(self.ta, target["id"])["title"], "保留的标准题修正")
        self.sources.remove(self.ta, self.source["id"], self.source["row_version"])
        self.assert_status(404, lambda: self.library.detail(self.ta, target["id"]))
        self.assert_status(404, lambda: self.library.history(self.ta, target["id"], 1))

    def test_replay_with_changed_payload_rejected(self):
        _, questions = self.published()
        q = questions[0]
        key = uuid4()
        payload = QuestionEdit(row_version=q["row_version"], title="一次修改", question_kind="concept", reason="修正")
        self.library.edit(self.ta, q["id"], payload, key)
        self.assert_status(409, lambda: self.library.edit(self.ta, q["id"],
            payload.model_copy(update={"title": "另一个修改"}), key))

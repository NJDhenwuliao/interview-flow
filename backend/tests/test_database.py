"""Opt-in real PostgreSQL tests; every test rolls back its own fixture data.

Use a migration administrator on a local database. No external AI calls.
"""

import os
import unittest
from uuid import uuid4

import psycopg
from psycopg import sql
from backend.infrastructure.database.session import HEAD


@unittest.skipUnless(os.environ.get("INTERVIEWFLOW_DB_TEST") == "1", "Set INTERVIEWFLOW_DB_TEST=1 to run database integration tests")
class DatabaseTests(unittest.TestCase):
    def setUp(self):
        self.db = psycopg.connect(
            host=os.environ.get("PGHOST", "localhost"), port=os.environ.get("PGPORT", "5432"),
            user=os.environ.get("PGUSER", "postgres"), password=os.environ.get("PGPASSWORD"),
            dbname=os.environ.get("PGDATABASE", "InterviewFlow"), connect_timeout=5,
        )
        self.addCleanup(self.db.close)
        self.addCleanup(self.db.rollback)
        self.user = self.insert("INSERT INTO app.app_users(display_name) VALUES ('test-only') RETURNING id")
        self.workspace = self.insert("INSERT INTO app.workspaces(name,kind,owner_user_id) VALUES ('test-only','personal',%s) RETURNING id", (self.user,))

    def insert(self, statement, params=()):
        return self.db.execute(statement, params).fetchone()[0]

    def reject(self, statement, params=(), error=psycopg.IntegrityError):
        with self.assertRaises(error):
            with self.db.transaction():
                self.db.execute(statement, params)
                self.db.execute("SET CONSTRAINTS ALL IMMEDIATE")

    def question(self, workspace=None):
        space = workspace or self.workspace
        question = self.insert("INSERT INTO app.questions(workspace_id,display_code) VALUES (%s,%s) RETURNING id", (space, str(uuid4())))
        version = self.insert("""INSERT INTO app.question_versions(workspace_id,question_id,version_no,content_hash,title,question_kind)
            VALUES (%s,%s,1,'test-hash','Test question','concept') RETURNING id""", (space, question))
        return question, version

    def document(self):
        document = self.insert("""INSERT INTO app.documents(workspace_id,title,document_kind,source_type)
            VALUES (%s,'Test source','interview_experience','manual') RETURNING id""", (self.workspace,))
        version = self.insert("""INSERT INTO app.document_versions(workspace_id,document_id,version_no,content_hash,title_snapshot,raw_text)
            VALUES (%s,%s,1,'test-hash','Test source','abc') RETURNING id""", (self.workspace, document))
        return document, version

    def test_schema_and_rls(self):
        rows = self.db.execute("""SELECT relname,relrowsecurity,relforcerowsecurity FROM pg_class c
            JOIN pg_namespace n ON c.relnamespace=n.oid WHERE n.nspname='app' AND c.relkind='r'""").fetchall()
        self.assertEqual(len(rows), 93)
        self.assertTrue(all(enabled and forced for _, enabled, forced in rows))
        self.assertEqual(self.insert("SELECT version_num FROM public.alembic_version"), HEAD)

    def test_personal_workspace_unique(self):
        self.reject("INSERT INTO app.workspaces(name,kind,owner_user_id) VALUES ('duplicate','personal',%s)", (self.user,))

    def test_current_version_cannot_reference_other_question(self):
        first, _ = self.question()
        _, second_version = self.question()
        self.reject("UPDATE app.questions SET current_version_id=%s WHERE id=%s", (second_version, first))

    def test_current_version_valid_and_row_version_increment(self):
        question, version = self.question()
        self.db.execute("UPDATE app.questions SET current_version_id=%s WHERE id=%s", (version, question))
        self.db.execute("SET CONSTRAINTS ALL IMMEDIATE")
        self.assertEqual(self.insert("SELECT row_version FROM app.questions WHERE id=%s", (question,)), 2)

    def test_cross_workspace_version_rejected(self):
        question, _ = self.question()
        other = self.insert("INSERT INTO app.workspaces(name,kind) VALUES ('other','team') RETURNING id")
        self.reject("""INSERT INTO app.question_versions(workspace_id,question_id,version_no,content_hash,title,question_kind)
            VALUES (%s,%s,2,'hash','Title','concept')""", (other, question))

    def test_duplicate_question_version(self):
        question, _ = self.question()
        self.reject("""INSERT INTO app.question_versions(workspace_id,question_id,version_no,content_hash,title,question_kind)
            VALUES (%s,%s,1,'hash','Title','concept')""", (self.workspace, question))

    def test_version_content_is_immutable(self):
        _, version = self.question()
        self.reject("UPDATE app.question_versions SET title='Rewritten' WHERE id=%s", (version,))

    def test_unknown_experience_not_zero(self):
        profile = self.insert("INSERT INTO app.target_profiles(workspace_id,profile_kind) VALUES (%s,'reported_job') RETURNING id", (self.workspace,))
        self.reject("""INSERT INTO app.target_profile_versions(workspace_id,profile_id,version_no,content_hash,origin_kind,experience_rule,experience_min_months)
            VALUES (%s,%s,1,'hash','user_input','unknown',0)""", (self.workspace, profile))

    def test_classification_kind_rejected(self):
        _, version = self.question()
        role = self.insert("INSERT INTO app.classification_terms(kind,code,name) VALUES ('role',%s,'test role') RETURNING id", (str(uuid4()),))
        self.reject("INSERT INTO app.question_topics(workspace_id,question_version_id,topic_id) VALUES (%s,%s,%s)", (self.workspace, version, role))

    def test_parse_revisions_and_retry_uniqueness(self):
        _, version = self.document()
        statement = """INSERT INTO app.document_segments(workspace_id,document_version_id,parser_version,parse_revision,segment_no,text_content)
            VALUES (%s,%s,'same-parser',%s,0,'abc')"""
        self.db.execute(statement, (self.workspace, version, 1))
        self.reject(statement, (self.workspace, version, 1))
        self.db.execute(statement, (self.workspace, version, 2))
        self.assertEqual(self.insert("SELECT count(*) FROM app.document_segments WHERE document_version_id=%s", (version,)), 2)

    def test_segment_range_rejected(self):
        _, version = self.document()
        self.reject("""INSERT INTO app.document_segments(workspace_id,document_version_id,parser_version,parse_revision,segment_no,text_content,char_start,char_end)
            VALUES (%s,%s,'parser',1,0,'abc',0,4)""", (self.workspace, version))

    def test_study_event_idempotency_constraint(self):
        question, _ = self.question()
        statement = """INSERT INTO app.study_events(workspace_id,owner_user_id,question_workspace_id,question_id,event_kind,occurred_at,client_event_id,event_sequence)
            VALUES (%s,%s,%s,%s,'favorite_added',now(),'same-event',%s)"""
        params = (self.workspace, self.user, self.workspace, question)
        self.db.execute(statement, (*params,1))
        self.reject(statement, (*params,2))

    def test_occurrence_cannot_mix_source_versions(self):
        _, first_version = self.document()
        _, second_version = self.document()
        case = self.insert("INSERT INTO app.real_interview_cases(workspace_id) VALUES (%s) RETURNING id", (self.workspace,))
        round_id = self.insert("INSERT INTO app.real_interview_rounds(workspace_id,case_id,round_resolution_state) VALUES (%s,%s,'identified') RETURNING id", (self.workspace, case))
        link = self.insert("INSERT INTO app.round_source_links(workspace_id,round_id,document_version_id,relation_kind) VALUES (%s,%s,%s,'original') RETURNING id", (self.workspace, round_id, first_version))
        segment = self.insert("""INSERT INTO app.document_segments(workspace_id,document_version_id,parser_version,parse_revision,segment_no,text_content)
            VALUES (%s,%s,'parser',1,0,'abc') RETURNING id""", (self.workspace, second_version))
        self.reject("""INSERT INTO app.question_occurrences(workspace_id,round_id,source_link_id,document_version_id,segment_id,sub_index,raw_question,question_origin)
            VALUES (%s,%s,%s,%s,%s,0,'test','directly_asked')""", (self.workspace, round_id, link, first_version, segment))

    def test_answer_series_cannot_change_question(self):
        first, _ = self.question()
        second, second_version = self.question()
        series = self.insert("""INSERT INTO app.answer_sets(workspace_id,question_workspace_id,question_id,audience_kind,context_key)
            VALUES (%s,%s,%s,'general','general') RETURNING id""", (self.workspace, self.workspace, first))
        self.reject("""INSERT INTO app.answer_versions(workspace_id,answer_set_id,version_no,content_hash,question_workspace_id,question_id,question_version_id)
            VALUES (%s,%s,1,'hash',%s,%s,%s)""", (self.workspace, series, self.workspace, second, second_version))

    def test_nullable_answer_reference_cannot_bypass_fk(self):
        question, _ = self.question()
        self.reject("""INSERT INTO app.user_question_states(workspace_id,owner_user_id,question_workspace_id,question_id,last_answer_version_id)
            VALUES (%s,%s,%s,%s,%s)""", (self.workspace, self.user, self.workspace, question, uuid4()))

    def vector_fixture(self):
        _, version = self.question()
        chunk = self.insert("""INSERT INTO app.retrieval_chunks(workspace_id,source_kind,question_version_id,chunking_profile,ordinal,body,content_hash)
            VALUES (%s,'question_version',%s,'test-only',0,'test','chunk-hash') RETURNING id""", (self.workspace, version))
        space = self.insert("""INSERT INTO app.embedding_spaces(provider_code,model_identifier,dimensions,distance_metric,normalization,preprocessing_version,configuration_hash,status)
            VALUES ('test','test',3,'cosine','none','test',%s,'draft') RETURNING id""", (str(uuid4()),))
        return chunk, space

    def test_vector_dimensions_and_source_hash(self):
        chunk, space = self.vector_fixture()
        statement = """INSERT INTO app.chunk_embeddings(workspace_id,chunk_id,embedding_space_id,dimensions,embedding,source_content_hash)
            VALUES (%s,%s,%s,3,%s::public.vector,%s)"""
        self.reject(statement, (self.workspace, chunk, space, '[1,2]', 'chunk-hash'))
        self.reject(statement, (self.workspace, chunk, space, '[1,2,3]', 'wrong-hash'))
        self.reject(statement, (self.workspace, chunk, space, '[0,0,0]', 'chunk-hash'))
        self.db.execute(statement, (self.workspace, chunk, space, '[1,2,3]', 'chunk-hash'))
        distance = self.insert("SELECT embedding OPERATOR(public.<=>) '[1,2,3]'::public.vector FROM app.chunk_embeddings WHERE chunk_id=%s", (chunk,))
        self.assertAlmostEqual(distance, 0, places=6)

    def test_only_one_active_index_generation(self):
        _, space = self.vector_fixture()
        statement = """INSERT INTO app.retrieval_indexes(workspace_id,corpus_key,purpose,embedding_space_id,chunking_profile,generation_no,state,source_watermark,validated_at,activated_at)
            VALUES (%s,'questions','test',%s,'test',%s,'active',0,now(),now())"""
        self.db.execute(statement, (self.workspace, space, 1))
        self.reject(statement, (self.workspace, space, 2))

    def test_default_deny_for_non_owner(self):
        # Transactional role/privilege changes roll back with this test.
        role = sql.Identifier('if_test_' + uuid4().hex)
        self.db.execute(sql.SQL("CREATE ROLE {} NOLOGIN NOSUPERUSER NOBYPASSRLS").format(role))
        self.db.execute(sql.SQL("GRANT USAGE ON SCHEMA app TO {}").format(role))
        self.db.execute(sql.SQL("GRANT SELECT, INSERT ON app.app_users TO {}").format(role))
        self.db.execute(sql.SQL("SET LOCAL ROLE {}").format(role))
        self.assertEqual(self.insert("SELECT count(*) FROM app.app_users"), 0)
        self.reject("INSERT INTO app.app_users(display_name) VALUES ('unauthorized')", error=psycopg.errors.InsufficientPrivilege)
        self.db.execute("RESET ROLE")


if __name__ == '__main__':
    unittest.main(verbosity=2)

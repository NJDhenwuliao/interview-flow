import os
import json
import unittest
from uuid import uuid4
from unittest.mock import Mock
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from backend.tests import test_extraction_database as fixture
from backend.tests.test_interview_database import InterviewDatabaseTests, WorkerEngine
from backend.modules.profile.schemas import PersonalData, PersonalSave, ResumeCreate, ResumeResult
from backend.modules.profile.service import ProfileService
from backend.modules.model_configs.schemas import ModelInput
from backend.modules.image_imports.schemas import RecognitionResult
from backend.workers.resume import process_one


@unittest.skipUnless(os.getenv('INTERVIEWFLOW_DB_TEST')=='1','Opt-in isolated PostgreSQL')
class ProfileDatabaseTests(unittest.TestCase):
    setUp=fixture.ExtractionDatabaseTests.setUp
    assert_status=fixture.ExtractionDatabaseTests.assert_status
    worker=fixture.ExtractionDatabaseTests.worker

    def resume(self):
        self.profile=ProfileService(self.db)
        self.models.save(self.ta,ModelInput(name='简历识别',purpose='vision',provider='openai_compatible',base_url='https://vision.example.com',model='test',api_key='offline-test-key',is_default=True))
        self.aid=self.c.scalar(text('''INSERT INTO app.assets(workspace_id,owner_user_id,storage_backend,object_key,mime_type,byte_size,sha256,width,height,scan_state)
          VALUES(:w,:u,'local',:k,'image/png',20,:h,20,20,'clean') RETURNING id'''),{'w':self.a['workspace_id'],'u':self.a['id'],'k':str(uuid4()),'h':'f'*64})
        payload=ResumeCreate(asset_ids=[self.aid],consent=True)
        key=uuid4()
        jid=self.profile.create_resume(self.ta,payload,key)['id']
        self.assertEqual(self.profile.create_resume(self.ta,payload,key)['id'],jid)
        return jid

    def test_profile_private_cas_and_resume_pipeline_requires_review(self):
        jid=self.resume()
        saved=self.profile.save(self.ta,PersonalSave(row_version=0,data=PersonalData(age=22,projects='手动项目')))
        self.assertEqual(self.profile.detail(self.tb)['row_version'],0)
        self.assert_status(409,lambda:self.profile.save(self.ta,PersonalSave(row_version=0,data=PersonalData())))
        self.assert_status(404,lambda:self.profile.resume(self.tb,jid))
        engine=WorkerEngine(self.c);gateway=Mock();storage=Mock()
        gateway.transcribe.return_value=(RecognitionResult(text='简历项目与开源贡献'),{'total_tokens':10})
        proposal=ResumeResult(data=PersonalData(projects='识别项目',open_source='真实贡献'))
        gateway.call.return_value=(proposal.model_dump_json(),{'total_tokens':20})
        self.assertTrue(process_one(engine,gateway,storage))
        self.assertTrue(process_one(engine,gateway,storage))
        gateway.transcribe.assert_called_once();gateway.call.assert_called_once()
        job=self.profile.resume(self.ta,jid)
        self.assertEqual(job['status'],'succeeded')
        self.assertEqual(job['proposal']['data']['open_source'],'真实贡献')
        self.assertEqual(self.profile.detail(self.ta)['data']['projects'],'手动项目')
        self.assertFalse(process_one(engine,gateway,storage))
        for table in ('personal_profiles','resume_jobs','resume_images'):
            with self.assertRaises(DBAPIError),self.c.begin_nested():
                self.worker('SELECT count(*) FROM app.'+table)

    def test_resume_images_survive_unused_upload_cleanup(self):
        self.resume()
        self.c.execute(text("UPDATE app.assets SET created_at=now()-interval '2 days',display_key='synthetic-display.jpg' WHERE id=:i"),{'i':self.aid})
        self.worker('SELECT app.image_cleanup_batch()')
        self.assertIsNone(self.c.scalar(text('SELECT deleted_at FROM app.assets WHERE id=:i'),{'i':self.aid}))

    def test_cancelled_or_removed_resume_does_not_publish_or_retry(self):
        jid=self.resume()
        job=self.worker('SELECT app.claim_resume()')
        self.profile.cancel_resume(self.ta,jid)
        self.assertFalse(self.worker("SELECT app.finish_resume(:i,:l,'{\"text\":\"旧结果\"}','{}',NULL)",{'i':jid,'l':job['lease']}))
        self.assertIsNone(self.worker('SELECT app.claim_resume()'))


@unittest.skipUnless(os.getenv('INTERVIEWFLOW_DB_TEST')=='1','Opt-in isolated PostgreSQL')
class TrainingProfileContextTests(InterviewDatabaseTests):
    # Run only the explicitly named test; inherited regression suite is not invoked.
    def test_training_freezes_profile_and_injects_job_requirements(self):
        ProfileService(self.db).save(self.ta,PersonalSave(row_version=0,data=PersonalData(age=22,work_months=0,
            technical_stack='Java Spring',internships='后端实习',projects='交易项目',open_source='文档贡献')))
        self.training_answer()
        data=self.fake.calls[0]
        self.assertEqual(data['learner_context']['projects'],'交易项目')
        self.assertEqual(data['learner_context']['open_source'],'文档贡献')
        self.assertNotIn('age',data['learner_context'])
        self.assertEqual(data['target']['role'],'后端开发')
        self.assertIn('description',data['target'])

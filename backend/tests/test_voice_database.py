"""Rollback-only synthetic PostgreSQL tests; no RTC/cloud requests."""
import json
import os
import unittest
from uuid import uuid4
from unittest.mock import Mock
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from backend.core.config import Settings
from backend.core.errors import ApiError
from backend.modules.voice_interviews.service import VoiceService
from backend.modules.voice_interviews.schemas import SpeechSave, VoiceConnect, VoiceCommand
from backend.modules.mock_interviews.service import MockInterviewService
from backend.modules.mock_interviews.schemas import MockCreate
from backend.tests import test_extraction_database as fixture
from backend.tests.test_coaching_database import FakeModel
from backend.tests.test_interview_database import WorkerEngine
from backend.workers.coaching import process_one


@unittest.skipUnless(os.getenv('INTERVIEWFLOW_DB_TEST')=='1','Opt-in isolated synthetic PostgreSQL')
class VoiceDatabaseTests(unittest.TestCase):
    setUp=fixture.ExtractionDatabaseTests.setUp
    assert_status=fixture.ExtractionDatabaseTests.assert_status
    def setup_voice(self):
        self.mock=MockInterviewService(self.db)
        self.voice=VoiceService(self.db,self.models.gateway.vault,Settings(livekit_url='ws://127.0.0.1:7880',livekit_api_key='offline-key',livekit_api_secret='offline-secret'),self.mock)
        self.voice.rtc.dispatch=Mock()
        self.cfg=self.voice.save_configuration(self.ta,SpeechSave(row_version=0,api_key='offline-speech-key',voice='offline-voice'))
        self.s=self.mock.create(self.ta,MockCreate(role='Java实习',use_bank=False,interaction_mode='voice',consent=True),uuid4())
        self.rt=uuid4();self.lease=uuid4()
        self.runtime('SELECT app.voice_heartbeat(:r,1)',{'r':self.rt})
        self.ticket=self.voice.connect(self.ta,self.s['id'],VoiceConnect(),uuid4())
        self.epoch=self.ticket['epoch']
        secret=self.c.scalar(text('SELECT claim_secret FROM app.voice_sessions WHERE session_id=:s'),{'s':self.s['id']})
        self.data=self.call('claim',{'secret':str(secret),'runtime_id':str(self.rt)})
    def runtime(self,sql,params=None):
        with self.c.begin_nested():
            self.c.execute(text('SET LOCAL ROLE interviewflow_voice'))
            result=self.c.scalar(text(sql),params or {})
            self.c.execute(text('RESET ROLE'))
            return result
    def call(self,op,p=None,lease=None,epoch=None):
        return self.runtime('SELECT app.voice_runtime(:s,:epoch,:lease,:op,CAST(:p AS jsonb))',
          {'s':self.s['id'],'epoch':epoch or self.epoch,'lease':lease or self.lease,'op':op,'p':json.dumps(p or {},ensure_ascii=False)})
    def output(self,body='请解释Redis事务。',delivery='complete',heard=None,action='ask_new'):
        gid=uuid4();question=uuid4();self.call('start',{'id':str(gid),'question_id':str(question)})
        control={'action':action,'topic':'技术基础','source_mode':'generated','source_ids':[],'area':'foundation'}
        self.call('output',{'id':str(gid),'body':body,'control':control})
        self.call('delivery',{'id':str(gid),'body':body if heard is None else heard,'delivery':delivery})
        return gid,question
    def test_voice_creation_is_not_queued_and_config_keys_stay_private(self):
        self.setup_voice()
        self.assertIsNone(self.s['current_job_id'])
        self.assertEqual(self.s['interaction_mode'],'voice')
        self.assertEqual(self.c.scalar(text("SELECT count(*) FROM app.coaching_jobs WHERE resource_id=:s AND kind IN ('mock_prepare','mock_turn')"),{'s':self.s['id']}),0)
        self.assertNotIn('key_ciphertext',self.cfg);self.assertIsNone(self.voice.configuration(self.tb))
        self.assert_status(404,lambda:self.voice.snapshot(self.tb,self.s['id']))
        for table in ('model_configs','speech_configs','voice_sessions','voice_generations','mock_interview_messages'):
            with self.assertRaises(DBAPIError),self.c.begin_nested():self.runtime('SELECT count(*) FROM app.'+table)
        with self.db.authenticated(self.ta) as (c,_):
            with self.assertRaises(DBAPIError),c.begin_nested():c.scalar(text("SELECT app.voice_heartbeat(:r,1)"),{'r':uuid4()})
    def test_delivery_only_publishes_heard_prefix_and_partial_question_is_not_scored(self):
        self.setup_voice();gid,q=self.output('你用了Redis。如何处理超卖？','partial','你用了Redis。')
        s=self.mock.detail(self.ta,self.s['id']);self.assertEqual(s['messages'][0]['body'],'你用了Redis。')
        self.assertEqual(s['turn_count'],0)
        self.call('answer',{'id':str(uuid4()),'body':'不是，我用的是数据库。'})
        self.call('delivery',{'id':str(gid),'body':'你用了Redis。','delivery':'partial'})
        self.voice.command(self.ta,self.s['id'],VoiceCommand(epoch=self.epoch,command='finish'),uuid4())
        self.call('release')
        self.assertEqual(self.mock.report(self.ta,self.s['id'])['reviews'],[])
        with self.assertRaises(DBAPIError),self.c.begin_nested():
            self.call('delivery',{'id':str(gid),'body':'你用了Redis。','delivery':'partial'})
        self.assertEqual(len(self.mock.detail(self.ta,self.s['id'])['messages']),2)
    def test_full_voice_turns_feed_original_review_and_finish_is_idempotent(self):
        self.setup_voice();self.output();answer=uuid4()
        a=self.call('answer',{'id':str(answer),'body':'Redis事务不能自动回滚已执行的命令。'})
        self.assertEqual(self.call('answer',{'id':str(answer),'body':'Redis事务不能自动回滚已执行的命令。'})['answer_id'],a['answer_id'])
        key=uuid4();payload=VoiceCommand(epoch=self.epoch,command='finish')
        self.voice.command(self.ta,self.s['id'],payload,key);self.voice.command(self.ta,self.s['id'],payload,key)
        self.call('release')
        self.assertEqual(len(self.mock.report(self.ta,self.s['id'])['reviews']),1)
        self.assertTrue(process_one(WorkerEngine(self.c),FakeModel(),'review'))
        self.assertEqual(self.mock.report(self.ta,self.s['id'])['score'],7)
    def test_wrong_lease_stale_connection_takeover_and_config_change(self):
        self.setup_voice()
        with self.assertRaises(DBAPIError),self.c.begin_nested():self.call('context',lease=uuid4())
        self.assert_status(409,lambda:self.voice.connect(self.ta,self.s['id'],VoiceConnect(),uuid4()))
        replacement=self.voice.connect(self.ta,self.s['id'],VoiceConnect(takeover=True),uuid4())
        self.assertGreater(replacement['epoch'],self.epoch)
        with self.assertRaises(DBAPIError),self.c.begin_nested():self.call('context')
        self.assert_status(409,lambda:self.voice.command(self.ta,self.s['id'],VoiceCommand(epoch=self.epoch,command='pause'),uuid4()))
    def test_saved_long_answers_and_correction_versions(self):
        self.setup_voice();self.output();answer=uuid4();body='技术细节。'*2000
        value=self.call('answer',{'id':str(answer),'body':body})
        self.assertEqual(len(value['message_ids']),2)
        with self.db.authenticated(self.ta) as(c,_):
            result=c.scalar(text('SELECT app.voice_correct(:s,:epoch,:a,1,:body)'),{'s':self.s['id'],'epoch':self.epoch,'a':answer,'body':'修订后的真实回答。'})
        self.assertEqual(result['revision'],2)
        self.assertEqual(self.voice.snapshot(self.ta,self.s['id'])['transcripts'][0]['body'],'修订后的真实回答。')
    def test_pause_release_reconnect_and_text_fallback(self):
        self.setup_voice();self.output()
        self.voice.command(self.ta,self.s['id'],VoiceCommand(epoch=self.epoch,command='pause'),uuid4())
        self.assertIsNone(self.call('start',{'id':str(uuid4()),'question_id':str(uuid4())}))
        self.call('release')
        new=self.voice.connect(self.ta,self.s['id'],VoiceConnect(),uuid4());self.assertGreater(new['epoch'],self.epoch)
        self.voice.command(self.ta,self.s['id'],VoiceCommand(epoch=new['epoch'],command='text'),uuid4())
        s=self.mock.detail(self.ta,self.s['id']);self.assertEqual(s['interaction_mode'],'text');self.assertEqual(s['status'],'waiting_user')

    def test_unconfirmed_next_question_does_not_grade_an_interruption_against_previous_question(self):
        self.setup_voice();self.output()
        self.call('answer',{'id':str(uuid4()),'body':'Redis事务不提供完整回滚。'})
        self.output('接下来想问数据库的隔离级别。','unknown','')
        self.call('answer',{'id':str(uuid4()),'body':'等一下，刚才的题目我没听完整。'})
        messages=self.mock.detail(self.ta,self.s['id'])['messages']
        self.assertEqual(messages[-1]['intent'],'clarify')
        self.assertEqual(messages[-2]['intent'],'answer')

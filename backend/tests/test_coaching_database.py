"""Targeted rollback-only integration on synthetic PostgreSQL. Never real model calls."""
import os
import json
import unittest
from uuid import uuid4
from unittest.mock import Mock
from backend.core.errors import ApiError
from sqlalchemy import text
from backend.tests import test_extraction_database as fixture
from backend.tests.test_interview_database import WorkerEngine
from backend.modules.mock_interviews.service import MockInterviewService
from backend.modules.mock_interviews.schemas import MockCreate, MockSend, MockVersion, ExplainInput
from backend.modules.memory.service import MemoryService
from backend.modules.personalization.service import freeze
from backend.workers.coaching import process_one


class FakeModel:
    def __init__(self):self.calls=[];self.hook=None
    def call(self,config,messages,**options):
        data=json.loads(messages[1]['content']);self.calls.append(data)
        if self.hook:self.hook()
        if 'sources' in data:
            source=data['sources'][0];quote=source['body']
            result={'items':[{'kind':'preference','topic':'示例语言','content':'偏好Java示例','source_id':source['id'],'start':0,'end':len(quote),'quote':quote,'progress':''}]}
        elif 'root_id' in data:
            answer=next(x for x in data['messages'] if x['role']=='user');quote=answer['body']
            result={'score':7,'rationale':'需要解释具体机制','competencies':['技术基础'],'dimensions':[{'name':'正确性','score':7,'reason':'基础正确'},{'name':'深度','score':6,'reason':'缺少边界'}],
                'evidence':[{'message_id':answer['id'],'start':0,'end':len(quote),'quote':quote}],
                'shortcomings':[{'issue':'缺少失效处理','why':'一致性风险','improvement':'补充重试和兜底'}],'improved_answer':'结合实际项目说明缓存失效与失败处理。','explanation':'更新数据库后删除缓存，并处理失败。','limitations':'模型知识判断'}
        else:
            prepare=not data['blueprint'];action='ask_new' if prepare else 'follow_up'
            result={'control':{'action':action,'topic':'技术基础','source_mode':'generated','source_ids':[]},'utterance':'请介绍你的项目。' if prepare else '你刚才提到Redis，缓存删除失败会怎样处理？','observations':[],'coverage_delta':{}}
            if prepare:result['blueprint']={'level':'实习','competencies':[{'name':'技术基础','weight':4},{'name':'项目实践','weight':4},{'name':'表达','weight':2}],'emphasis':'结合岗位考察'}
        raw=json.dumps(result,ensure_ascii=False)
        if options.get('on_delta'):options['on_delta'](raw)
        return raw,{'total_tokens':20}


@unittest.skipUnless(os.getenv('INTERVIEWFLOW_DB_TEST')=='1','Opt-in isolated PostgreSQL')
class CoachingDatabaseTests(unittest.TestCase):
    setUp=fixture.ExtractionDatabaseTests.setUp
    assert_status=fixture.ExtractionDatabaseTests.assert_status
    worker=fixture.ExtractionDatabaseTests.worker

    def setup_mock(self):
        self.service=MockInterviewService(self.db);self.memory=MemoryService(self.db);self.fake=FakeModel();self.engine=WorkerEngine(self.c)
        self.s=self.service.create(self.ta,MockCreate(role='Java后端实习',use_bank=False,consent=True),uuid4())
    def tick(self,lane='live'):return process_one(self.engine,self.fake,lane)

    def test_learning_stream_is_private_persistent_and_uses_dedicated_lane(self):
        self.setup_mock();self.tick();s=self.service.detail(self.ta,self.s['id'])
        self.service.send(self.ta,s['id'],MockSend(row_version=s['row_version'],current_question_id=s['current_question_id'],body='我用Redis缓存。'),uuid4());self.tick()
        s=self.service.detail(self.ta,s['id']);self.service.action(self.ta,s['id'],'finish',MockVersion(row_version=s['row_version']),uuid4());self.tick('review')
        root=self.service.report(self.ta,s['id'])['reviews'][0]['root_id']
        key=uuid4();request=ExplainInput(root_id=root,question='详细解释缓存失效')
        job=self.service.explain(self.ta,s['id'],request,key)
        self.assertEqual(self.service.explain(self.ta,s['id'],request,key),job)
        self.assert_status(404,lambda:self.service.explanation(self.tb,s['id'],job['id']))
        self.assertFalse(self.tick('review'));self.assertFalse(self.tick('memory'))
        calls=[]
        def explain(config,messages,**options):
            calls.append(1);self.assertEqual(options['timeout_seconds'],150)
            options['on_delta']('{"body":"先删除缓存')
            mid=self.service.explanation(self.ta,s['id'],job['id'])
            self.assertEqual(mid['status'],'running');self.assertEqual(mid['progress'],'先删除缓存');self.assertIsNone(mid['result'])
            return json.dumps({'body':'先删除缓存，再说明失败处理。'},ensure_ascii=False),{}
        self.fake.call=explain;self.tick('learning')
        value=self.service.explanation(self.ta,s['id'],job['id']);self.assertEqual(value['status'],'succeeded')
        self.assertEqual(value['result']['body'],'先删除缓存，再说明失败处理。');self.assertEqual(len(calls),1)
        self.assertFalse(self.worker('SELECT app.mock_learning_progress(:id,:lease,:text)',{'id':job['id'],'lease':uuid4(),'text':'迟到文本'}))

    def test_review_lane_claims_distinct_jobs_without_taking_learning_or_live(self):
        self.setup_mock()
        for index in range(2):
            s=self.s if index==0 else self.service.create(self.ta,MockCreate(role='Java实习',use_bank=False,consent=True),uuid4())
            self.tick();s=self.service.detail(self.ta,s['id'])
            self.service.send(self.ta,s['id'],MockSend(row_version=s['row_version'],current_question_id=s['current_question_id'],body='我使用Redis缓存。'),uuid4());self.tick()
            s=self.service.detail(self.ta,s['id']);self.service.action(self.ta,s['id'],'finish',MockVersion(row_version=s['row_version']),uuid4())
        a=self.worker("SELECT app.coaching_claim('review')");b=self.worker("SELECT app.coaching_claim('review')")
        self.assertNotEqual(a['id'],b['id']);self.assertEqual(a['kind'],'mock_review');self.assertEqual(b['kind'],'mock_review')
        self.assertIsNone(self.worker("SELECT app.coaching_claim('learning')"))
        self.assertIsNone(self.worker("SELECT app.coaching_claim('live')"))
        self.assertIsNone(self.worker("SELECT app.coaching_claim('invalid_lane')"))

    def test_dynamic_foundation_pacing_and_full_verbatim_stack_reach_model(self):
        from backend.modules.profile.service import ProfileService
        from backend.modules.profile.schemas import PersonalSave,PersonalData
        self.setup_mock();self.tick();s=self.service.detail(self.ta,self.s['id'])
        original='熟悉Python异步，了解Redis事务；未做生产集群。\n'+('保留具体范围。'*210)
        ProfileService(self.db).save(self.ta,PersonalSave(row_version=0,data=PersonalData(technical_stack=original)))
        self.c.execute(text('UPDATE app.mock_interview_sessions SET followup_count=3,turn_count=2 WHERE id=:s'),{'s':s['id']})
        self.service.send(self.ta,s['id'],MockSend(row_version=s['row_version'],current_question_id=s['current_question_id'],body='项目里使用Redis。'),uuid4())
        self.tick();data=self.fake.calls[-1]
        self.assertEqual(data['personalization']['profile']['technical_stack'],original)
        self.assertIn('follow_up',data['allowed_actions']);self.assertEqual(data['pacing']['preferred_area'],'foundation')
        self.assertEqual(self.service.detail(self.ta,s['id'])['status'],'waiting_user')

    def test_expired_call_becomes_unknown_and_can_retry_without_automatic_charge(self):
        self.setup_mock()
        # Active provider calls cannot be replayed by a browser refresh or retry.
        claim=self.worker("SELECT app.coaching_claim('live')")
        self.worker('SELECT app.coaching_start(:id,:lease)',{'id':claim['id'],'lease':claim['lease']})
        active=self.service.detail(self.ta,self.s['id']);self.assertFalse(active['can_retry'])
        self.assert_status(409,lambda:self.service.action(self.ta,active['id'],'retry',MockVersion(row_version=active['row_version']),uuid4()))
        self.c.execute(text("UPDATE app.coaching_jobs SET lease_until=now()-interval '1 minute' WHERE id=:j"),{'j':claim['id']})
        s=self.service.detail(self.ta,self.s['id'])
        self.assertEqual(s['status'],'needs_attention');self.assertTrue(s['can_retry']);self.assertEqual(s['progress'],'')
        self.assertEqual(len(self.fake.calls),0)
        # Reconciliation is scoped to the authenticated owner.
        with self.db.authenticated(self.tb) as (c,_):
            from sqlalchemy.exc import DBAPIError
            with self.assertRaises(DBAPIError),c.begin_nested():c.scalar(text('SELECT app.mock_reconcile(:s)'),{'s':s['id']})
        new=self.service.action(self.ta,s['id'],'retry',MockVersion(row_version=s['row_version']),uuid4())
        self.assertNotEqual(new['current_job_id'],claim['id']);self.tick()
        self.assertEqual(len(self.fake.calls),1);self.assertEqual(self.service.detail(self.ta,s['id'])['status'],'waiting_user')

    def test_old_retry_cap_resets_once_for_fix_and_new_cap_hides_retry(self):
        self.setup_mock()
        self.fake.call=Mock(side_effect=ApiError(502,'COACHING_INVALID_RESPONSE','invalid'))
        self.tick();s=self.service.detail(self.ta,self.s['id'])
        self.c.execute(text("UPDATE app.coaching_jobs SET attempt=3,payload=payload-'response_version' WHERE id=:j"),{'j':s['current_job_id']})
        s=self.service.detail(self.ta,s['id']);self.assertTrue(s['can_retry'])
        key=uuid4();version=MockVersion(row_version=s['row_version'])
        new=self.service.action(self.ta,s['id'],'retry',version,key)
        again=self.service.action(self.ta,s['id'],'retry',version,key)
        self.assertEqual(new['current_job_id'],again['current_job_id'])
        self.assertEqual(self.c.scalar(text('SELECT attempt FROM app.coaching_jobs WHERE id=:j'),{'j':new['current_job_id']}),1)
        self.tick();self.c.execute(text('UPDATE app.coaching_jobs SET attempt=3 WHERE id=:j'),{'j':new['current_job_id']})
        final=self.service.detail(self.ta,s['id']);self.assertFalse(final['can_retry']);self.assertTrue(final['retry_blocked_reason'])
        self.assert_status(409,lambda:self.service.action(self.ta,s['id'],'retry',MockVersion(row_version=final['row_version']),uuid4()))

    def test_truncated_review_can_retry_with_resolved_quotes_and_larger_budget(self):
        self.setup_mock();self.tick();s=self.service.detail(self.ta,self.s['id'])
        self.service.send(self.ta,s['id'],MockSend(row_version=s['row_version'],current_question_id=s['current_question_id'],body='我使用Redis缓存。'),uuid4());self.tick()
        s=self.service.detail(self.ta,s['id']);self.service.action(self.ta,s['id'],'finish',MockVersion(row_version=s['row_version']),uuid4())
        original=self.fake.call
        self.fake.call=Mock(side_effect=ApiError(502,'MODEL_OUTPUT_TRUNCATED','truncated'))
        self.tick('background');report=self.service.report(self.ta,s['id']);r=report['reviews'][0]
        self.assertTrue(r['can_retry']);self.assertEqual(r['error_code'],'MODEL_OUTPUT_TRUNCATED');self.assertNotIn('payload',r)
        self.assertEqual(self.c.scalar(text("SELECT payload->>'response_version' FROM app.coaching_jobs WHERE id=:j"),{'j':r['job_id']}),'3')
        def fixed(config,messages,**options):
            self.assertEqual(options['max_output_tokens'],16384)
            raw,usage=original(config,messages,**options);value=json.loads(raw)
            for e in value['evidence']:e.pop('start');e.pop('end')
            return json.dumps(value,ensure_ascii=False),usage
        self.fake.call=fixed
        self.service.retry_review(self.ta,s['id'],r['root_id'],uuid4());self.tick('background')
        ready=self.service.report(self.ta,s['id']);self.assertEqual(ready['status'],'ready');self.assertEqual(ready['score'],7)
        self.assertFalse(ready['reviews'][0]['can_retry']);self.assertEqual(ready['reviews'][0]['result']['evidence'][0]['start'],0)
        # Review writes remain unavailable to the API outside the scoped rebind RPC.
        with self.db.authenticated(self.ta) as (c,_):
            from sqlalchemy.exc import DBAPIError
            with self.assertRaises(DBAPIError),c.begin_nested():c.execute(text('UPDATE app.mock_interview_reviews SET result=NULL'))
    def test_empty_bank_dynamic_followup_review_and_private_boundaries(self):
        self.setup_mock();self.assert_status(404,lambda:self.service.detail(self.tb,self.s['id']))
        self.assertTrue(self.tick());self.s=self.service.detail(self.ta,self.s['id']);self.assertEqual(self.s['status'],'waiting_user')
        self.assertNotIn('blueprint',self.s);self.assert_status(409,lambda:self.service.report(self.ta,self.s['id']))
        payload=MockSend(row_version=self.s['row_version'],current_question_id=self.s['current_question_id'],body='我在项目中使用Redis缓存列表。')
        key=uuid4();self.service.send(self.ta,self.s['id'],payload,key);self.service.send(self.ta,self.s['id'],payload,key)
        self.assertTrue(self.tick());self.s=self.service.detail(self.ta,self.s['id'])
        self.assertIn('Redis',self.s['messages'][-1]['body']);self.assertEqual(len(self.fake.calls),2)
        self.s=self.service.action(self.ta,self.s['id'],'finish',MockVersion(row_version=self.s['row_version']),uuid4())
        self.assertTrue(self.tick('background'));report=self.service.report(self.ta,self.s['id'])
        self.assertEqual(report['score'],7);self.assertTrue(report['reviews'][0]['result']['improved_answer'])
        self.assertEqual(len(self.fake.calls),3)
        for table in ('coaching_jobs','memory_items','mock_interview_messages'):
            from sqlalchemy.exc import DBAPIError
            with self.assertRaises(DBAPIError),self.c.begin_nested():self.worker('SELECT count(*) FROM app.'+table)

    def test_paused_generation_publishes_saved_result_without_second_call(self):
        self.setup_mock()
        def pause():
            s=self.service.detail(self.ta,self.s['id']);self.service.action(self.ta,s['id'],'pause',MockVersion(row_version=s['row_version']),uuid4())
        self.fake.hook=pause;self.tick();self.fake.hook=None
        self.s=self.service.detail(self.ta,self.s['id']);self.assertEqual(self.s['status'],'paused')
        self.service.action(self.ta,self.s['id'],'resume',MockVersion(row_version=self.s['row_version']),uuid4())
        self.tick();self.assertEqual(len(self.fake.calls),1);self.assertEqual(self.service.detail(self.ta,self.s['id'])['status'],'waiting_user')

    def test_memory_manual_cas_revoke_and_automatic_evidence(self):
        self.setup_mock();self.tick();self.s=self.service.detail(self.ta,self.s['id'])
        content={'kind':'preference','topic':'示例语言','content':'优先Java示例','state':'active','pinned':True,'locked':True}
        item=self.memory.write(self.ta,'add',content,uuid4());self.assertEqual(self.memory.list(self.tb)['items'],[])
        with self.db.authenticated(self.ta) as (c,_):bid,ctx=freeze(c,'study','Java')
        self.assertEqual(ctx['memories'][0]['content'],'优先Java示例')
        self.memory.write(self.ta,'delete',{'row_version':item['row_version']},item['id'])
        with self.db.authenticated(self.ta) as (c,_):self.assertFalse(c.scalar(text('SELECT app.personalization_valid(:id)'),{'id':bid}))
        self.service.send(self.ta,self.s['id'],MockSend(row_version=self.s['row_version'],current_question_id=self.s['current_question_id'],body='我喜欢Java代码示例。'),uuid4());self.tick();self.s=self.service.detail(self.ta,self.s['id'])
        self.service.action(self.ta,self.s['id'],'finish',MockVersion(row_version=self.s['row_version']),uuid4());self.tick('background')
        self.c.execute(text("UPDATE app.coaching_jobs SET not_before=now()-interval '1 minute' WHERE kind='memory'"))
        self.tick('background');self.assertEqual(self.memory.list(self.ta)['items'],[])
        new=self.memory.write(self.ta,'add',content,uuid4())
        self.assert_status(409,lambda:self.memory.write(self.ta,'edit',{**content,'row_version':999},new['id']))

    def test_automatic_memory_is_traceable_and_user_lock_wins(self):
        self.setup_mock();self.tick();self.s=self.service.detail(self.ta,self.s['id'])
        self.service.send(self.ta,self.s['id'],MockSend(row_version=self.s['row_version'],current_question_id=self.s['current_question_id'],body='我喜欢Java代码示例。'),uuid4());self.tick();self.s=self.service.detail(self.ta,self.s['id'])
        self.service.action(self.ta,self.s['id'],'finish',MockVersion(row_version=self.s['row_version']),uuid4());self.tick('background')
        self.c.execute(text("UPDATE app.coaching_jobs SET not_before=now()-interval '1 minute' WHERE kind='memory'"))
        self.tick('background');items=self.memory.list(self.ta)['items'];self.assertEqual(len(items),1)
        self.assertEqual(self.memory.detail(self.ta,items[0]['id'])['evidence'][0]['quote'],'我喜欢Java代码示例。')
        self.assertNotIn('observations',self.fake.calls[-1]['sources'][0])
        locked=self.memory.write(self.ta,'edit',{'kind':'preference','topic':'示例语言','content':'优先Python示例','state':'active','pinned':True,'locked':True,'row_version':items[0]['row_version']},items[0]['id'])
        self.assertEqual(locked['origin'],'manual')
        with self.db.authenticated(self.ta) as (c,_):_,ctx=freeze(c,'study','Python')
        self.assertEqual(ctx['memories'][0]['content'],'优先Python示例')

    def test_model_failure_never_replays_automatically(self):
        self.setup_mock();self.fake.call=Mock(side_effect=ApiError(504,'MODEL_OUTCOME_UNKNOWN','unknown'))
        self.tick();s=self.service.detail(self.ta,self.s['id']);self.assertEqual(s['status'],'needs_attention')
        self.assertFalse(self.tick());self.fake.call.assert_called_once()

    create=fixture.ExtractionDatabaseTests.create
    ready=fixture.ExtractionDatabaseTests.ready
    finish=fixture.ExtractionDatabaseTests.finish

    def test_bank_reference_is_optional_and_withdrawal_blocks_derived_session(self):
        from backend.modules.extraction.schemas import ReviewInput,ExtractionResult
        from backend.modules.mock_interviews.service import bank_candidates
        job=self.ready()
        self.jobs.review(self.ta,job['id'],ReviewInput(row_version=job['row_version'],action='approve',result=ExtractionResult.model_validate(job['model_result'])))
        with self.db.authenticated(self.ta) as (c,_):self.assertTrue(bank_candidates(c,'事务隔离'))
        service=MockInterviewService(self.db)
        s=service.create(self.ta,MockCreate(role='数据库事务',consent=True,use_bank=True),uuid4())
        fake=FakeModel();original=fake.call
        def grounded(config,messages,**opts):
            raw,usage=original(config,messages,**opts)
            payload=json.loads(messages[1]['content']);value=json.loads(raw)
            value['control'].update(source_mode='adapted',source_ids=[payload['bank'][0]['id']])
            return json.dumps(value,ensure_ascii=False),usage
        fake.call=grounded
        process_one(WorkerEngine(self.c),fake)
        self.assertEqual(service.detail(self.ta,s['id'])['status'],'waiting_user')
        self.sources.remove(self.ta,self.source['id'],self.source['row_version'])
        self.assert_status(410,lambda:service.detail(self.ta,s['id']))

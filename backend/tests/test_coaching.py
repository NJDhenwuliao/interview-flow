import json
import unittest
from uuid import uuid4
from pydantic import ValidationError
from backend.modules.mock_interviews.streaming import speech_prefix
from backend.modules.mock_interviews.schemas import MockTurn, MockReview
from backend.modules.memory.schemas import MemoryExtraction
from backend.modules.mock_interviews.responses import decode, normalize_turn, resolve_review, ResponseError, ReviewOutput
from backend.modules.mock_interviews.recovery import retry_state
from backend.modules.mock_interviews.service import allowed_actions
from backend.modules.mock_interviews.pacing import pacing
from backend.modules.mock_interviews.streaming import explanation_prefix

class CoachingContractTests(unittest.TestCase):
 def test_dynamic_followups_have_no_fixed_three_question_cutoff(self):
  self.assertIn('follow_up',allowed_actions({'turn_count':8,'followup_count':5}))
  self.assertEqual(allowed_actions({'turn_count':24,'followup_count':5}),['conclude'])
  self.assertNotIn('follow_up',allowed_actions({'turn_count':8},'skip'))
  messages=[{'role':'assistant','area':'project'}]*2
  self.assertEqual(pacing(messages,2,1000)['preferred_area'],'foundation')
  messages.append({'role':'assistant','area':'foundation'})
  self.assertEqual(pacing(messages,3,1000)['preferred_area'],'adaptive')
  self.assertEqual(pacing(messages,5,60)['preferred_area'],'candidate')
 def test_learning_stream_exposes_only_root_body(self):
  self.assertEqual(explanation_prefix('{"body":"你好\\n机制'),'你好\n机制')
  self.assertEqual(explanation_prefix('{"private":{"body":"不能显示"}'),'')
  self.assertEqual(explanation_prefix('{"private":{"body":"不能显示"},"body":"可以显示"}'),'可以显示')
 def test_optional_observation_never_invalidates_valid_question(self):
  mid=uuid4();payload={'allowed_actions':['follow_up'],'messages':[{'id':mid,'role':'user','body':'使用Redis缓存。'}],'blueprint':{'competencies':[{'name':'技术基础'}]}}
  raw={'control':{'action':'follow_up','topic':'缓存'},'utterance':'缓存删除失败后怎么办？',
       'observations':[{'message_id':str(mid),'quote':'用了Redis缓存','note':'不精确引用'},{'message_id':'bad','quote':'使用','note':'坏ID'}],
       'coverage_delta':{'不存在的能力':'sufficient','技术基础':'explored'}}
  value=MockTurn.model_validate(normalize_turn(raw,payload)).validate_payload(payload)
  self.assertEqual(value.observations,[]);self.assertEqual(value.coverage_delta,{'技术基础':'explored'})
  raw['control']['source_mode']='bank';raw['control']['source_ids']=[str(uuid4())]
  with self.assertRaises(ValueError):MockTurn.model_validate(normalize_turn(raw,payload)).validate_payload(payload)
 def test_review_resolves_unicode_quote_without_model_offsets_and_rejects_invention(self):
  mid=str(uuid4());body='项目😀使用Redis缓存，更新时删除缓存。'
  payload={'messages':[{'id':mid,'role':'user','body':body}]}
  data={'evidence':[{'message_id':mid,'quote':'使用Redis缓存','start':200,'end':220}]}
  result=resolve_review(data,payload)['evidence'][0]
  self.assertEqual(body[result['start']:result['end']],'使用Redis缓存');self.assertEqual(result['start'],3)
  self.assertNotIn('start',ReviewOutput.model_json_schema()['$defs']['QuoteEvidence']['properties'])
  data['evidence'][0]['quote']='使用数据库缓存'
  with self.assertRaises(ResponseError):resolve_review(data,payload)
 def test_review_repeated_quotes_need_exact_range_and_wrong_message_is_rejected(self):
  mid=str(uuid4());payload={'messages':[{'id':mid,'role':'user','body':'缓存 缓存'}]}
  with self.assertRaises(ResponseError):resolve_review({'evidence':[{'message_id':mid,'quote':'缓存'}]},payload)
  fixed=resolve_review({'evidence':[{'message_id':mid,'quote':'缓存','start':3,'end':5}]},payload)
  self.assertEqual(fixed['evidence'][0]['start'],3)
  with self.assertRaises(ResponseError):resolve_review({'evidence':[{'message_id':str(uuid4()),'quote':'缓存'}]},payload)
 def test_only_complete_json_is_accepted_and_retry_limits_are_exposed(self):
  self.assertEqual(decode('```JSON\r\n{"utterance":"你好"}\r\n```')['utterance'],'你好')
  with self.assertRaises(ResponseError):decode('前言 {"utterance":"你好"}')
  for status in ('queued','running','saved','succeeded'):
   self.assertFalse(retry_state({'status':status,'attempt':1,'payload':{}})[0])
  self.assertTrue(retry_state({'status':'failed','attempt':3,'payload':{}})[0])
  self.assertFalse(retry_state({'status':'failed','attempt':3,'payload':{'response_version':3}})[0])
 def test_stream_only_exposes_root_speech_after_valid_control(self):
  control={'action':'ask_new','topic':'Java','source_mode':'generated','source_ids':[]}
  prefix=json.dumps({'control':control},ensure_ascii=False)[:-1]+',"utterance":"你好\\n请介绍'
  self.assertEqual(speech_prefix(prefix,['ask_new']),'你好\n请介绍')
  self.assertEqual(speech_prefix(prefix,['conclude']),'')
  self.assertEqual(speech_prefix('{"observations":[{"utterance":"不得泄露"}]', ['ask_new']),'')
 def test_invented_observation_and_bank_source_are_rejected(self):
  value=MockTurn(control={'action':'follow_up','topic':'Java'},utterance='请说明原理。',observations=[{'message_id':uuid4(),'quote':'我做过','note':'核实'}])
  with self.assertRaises(ValueError):value.validate_payload({'allowed_actions':['follow_up'],'messages':[]})
 def test_memory_requires_exact_user_quote(self):
  sid=uuid4();item={'kind':'fact','topic':'项目','content':'真实职责','source_id':sid,'start':0,'end':2,'quote':'不是'}
  value=MemoryExtraction(items=[item])
  with self.assertRaises(ValueError):value.validate_sources([{'id':sid,'body':'真实'}])
 def test_low_score_without_learning_advice_is_invalid(self):
  with self.assertRaises(ValidationError):MockReview(score=6,rationale='解释不足',competencies=['基础'],dimensions=[{'name':'理解','score':6,'reason':'不足'},{'name':'正确','score':8,'reason':'基本正确'}],evidence=[{'message_id':uuid4(),'start':0,'end':1,'quote':'答'}],limitations='模型评价')

class CoachingHttpTests(unittest.TestCase):
 def test_new_routes_enforce_csrf_and_bounded_contracts_without_model_calls(self):
  from unittest.mock import Mock
  from fastapi.testclient import TestClient
  from cryptography.fernet import Fernet
  from backend.application import create_app
  from backend.core.config import Settings
  app=create_app(Settings(db_password='offline',model_encryption_key=Fernet.generate_key().decode()),database=Mock(),limiter=Mock())
  with TestClient(app,raise_server_exceptions=False) as client:
   app.state.auth=Mock();app.state.auth.me.return_value={'id':str(uuid4())}
   app.state.memory=Mock();app.state.mock_interviews=Mock()
   headers={'Origin':'http://localhost:5173','X-InterviewFlow-Request':'1'}
   self.assertEqual(client.post('/api/v1/mock-interviews',json={'role':'后端','consent':True}).status_code,403)
   self.assertEqual(client.post('/api/v1/mock-interviews',json={'role':'','consent':True},headers=headers).status_code,422)
   self.assertEqual(client.patch('/api/v1/memory/settings',json={'revision':1,'use_profile':True,'use_memory':True,'auto_record':False,'owner_user_id':str(uuid4())},headers=headers).status_code,422)
   app.state.mock_interviews.create.return_value={'id':str(uuid4())}
   self.assertEqual(client.post('/api/v1/mock-interviews',json={'role':'后端','consent':True},headers={**headers,'Idempotency-Key':str(uuid4())}).status_code,202)

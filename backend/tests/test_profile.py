import json
import unittest
from unittest.mock import Mock
from uuid import uuid4
from backend.modules.profile.schemas import PersonalData, ResumeResult
from backend.workers.resume import process_one


class ProfileTests(unittest.TestCase):
    def test_context_contains_real_experience_but_not_age(self):
        profile = PersonalData(age=22,work_months=0,internships='后端实习',projects='检索项目',open_source='修复开源文档',technical_stack='Java')
        context = profile.training_context()
        self.assertNotIn('age',context)
        self.assertEqual(context['projects'],'检索项目')
        self.assertEqual(context['open_source'],'修复开源文档')
        self.assertEqual(context['work_months'],0)
        with self.assertRaises(ValueError):
            PersonalData(projects='a\0b')

    def test_resume_worker_separates_ocr_and_profile_and_calls_once(self):
        engine, connection, gateway, storage = Mock(),Mock(),Mock(),Mock()
        engine.begin.return_value.__enter__=Mock(return_value=connection)
        engine.begin.return_value.__exit__=Mock(return_value=False)
        connection.scalar.side_effect=[{'id':str(uuid4()),'lease':str(uuid4()),'stage':'extract','config':{},'texts':['原文']},True]
        result=ResumeResult(data=PersonalData(projects='原文项目'),warnings=['请核对'])
        gateway.call.return_value=(result.model_dump_json(),{'total_tokens':20})
        self.assertTrue(process_one(engine,gateway,storage))
        gateway.call.assert_called_once()
        gateway.transcribe.assert_not_called()
        saved=connection.scalar.call_args.args[1]
        self.assertEqual(json.loads(saved['r'])['data']['projects'],'原文项目')

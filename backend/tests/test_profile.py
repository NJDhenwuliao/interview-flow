import json
import unittest
from unittest.mock import Mock
from uuid import uuid4
from backend.modules.profile.schemas import PersonalData, ResumeResult
from backend.workers.resume import process_one
from backend.modules.profile.resume_text import skills_original


class ProfileTests(unittest.TestCase):
    def test_verbatim_skills_preserve_proficiency_and_complete_personal_context(self):
        original='熟悉Python异步编程，实际用过FastAPI。\n了解Redis持久化，尚未做集群运维。\n'+('限定范围与实践细节。'*190)
        profile=PersonalData(technical_stack=original)
        self.assertEqual(profile.training_context()['technical_stack'],original)
        self.assertEqual(skills_original('# 专业技能\n'+original+'\n## 项目经历\n项目内容'),original)
        self.assertIsNone(skills_original('项目里使用Redis，没有独立技能段'))

    def test_resume_uses_original_skills_section_instead_of_flat_model_summary(self):
        engine,c,gateway,storage=Mock(),Mock(),Mock(),Mock()
        engine.begin.return_value.__enter__=Mock(return_value=c);engine.begin.return_value.__exit__=Mock(return_value=False)
        c.scalar.side_effect=[{'id':str(uuid4()),'lease':str(uuid4()),'stage':'extract','config':{},'texts':['专业技能\n熟悉Python，了解Redis。\n项目经历\n示例项目']},True]
        gateway.call.return_value=(ResumeResult(data=PersonalData(technical_stack='Python、Redis')).model_dump_json(),{})
        process_one(engine,gateway,storage)
        self.assertEqual(json.loads(c.scalar.call_args.args[1]['r'])['data']['technical_stack'],'熟悉Python，了解Redis。')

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

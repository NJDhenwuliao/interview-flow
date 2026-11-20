"""Offline structured extraction compatibility; no model or database requests."""
import copy
import json
import unittest
from unittest.mock import Mock
from uuid import uuid4

from backend.core.errors import ApiError
from backend.infrastructure.models.chat_gateway import KeyVault, ModelGateway
from backend.modules.extraction.responses import parse_extraction
from backend.modules.extraction.schemas import validate_evidence
from backend.tests.test_extraction import RESULT, SOURCE
from backend.workers.extraction import process_one


class ExtractionResponseTests(unittest.TestCase):
    def test_whole_json_fence_is_accepted_and_one_model_call_preserves_usage(self):
        gateway = ModelGateway(KeyVault(None))
        gateway.call = Mock(return_value=('```json\n'+json.dumps(RESULT,ensure_ascii=False)+'\n```', {'completion_tokens':123,'total_tokens':456}))
        result, usage = gateway.extract({},SOURCE)
        self.assertTrue(result.is_interview)
        self.assertEqual(usage['total_tokens'],456)
        self.assertEqual(gateway.call.call_count,1)

    def test_prose_multiple_objects_and_incomplete_json_remain_invalid(self):
        raw=json.dumps(RESULT)
        for content in ('答案如下：'+raw, raw+raw, raw[:-4]):
            with self.assertRaises(ApiError) as raised:parse_extraction(content,SOURCE,{'total_tokens':123})
            self.assertEqual(raised.exception.code,'EXTRACTION_INVALID_JSON')
            self.assertEqual(raised.exception.usage['total_tokens'],123)
            self.assertEqual(raised.exception.usage['validation_error_count'],1)

    def test_fields_are_not_silently_dropped_or_inferred(self):
        invalid=copy.deepcopy(RESULT)
        invalid['cases'][0]['rounds'][0]['questions'][0]['kind']='not_a_kind'
        for value in (invalid,RESULT|{'PRIVATE_EXTRA_VALUE':'not permitted'}):
            with self.assertRaises(ApiError) as raised:parse_extraction(json.dumps(value),SOURCE,{'completion_tokens':150})
            self.assertEqual(raised.exception.code,'EXTRACTION_INVALID_FIELDS')
            self.assertEqual(raised.exception.usage['completion_tokens'],150)
            self.assertTrue(all(isinstance(v,int) for v in raised.exception.usage.values()))
            self.assertNotIn('PRIVATE_EXTRA_VALUE',str(raised.exception.usage))

    def test_unique_whitespace_run_restores_original_continuous_evidence(self):
        source='请解释数据库\n\n事务。'
        data={'is_interview':True,'cases':[{'rounds':[{'questions':[{
            'text':'请解释数据库事务。','evidence':'请解释数据库 事务。'}]}]}]}
        result, usage=parse_extraction(json.dumps(data),source,{'total_tokens':30})
        self.assertEqual(result.cases[0].rounds[0].questions[0].evidence,source)
        validate_evidence(result,source)
        self.assertEqual(usage['evidence_whitespace_restored'],1)

    def test_changed_text_removed_separators_and_ambiguous_quotes_are_rejected(self):
        for source,evidence in [('a\n b','ab'),('事务隔离','事务一致性'),('a\n b / a\t b','a  b')]:
            data={'is_interview':True,'cases':[{'rounds':[{'questions':[{'text':'问题','evidence':evidence}]}]}]}
            with self.assertRaises(ApiError) as raised:parse_extraction(json.dumps(data),source,{'completion_tokens':20})
            self.assertEqual(raised.exception.code,'EXTRACTION_INVALID_EVIDENCE')
            self.assertEqual(raised.exception.usage['unmatched_evidence_count'],1)

    def test_unicode_quote_exact_membership_still_works(self):
        result,usage=parse_extraction(json.dumps(RESULT,ensure_ascii=False),SOURCE,{'total_tokens':1})
        self.assertIn('😀',result.cases[0].rounds[0].questions[1].evidence)
        self.assertNotIn('evidence_whitespace_restored',usage)

    def test_worker_persists_usage_for_validation_failure_without_retry_or_result(self):
        gateway=ModelGateway(KeyVault(None))
        gateway.call=Mock(return_value=('PRIVATE INVALID JSON',{'completion_tokens':321,'total_tokens':654}))
        engine=Mock();connection=Mock()
        engine.begin.return_value.__enter__=Mock(return_value=connection)
        engine.begin.return_value.__exit__=Mock(return_value=False)
        connection.scalar.side_effect=[{'id':str(uuid4()),'lease_token':str(uuid4()),'raw_text':SOURCE},True]
        self.assertTrue(process_one(engine,gateway))
        data=connection.scalar.call_args.args[1]
        self.assertEqual(data['error'],'EXTRACTION_INVALID_JSON')
        self.assertEqual(json.loads(data['usage'])['total_tokens'],654)
        self.assertIsNone(data['result'])
        self.assertNotIn('PRIVATE',str(data))
        self.assertEqual(gateway.call.call_count,1)

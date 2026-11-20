import base64
import json
import unittest
from backend.modules.voice_interviews.schemas import SpeechSave,speech_url
from backend.modules.voice_interviews.rtc import jwt_token
from voice_runtime.protocol import VoiceDecoder,confirmed_prefix


class VoiceContractTests(unittest.TestCase):
    def test_control_first_stream_and_escaped_unicode(self):
        output={'control':{'action':'ask_new','topic':'事务','source_mode':'generated','source_ids':[],'area':'foundation'},'utterance':'请解释Redis事务。它有哪些边界？'}
        raw=json.dumps(output,ensure_ascii=True)
        decoder=VoiceDecoder(['ask_new']);spoken=''
        for char in raw:spoken+=decoder.feed(char)
        spoken+=decoder.finish();self.assertEqual(spoken,output['utterance'])
    def test_bad_control_duplicates_and_hidden_tail_cannot_publish(self):
        base='{"control":{"action":"ask_new","topic":"事务","source_mode":"generated","source_ids":[],"area":"foundation"},"utterance":"请解释事务。"'
        decoder=VoiceDecoder(['ask_new']);decoder.feed(base)
        decoder.feed(',"control":{}}')
        with self.assertRaises(ValueError):decoder.finish()
        decoder=VoiceDecoder(['conclude'])
        with self.assertRaises(ValueError):decoder.feed(base)
        self.assertEqual(confirmed_prefix('前句。未说完的问题？','前句。未说',True),'前句。')
        self.assertEqual(confirmed_prefix('未说完的问题？','未说',True),'')
    def test_only_reviewed_cloud_endpoints_and_explicit_voice(self):
        for url in ('ws://127.0.0.1','wss://evil.test/api-ws/v1/inference','wss://dashscope.aliyuncs.com@evil.com/api-ws/v1/inference'):
            with self.assertRaises(ValueError):speech_url(url)
        with self.assertRaises(ValueError):SpeechSave(row_version=0)
    def test_rtc_ticket_grants_are_room_bound_and_short_lived(self):
        token=jwt_token('offline','secret','candidate',{'roomJoin':True,'room':'one','canPublishSources':['microphone']})
        payload=json.loads(base64.urlsafe_b64decode(token.split('.')[1]+'=='))
        self.assertEqual(payload['video']['room'],'one');self.assertNotIn('roomAdmin',payload['video'])
        self.assertLessEqual(payload['exp']-payload['iat'],120)

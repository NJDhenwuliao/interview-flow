"""Real SDK lifecycle with fake network/model and an in-memory audio sink."""
import asyncio
import json
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock,patch
from uuid import uuid4

from livekit import rtc
from livekit.agents import AgentSession,llm,tts,APIConnectOptions
from livekit.agents.voice import io,SessionConnectOptions
from voice_runtime.session import InterviewAgent,VoiceController
from voice_runtime.providers import run_request,asr_result,CosyVoice,Paraformer
import aiohttp


class Sink(io.AudioOutput):
    def __init__(self):
        super().__init__(label='offline-sink',capabilities=io.AudioOutputCapabilities(pause=False),sample_rate=24000)
        self.frames=0
    async def capture_frame(self,frame):
        await super().capture_frame(frame);self.frames+=1
    def flush(self):
        super().flush()
        if self._pending_playback_count:self.on_playback_finished(playback_position=1,interrupted=False)
    def clear_buffer(self):
        if self._pending_playback_count:self.on_playback_finished(playback_position=0,interrupted=True,synchronized_transcript='')


class SilentTTS(tts.TTS):
    def __init__(self):super().__init__(capabilities=tts.TTSCapabilities(streaming=True),sample_rate=24000,num_channels=1)
    def synthesize(self,text,*,conn_options=None):return self._synthesize_with_stream(text,conn_options=APIConnectOptions(max_retry=0))
    def stream(self,*,conn_options=None):return SilentStream(self)


class SilentStream(tts.SynthesizeStream):
    def __init__(self,parent):super().__init__(tts=parent,conn_options=APIConnectOptions(max_retry=0))
    async def _run(self,output_emitter):
        output_emitter.initialize(request_id='offline',sample_rate=24000,num_channels=1,mime_type='audio/pcm',stream=True,frame_size_ms=20)
        output_emitter.start_segment(segment_id='offline')
        async for item in self._input_ch:
            if isinstance(item,str) and item:output_emitter.push(bytes(48000))
        output_emitter.end_segment()


class FakeDatabase:
    def __init__(self):
        self.calls=[]
        self.data={'session':{'role':'Java实习','company':'','jd':'事务与并发','minutes':30,'elapsed_seconds':0,'turn_count':0,'blueprint':{},'coverage':{}},
          'messages':[],'generations':[],'personalization':{'profile':{'technical_stack':'熟悉Java，了解Redis'}} ,'model':{},'bank':[]}
    async def rpc(self,sid,epoch,lease,op,p):
        self.calls.append((op,p))
        if op=='context':return self.data
        if op=='unbound':return []
        if op=='answer':return {'answer_id':p['id'],'revision':1}
        return {}


class FakeGateway:
    def __init__(self,hang=False):self.cancelled=False;self.calls=0;self.started=asyncio.Event();self.hang=hang
    async def stream(self,config,messages,usage):
        self.calls+=1;self.started.set()
        context=json.loads(messages[1]['content'])
        assert context['personalization']['profile']['technical_stack']=='熟悉Java，了解Redis'
        value={'control':{'action':'ask_new','topic':'事务','source_mode':'generated','source_ids':[],'area':'foundation'},'utterance':'请介绍一下你的项目。'}
        try:
            if self.hang:await asyncio.Event().wait()
            for char in json.dumps(value,ensure_ascii=False):
                yield char
                await asyncio.sleep(0)
        finally:self.cancelled=True


class RuntimeSDKTests(unittest.IsolatedAsyncioTestCase):
    async def setup_controller(self,hang=False):
        db=FakeDatabase();ctx=SimpleNamespace(room=SimpleNamespace(local_participant=SimpleNamespace(publish_data=AsyncMock())))
        controller=VoiceController(ctx,db,{'session_id':str(uuid4()),'epoch':1},None)
        controller.gateway=FakeGateway(hang);controller.state='active'
        session=AgentSession(tts=SilentTTS(),vad=None,turn_handling={'turn_detection':'manual','preemptive_generation':{'enabled':False}},user_away_timeout=None,
          conn_options=SessionConnectOptions(tts_conn_options=APIConnectOptions(max_retry=0)))
        controller.session=session;session.output.audio=Sink();session.on('speech_created',controller.speech_created)
        await session.start(InterviewAgent(controller,llm.ChatContext.empty()),record=False,session_host=False)
        self.addAsyncCleanup(session.aclose)
        return controller,db,session
    async def test_real_sdk_generation_delivery_and_personalized_context(self):
        c,db,session=await self.setup_controller()
        handle=session.generate_reply()
        await asyncio.wait_for(handle.wait_for_playout(),6)
        await asyncio.sleep(0);await c.flush_delivery()
        self.assertIsNone(handle.exception())
        deliveries=[p for op,p in db.calls if op=='delivery']
        self.assertEqual(deliveries[-1]['delivery'],'complete')
        self.assertEqual(deliveries[-1]['body'],'请介绍一下你的项目。')
        self.assertGreater(session.output.audio.frames,0)
    async def test_interrupt_cancels_real_sdk_llm_and_no_unheard_text_is_saved(self):
        c,db,session=await self.setup_controller(hang=True)
        handle=session.generate_reply();await asyncio.wait_for(c.gateway.started.wait(),4)
        await session.interrupt(force=True)
        await asyncio.wait_for(handle.wait_for_playout(),4)
        await asyncio.sleep(0);await c.flush_delivery()
        self.assertTrue(handle.interrupted);self.assertTrue(c.gateway.cancelled)
        self.assertEqual(c.gateway.calls,1)
        self.assertFalse(any(p.get('body') for op,p in db.calls if op=='delivery'))
    def test_provider_protocol_uses_duplex_pcm_and_final_segments(self):
        config={'asr_model':'paraformer-realtime-v2','tts_model':'cosyvoice-v3.5-flash','voice':'account-specific'}
        self.assertEqual(run_request(config,'one','asr')['payload']['parameters']['sample_rate'],16000)
        self.assertEqual(run_request(config,'two','tts')['payload']['parameters']['format'],'pcm')
        self.assertTrue(asr_result({'payload':{'output':{'sentence':{'text':'事务','sentence_end':True,'begin_time':0,'end_time':500}}}})['final'])

    async def test_duplex_tts_real_adapter_with_fake_websocket(self):
        class Socket:
            def __init__(self):self.messages=[];self.queue=asyncio.Queue();self.closed=False
            async def send_json(self,data):
                self.messages.append(data)
                if data['header']['action']=='continue-task':await self.queue.put(SimpleNamespace(type=aiohttp.WSMsgType.BINARY,data=bytes(4800)))
                if data['header']['action']=='finish-task':await self.queue.put(SimpleNamespace(type=aiohttp.WSMsgType.TEXT,data=json.dumps({'header':{'event':'task-finished'}})))
            async def receive_json(self):return {'header':{'event':'task-started'}}
            async def receive(self):return await self.queue.get()
        socket=Socket()
        class Context:
            def __init__(self,*_):pass
            async def __aenter__(self):return socket
            async def __aexit__(self,*_):socket.closed=True
        config={'tts_model':'cosyvoice-v3.5-flash','voice':'offline-voice','ws_url':'wss://dashscope.aliyuncs.com/api-ws/v1/inference'}
        with patch('voice_runtime.providers.CloudSocket',Context):
            model=CosyVoice(config,'offline-key');stream=model.stream()
            stream.push_text('你好。');stream.end_input()
            frames=[chunk async for chunk in stream]
            await stream.aclose()
        self.assertTrue(frames);self.assertTrue(socket.closed)
        self.assertEqual([m['header']['action'] for m in socket.messages],['run-task','continue-task','finish-task'])

    async def test_continuous_asr_partial_final_dedup_and_shutdown(self):
        class Socket:
            def __init__(self):self.queue=asyncio.Queue();self.sent=0;self.closed=False
            async def send_json(self,data):
                if data['header']['action']=='finish-task':await self.queue.put({'header':{'event':'task-finished'}})
            async def receive_json(self):return {'header':{'event':'task-started'}}
            async def send_bytes(self,data):
                self.sent+=len(data)
                for text,final in [('事',False),('事务',True),('事务',True)]:
                    await self.queue.put({'header':{'event':'result-generated'},'payload':{'output':{'sentence':{'text':text,'sentence_end':final,'begin_time':0,'end_time':500}}}})
            def __aiter__(self):return self
            async def __anext__(self):
                value=await self.queue.get()
                return SimpleNamespace(type=aiohttp.WSMsgType.TEXT,data=json.dumps(value))
        socket=Socket()
        class Context:
            def __init__(self,*_):pass
            async def __aenter__(self):return socket
            async def __aexit__(self,*_):socket.closed=True
        config={'asr_model':'paraformer-realtime-v2','ws_url':'wss://dashscope.aliyuncs.com/api-ws/v1/inference'}
        with patch('voice_runtime.providers.CloudSocket',Context):
            model=Paraformer(config,'offline-key');stream=model.stream()
            stream.push_frame(rtc.AudioFrame(bytes(3200),16000,1,1600));stream.end_input()
            events=[event async for event in stream];await stream.aclose()
        transcriptions=[event.alternatives[0].text for event in events if event.alternatives]
        self.assertEqual(transcriptions,['事','事务']);self.assertTrue(socket.closed)
        self.assertEqual(socket.sent,3200)


if __name__=='__main__':unittest.main()

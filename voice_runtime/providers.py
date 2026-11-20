"""DashScope bidirectional WS adapters. No fallback or paid-request replay."""
import asyncio
import ipaddress
import json
import socket
from uuid import uuid4

import aiohttp
from aiohttp.abc import AbstractResolver
from livekit import rtc
from livekit.agents import APIConnectOptions, APIError, stt, tts
from backend.modules.voice_interviews.schemas import speech_url

NO_RETRY = APIConnectOptions(max_retry=0, timeout=8)


class PublicResolver(AbstractResolver):
    async def resolve(self, host, port=0, family=socket.AF_INET):
        rows = await asyncio.get_running_loop().getaddrinfo(host, port, type=socket.SOCK_STREAM, family=family)
        addresses = {row[4][0] for row in rows}
        if not addresses or any(not ipaddress.ip_address(ip).is_global or getattr(ipaddress.ip_address(ip), 'ipv4_mapped', None) for ip in addresses):
            raise OSError('VOICE_ENDPOINT_UNSAFE')
        return [{'hostname':host,'host':row[4][0],'port':port,'family':row[0],'proto':row[2],'flags':socket.AI_NUMERICHOST} for row in rows]
    async def close(self):
        pass


def envelope(action, task_id, payload):
    return {'header':{'action':action,'task_id':task_id,'streaming':'duplex'},'payload':payload}


def run_request(config, task_id, kind):
    if kind=='asr':
        payload={'task_group':'audio','task':'asr','function':'recognition','model':config['asr_model'],
                 'parameters':{'format':'pcm','sample_rate':16000,'semantic_punctuation_enabled':False},'input':{}}
    else:
        payload={'task_group':'audio','task':'tts','function':'SpeechSynthesizer','model':config['tts_model'],
                 'parameters':{'text_type':'PlainText','voice':config['voice'],'format':'pcm','sample_rate':24000,'volume':50,'rate':1,'pitch':1},'input':{}}
    return envelope('run-task',task_id,payload)


def asr_result(event):
    sentence=event.get('payload',{}).get('output',{}).get('sentence',{})
    text=sentence.get('text')
    if not isinstance(text,str) or not text.strip():return None
    return {'text':text,'final':sentence.get('sentence_end') is True,
            'begin':sentence.get('begin_time',0),'end':sentence.get('end_time',0)}


class CloudSocket:
    def __init__(self,config,key):
        self.config,self.key=config,key
        self.session=None;self.ws=None
    async def __aenter__(self):
        connector=aiohttp.TCPConnector(resolver=PublicResolver(),ttl_dns_cache=0,limit=2)
        self.session=aiohttp.ClientSession(connector=connector,trust_env=False)
        try:
            self.ws=await self.session.ws_connect(speech_url(self.config['ws_url']),headers={'Authorization':'Bearer '+self.key},
                 timeout=aiohttp.ClientWSTimeout(ws_close=2),heartbeat=20,max_msg_size=1024*1024)
            return self.ws
        except BaseException:
            await self.session.close();raise
    async def __aexit__(self,*_):
        if self.ws:await self.ws.close()
        if self.session:await self.session.close()


async def started(ws,task_id,config,kind):
    await ws.send_json(run_request(config,task_id,kind))
    async with asyncio.timeout(8):
        event=await ws.receive_json()
    if event.get('header',{}).get('event')!='task-started':
        raise APIError('VOICE_PROVIDER_START_FAILED',retryable=False)


class Paraformer(stt.STT):
    def __init__(self,config,key):
        super().__init__(capabilities=stt.STTCapabilities(streaming=True,interim_results=True,offline_recognize=False))
        self.config,self.key=config,key
        self.audio_seconds=0.
    @property
    def model(self):return self.config['asr_model']
    @property
    def provider(self):return 'dashscope'
    async def _recognize_impl(self,buffer,*,language,conn_options):
        raise NotImplementedError('Streaming ASR only')
    def stream(self,*,language=None,conn_options=NO_RETRY):
        return ParaformerStream(self)


class ParaformerStream(stt.RecognizeStream):
    def __init__(self,parent):
        self.parent=parent
        super().__init__(stt=parent,conn_options=NO_RETRY,sample_rate=16000)
        self.pending_seconds=0.
    def push_frame(self,frame):
        seconds=frame.samples_per_channel/frame.sample_rate
        if self.pending_seconds+seconds>3:
            raise APIError('VOICE_ASR_BACKPRESSURE',retryable=False)
        self.pending_seconds+=seconds
        super().push_frame(frame)
    async def _run(self):
        task_id=uuid4().hex;sent_seconds=0.;finalized=set()
        socket_context=None
        try:
            async with asyncio.timeout(9):
                socket_context=CloudSocket(self.parent.config,self.parent.key)
                ws=await socket_context.__aenter__()
                await started(ws,task_id,self.parent.config,'asr')
            try:
                async def send():
                    nonlocal sent_seconds
                    async for frame in self._input_ch:
                        if isinstance(frame,self._FlushSentinel):continue
                        self.pending_seconds=max(0.,self.pending_seconds-frame.samples_per_channel/frame.sample_rate)
                        sent_seconds+=frame.samples_per_channel/frame.sample_rate
                        self.parent.audio_seconds+=frame.samples_per_channel/frame.sample_rate
                        await ws.send_bytes(bytes(frame.data))
                    await ws.send_json(envelope('finish-task',task_id,{'input':{}}))
                async def receive():
                    async for message in ws:
                        if message.type!=aiohttp.WSMsgType.TEXT:raise APIError('VOICE_ASR_DISCONNECTED',retryable=False)
                        event=json.loads(message.data);kind=event.get('header',{}).get('event')
                        if kind=='task-failed':raise APIError('VOICE_ASR_FAILED',retryable=False)
                        if kind=='task-finished':return
                        item=asr_result(event)
                        if not item:continue
                        segment=item['begin']
                        if segment in finalized:continue
                        if item['final']:finalized.add(segment)
                        self._event_ch.send_nowait(stt.SpeechEvent(type=stt.SpeechEventType.FINAL_TRANSCRIPT if item['final'] else stt.SpeechEventType.INTERIM_TRANSCRIPT,
                          request_id=task_id,alternatives=[stt.SpeechData(language='zh',text=item['text'],start_time=(item['begin'] or 0)/1000,end_time=(item['end'] or 0)/1000)]))
                    raise APIError('VOICE_ASR_DISCONNECTED',retryable=False)
                sender=asyncio.create_task(send());receiver=asyncio.create_task(receive())
                try:
                    done,_=await asyncio.wait([sender,receiver],return_when=asyncio.FIRST_COMPLETED)
                    for task in done:task.result()
                    if receiver in done and not sender.done():raise APIError('VOICE_ASR_DISCONNECTED',retryable=False)
                    await asyncio.wait_for(receiver,5)
                finally:
                    for task in (sender,receiver):task.cancel()
                    await asyncio.gather(sender,receiver,return_exceptions=True)
            finally:
                await socket_context.__aexit__(None,None,None)
        except asyncio.CancelledError:raise
        except APIError:raise
        except Exception:raise APIError('VOICE_ASR_CONNECTION_FAILED',retryable=False) from None
        finally:
            if socket_context:await socket_context.__aexit__(None,None,None)


class CosyVoice(tts.TTS):
    def __init__(self,config,key):
        super().__init__(capabilities=tts.TTSCapabilities(streaming=True),sample_rate=24000,num_channels=1)
        self.config,self.key=config,key
    @property
    def model(self):return self.config['tts_model']
    @property
    def provider(self):return 'dashscope'
    def synthesize(self,text,*,conn_options=NO_RETRY):
        return self._synthesize_with_stream(text,conn_options=NO_RETRY)
    def stream(self,*,conn_options=NO_RETRY):
        return CosyStream(self)


class CosyStream(tts.SynthesizeStream):
    def __init__(self,parent):
        self.parent=parent
        super().__init__(tts=parent,conn_options=NO_RETRY)
    async def _run(self,output_emitter):
        task_id=uuid4().hex
        context=None
        try:
            async with asyncio.timeout(9):
                context=CloudSocket(self.parent.config,self.parent.key)
                ws=await context.__aenter__()
                await started(ws,task_id,self.parent.config,'tts')
            try:
                output_emitter.initialize(request_id=task_id,sample_rate=24000,num_channels=1,mime_type='audio/pcm',frame_size_ms=40,stream=True)
                output_emitter.start_segment(segment_id=task_id)
                sent=False
                async def send():
                    nonlocal sent
                    async for text in self._input_ch:
                        if isinstance(text,self._FlushSentinel):continue
                        if text:
                            sent=True
                            await ws.send_json(envelope('continue-task',task_id,{'input':{'text':text}}))
                    await ws.send_json(envelope('finish-task',task_id,{'input':{}}))
                sender=asyncio.create_task(send())
                audio_bytes=0
                try:
                    while True:
                        message=await asyncio.wait_for(ws.receive(),12)
                        if message.type==aiohttp.WSMsgType.BINARY:
                            audio_bytes+=len(message.data)
                            if audio_bytes>24000*2*90:raise APIError('VOICE_TTS_LIMIT',retryable=False)
                            output_emitter.push(message.data)
                        elif message.type==aiohttp.WSMsgType.TEXT:
                            event=json.loads(message.data);kind=event.get('header',{}).get('event')
                            if kind=='task-failed':raise APIError('VOICE_TTS_FAILED',retryable=False)
                            if kind=='task-finished':break
                        else:raise APIError('VOICE_TTS_DISCONNECTED',retryable=False)
                    await sender
                    if sent and not audio_bytes:raise APIError('VOICE_TTS_EMPTY',retryable=False)
                    output_emitter.end_segment()
                finally:
                    sender.cancel();await asyncio.gather(sender,return_exceptions=True)
            finally:await context.__aexit__(None,None,None)
        except asyncio.CancelledError:raise
        except APIError:raise
        except Exception:raise APIError('VOICE_TTS_CONNECTION_FAILED',retryable=False) from None
        finally:
            if context:await context.__aexit__(None,None,None)

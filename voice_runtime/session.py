import asyncio
import contextlib
import json
import time
from pathlib import Path
from uuid import uuid4

from livekit.agents import Agent, AgentSession, APIConnectOptions, StopResponse, inference, llm
from livekit.agents.voice import SessionConnectOptions, room_io
from backend.core.errors import ApiError
from backend.infrastructure.models.chat_gateway import KeyVault
from backend.modules.mock_interviews.service import allowed_actions
from backend.modules.mock_interviews.pacing import pacing
from backend.modules.personalization.service import INSTRUCTION
from voice_runtime.gateway import AsyncChatGateway
from voice_runtime.providers import Paraformer, CosyVoice
from voice_runtime.protocol import VoiceDecoder, confirmed_prefix


class CustomVoiceModel(llm.LLM):
    """The agent's llm_node owns generation; never delegate to a cloud default."""
    def chat(self,**kwargs):raise RuntimeError('Use InterviewAgent.llm_node')


class InterviewAgent(Agent):
    def __init__(self,controller,chat_ctx):
        super().__init__(instructions='技术面试官；领域上下文由受限运行器提供。',llm=CustomVoiceModel(),chat_ctx=chat_ctx)
        self.controller=controller
    async def on_user_turn_completed(self,turn_ctx,new_message):
        c=self.controller
        if c.state!='active':raise StopResponse()
        was_interrupted=bool(c.handle and (c.handle.interrupted or not c.handle.done()))
        if c.handle and not c.handle.done():
            await c.session.interrupt(force=True)
            await c.handle
        await asyncio.sleep(0)
        await c.flush_delivery()
        body=new_message.text_content or ''
        if not body.strip():raise StopResponse()
        if len(body)>32000:
            await c.failure('VOICE_ANSWER_LIMIT');raise StopResponse()
        if was_interrupted and body.strip(' 。！？，,.!?') in ('嗯','嗯嗯','对','是','好的','好','明白'):
            raise StopResponse()
        try:
            result=await c.rpc('answer',{'id':str(uuid4()),'body':body})
            if result is None:raise StopResponse()
            await c.publish('answer_saved',{'answer_id':result['answer_id'],'revision':result['revision']})
        except StopResponse:raise
        except Exception:
            await c.failure('VOICE_SAVE_FAILED');raise StopResponse() from None
    async def llm_node(self,chat_ctx,tools,model_settings):
        async for text in self.controller.generate():yield text


class VoiceController:
    def __init__(self,ctx,db,metadata,vault):
        self.ctx,self.db,self.meta,self.vault=ctx,db,metadata,vault
        self.sid,self.epoch=metadata['session_id'],int(metadata['epoch'])
        self.lease=str(uuid4());self.state='connecting';self.closed=asyncio.Event()
        self.session=None;self.cache=None;self.handle=None;self.pending_delivery=None
        self.generations={};self.tasks=set();self.command_version=0;self.last_poll=time.monotonic()
        self.delivery_tasks=set()
        self.gateway=AsyncChatGateway(vault);self.pause_started=None;self.speech_started=None
        self.identity=f'candidate-{self.sid}-{self.epoch}'
    async def rpc(self,op,payload=None):
        return await self.db.rpc(self.sid,self.epoch,self.lease,op,payload)
    def spawn(self,coro):
        task=asyncio.create_task(coro);self.tasks.add(task)
        task.add_done_callback(self.tasks.discard)
        task.add_done_callback(lambda t:None if t.cancelled() else t.exception())
        return task
    async def publish(self,kind,data=None):
        with contextlib.suppress(Exception):
            await self.ctx.room.local_participant.publish_data(json.dumps({'kind':kind,'epoch':self.epoch,**(data or {})},ensure_ascii=False).encode(),reliable=True,topic='interviewflow.voice',destination_identities=[self.identity])
    async def failure(self,code,usage=None):
        if self.state in ('ended','text'):return
        self.state='recovering'
        if self.session:
            self.session.input.set_audio_enabled(False)
            with contextlib.suppress(Exception):await self.session.interrupt(force=True)
        with contextlib.suppress(Exception):await self.rpc('failure',{'code':code,'usage':usage or {}})
        await self.publish('error',{'code':code})
    async def flush_delivery(self):
        tasks=[task for task in self.delivery_tasks if task is not asyncio.current_task()]
        if tasks:await asyncio.wait_for(asyncio.shield(asyncio.gather(*tasks)),6)
    async def generate(self):
        if self.state!='active':return
        await self.flush_delivery()
        gid=str(uuid4());question_id=str(uuid4());usage={};generated='';decoder=None
        handle=self.session.current_speech
        if handle is None:raise RuntimeError('Missing current speech')
        try:
            data=await self.rpc('context')
            if not data:raise ValueError()
            self.cache=data
            s=data['session'];messages=data['messages']
            areas={g['question_id']:(g['control'] or {}).get('area','project') for g in data['generations']}
            history=[];count=0;latest_answer=True
            for message in reversed(messages):
                cap=8000 if latest_answer and message['role']=='user' else (1800 if count<18000 else 250)
                if message['role']=='assistant':latest_answer=False
                history.append({k:message[k] for k in ('id','role','action','intent','topic','root_id')})
                history[-1].update(body=message['body'][:cap],area=areas.get(message['id'],'project'))
                count+=min(len(message['body']),cap)
            history.reverse()
            # Before a complete question, preserve spontaneous input as context too.
            transcripts=await self.rpc('unbound')
            remaining=max(0,s['minutes']*60-s['elapsed_seconds'])
            allowed=allowed_actions(s)
            if remaining<10:allowed=['conclude']
            decoder=VoiceDecoder(allowed)
            context={'target':{'role':s['role'],'company':s['company'],'jd':s['jd']},
              'personalization':data['personalization'],'messages':history,'transcript_only':transcripts or [],
              'blueprint':s['blueprint'],'coverage':s['coverage'],'remaining_seconds':remaining,
              'allowed_actions':allowed,'pacing':pacing(history,s['turn_count'],remaining),'bank':data.get('bank',[])}
            prompt=Path(__file__).resolve().parents[1].joinpath('backend/prompts/mock_voice_v1.txt').read_text(encoding='utf-8')+INSTRUCTION
            if await self.rpc('start',{'id':gid,'question_id':question_id}) is None:return
            record={'id':gid,'question_id':question_id,'handle':handle,'body':'','control':None,'usage':usage,'failed':False}
            self.generations[handle.id]=record
            self.handle=handle
            await self.publish('generation',{'generation_id':gid})
            async for delta in self.gateway.stream(data['model'],[{'role':'system','content':prompt},{'role':'user','content':json.dumps(context,ensure_ascii=False,default=str)}],usage):
                if self.state!='active' or handle.interrupted:return
                fresh=decoder.feed(delta)
                if fresh:
                    generated+=fresh;record.update(body=generated,control=decoder.control)
                    if await self.rpc('output',{'id':gid,'body':generated,'control':decoder.control,'usage':usage}) is None:return
                    yield fresh
            tail=decoder.finish()
            generated+=tail;record.update(body=generated,control=decoder.control)
            if await self.rpc('output',{'id':gid,'body':generated,'control':decoder.control,'usage':usage}) is None:return
            if tail:yield tail
        except asyncio.CancelledError:raise
        except Exception as exc:
            if handle.id in self.generations:self.generations[handle.id]['failed']=True
            code=exc.code if isinstance(exc,ApiError) else 'VOICE_MODEL_INVALID_RESPONSE'
            # Schedule cancellation outside llm_node to avoid waiting on its own handle.
            self.spawn(self.failure(code,usage))
            return
    async def save_delivery(self,handle):
        record=self.generations.pop(handle.id,None)
        if not record:return
        if not record['control']:
            with contextlib.suppress(Exception):await self.rpc('cancelled',{'id':record['id'],'usage':record['usage']})
            return
        items=[i for i in handle.chat_items if isinstance(i,llm.ChatMessage) and i.role=='assistant']
        reported=''.join(i.text_content or '' for i in items)
        interrupted=handle.interrupted or record['failed'] or handle.exception() is not None
        delivered=confirmed_prefix(record['body'],reported,interrupted)
        delivery='complete' if not interrupted and delivered==record['body'] and delivered else ('partial' if delivered else 'unknown')
        if self.session and getattr(self.session,'stt',None):
            record['usage']['asr_sent_seconds']=round(getattr(self.session.stt,'audio_seconds',0),3)
        try:
            await self.rpc('delivery',{'id':record['id'],'body':delivered,'delivery':delivery,'usage':record['usage']})
            await self.publish('delivery',{'body':delivered,'delivery':delivery,'generation_id':record['id']})
        except Exception:await self.failure('VOICE_SAVE_FAILED')
    def speech_created(self,event):
        self.handle=event.speech_handle
        def finished(handle):
            self.pending_delivery=self.spawn(self.save_delivery(handle))
            self.delivery_tasks.add(self.pending_delivery)
            self.pending_delivery.add_done_callback(self.delivery_tasks.discard)
        self.handle.add_done_callback(finished)
    def metrics(self,event):
        metric=event.metrics
        speech_id=getattr(metric,'speech_id',None)
        record=self.generations.get(speech_id)
        if not record:return
        # Numeric metadata only, never text, audio, headers or reasoning.
        for name in ('ttfb','duration','audio_duration','characters_count','end_of_utterance_delay','transcription_delay'):
            value=getattr(metric,name,None)
            if type(value) in (float,int) and value>=0:
                record['usage'][metric.type+'_'+name]=round(value,4)
    def provider_error(self,event):
        kind=getattr(event.error,'type','')
        code={'stt_error':'VOICE_ASR_FAILED','tts_error':'VOICE_TTS_FAILED','llm_error':'VOICE_MODEL_REQUEST_FAILED'}.get(kind,'VOICE_PROVIDER_FAILED')
        self.spawn(self.failure(code))
    async def rpc_control(self,event):
        if event.caller_identity!=self.identity:raise ValueError('Unauthorized participant')
        p=json.loads(event.payload)
        if p.get('epoch')!=self.epoch:raise ValueError('Stale voice connection')
        command=p.get('command')
        if command=='status':return json.dumps({'state':self.state,'epoch':self.epoch})
        if self.state!='active':raise ValueError('Voice session not active')
        if command=='interrupt':
            await self.session.interrupt(force=True)
            await self.flush_delivery()
            await self.publish('interrupted')
        elif command=='commit':await self.session.commit_user_turn()
        elif command=='flush':
            await self.session.interrupt(force=True)
            if self.handle:await self.handle
            await asyncio.sleep(0);await self.flush_delivery()
            self.session.input.set_audio_enabled(False)
            transcript=await self.session.commit_user_turn(skip_reply=True)
            if transcript.strip():
                result=await self.rpc('answer',{'id':str(uuid4()),'body':transcript})
                if result is None:raise ValueError('Transcript not saved')
                await self.publish('answer_saved',{'answer_id':result['answer_id'],'revision':result['revision']})
        else:raise ValueError('Unknown command')
        return '{}'
    async def poll(self):
        try:
            while not self.closed.is_set():
                data=await self.rpc('poll');self.last_poll=time.monotonic()
                state=data['state'];version=data.get('command_version',0);command=data.get('command')
                if data.get('remaining_seconds',1)<=0 and state=='active':
                    await self.session.interrupt(force=True)
                    await asyncio.sleep(0);await self.flush_delivery()
                    await self.rpc('finish');self.state='ended';self.closed.set();return
                if state in ('ended','text'):
                    self.state=state;self.closed.set();return
                if state!='active':
                    self.state=state
                    if self.session:
                        self.session.input.set_audio_enabled(False)
                        await self.session.interrupt(force=True)
                    if state=='paused':
                        # Close recognition streams, not just mute outbound browser audio.
                        self.closed.set();return
                    await self.publish('error',{'code':data.get('error_code') or 'VOICE_DISCONNECTED'})
                elif version!=self.command_version:
                    self.command_version=version;self.state='active'
                    self.session.input.set_audio_enabled(True)
                    if command=='retry':
                        await self.session.interrupt(force=True);await self.flush_delivery()
                        self.session.generate_reply()
                    elif command=='correction':
                        await self.session.interrupt(force=True);await self.flush_delivery()
                        await self.failure('VOICE_TRANSCRIPT_CORRECTED')
                    elif command=='replay':
                        await self.replay()
                await asyncio.sleep(1)
        except asyncio.CancelledError:raise
        except Exception:
            await self.publish('error',{'code':'VOICE_LEASE_LOST'})
            self.closed.set()
    async def replay(self):
        # Replay known text only; never asks the LLM to invent another question.
        data=await self.rpc('context');assistant=[m for m in data['messages'] if m['role']=='assistant']
        if not assistant:return
        await self.publish('generation',{'generation_id':str(uuid4())})
        self.session.say(assistant[-1]['body'],add_to_chat_ctx=False)
    async def start(self):
        self.cache=await self.rpc('claim',{'secret':self.meta['secret'],'runtime_id':self.meta['runtime_id']})
        if not self.cache:raise RuntimeError('Voice claim failed')
        config=self.cache['speech'];key=self.vault.decrypt(config['key_ciphertext'])
        chat_ctx=llm.ChatContext.empty()
        for message in self.cache['messages'][-20:]:chat_ctx.add_message(role=message['role'],content=message['body'])
        self.session=AgentSession(stt=Paraformer(config,key),tts=CosyVoice(config,key),vad=inference.VAD(prefix_padding_duration=0.5),
          turn_handling={'turn_detection':inference.TurnDetector(version='v1-mini'),
            'endpointing':{'min_delay':0.7,'max_delay':2.8},
            'interruption':{'mode':'vad','min_duration':0.3,'min_words':0,'resume_false_interruption':True,'false_interruption_timeout':1.2},
            'preemptive_generation':{'enabled':False}},
          stt_context_options={'keyterm_detection':False,'forward_chat_context':False},
          user_away_timeout=None,transcription_timeout=6,
          conn_options=SessionConnectOptions(stt_conn_options=APIConnectOptions(max_retry=0,timeout=8),
            llm_conn_options=APIConnectOptions(max_retry=0,timeout=10),tts_conn_options=APIConnectOptions(max_retry=0,timeout=8),max_unrecoverable_errors=1))
        self.session.on('speech_created',self.speech_created)
        self.session.on('metrics_collected',self.metrics)
        self.session.on('error',self.provider_error)
        self.session.on('agent_state_changed',lambda ev:self.spawn(self.publish('activity',{'activity':ev.new_state})))
        self.session.on('user_input_transcribed',lambda ev:self.spawn(self.publish('transcript',{'text':ev.transcript,'final':ev.is_final,'item_id':ev.item_id})))
        self.session.on('close',lambda *_:self.closed.set())
        await self.ctx.connect()
        await asyncio.wait_for(self.ctx.wait_for_participant(identity=self.identity),30)
        self.ctx.room.local_participant.register_rpc_method('interviewflow.voice.control',self.rpc_control)
        await self.session.start(InterviewAgent(self,chat_ctx),room=self.ctx.room,record=False,session_host=False,
          room_options=room_io.RoomOptions(participant_identity=self.identity,text_input=False,video_input=False,
            audio_input=room_io.AudioInputOptions(sample_rate=16000,pre_connect_audio=False),text_output=room_io.TextOutputOptions(sync_transcription=True)))
        self.state='active';await self.publish('ready')
        self.spawn(self.poll())
        if not self.cache['messages'] and not self.cache['generations']:self.session.generate_reply()
        # A refresh never silently replays paid generation. The candidate can answer
        # the retained question or explicitly retry if the previous reply was unknown.
        elif not self.cache['messages'] or self.cache['messages'][-1]['role']=='user' or (self.cache['generations'] and self.cache['generations'][-1].get('status') in ('started','streaming','outcome_unknown')):
            await self.failure('VOICE_PREVIOUS_OUTCOME_UNKNOWN')
        try:
            await self.closed.wait()
        finally:
            self.state='ended' if self.state=='ended' else self.state
            with contextlib.suppress(Exception):await self.session.interrupt(force=True)
            if self.handle:
                with contextlib.suppress(Exception):await asyncio.wait_for(self.handle.wait_for_playout(),4)
            await asyncio.sleep(0)
            with contextlib.suppress(Exception):await self.flush_delivery()
            for task in list(self.tasks):task.cancel()
            await asyncio.gather(*self.tasks,return_exceptions=True)
            with contextlib.suppress(Exception):await self.session.aclose()
            with contextlib.suppress(Exception):await self.rpc('release')
            with contextlib.suppress(Exception):await self.ctx.room.disconnect()

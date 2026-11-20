"""Run from project root: python -m voice_runtime.main start. No calls on import."""
import asyncio
import contextlib
import json
import logging
import os
from uuid import uuid4
from backend.core.local_voice import local_voice_settings

if os.name=='nt':asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())

for name,value in local_voice_settings().items():os.environ.setdefault(name,value)

# Privacy defaults apply before SDK imports; no automatic observability exports.
os.environ['OTEL_SDK_DISABLED']='true'
os.environ['LIVEKIT_AGENTS_TELEMETRY_ENABLED']='false'
os.environ['LK_DUMP_TTS']='0'
os.environ['LK_DUMP_STT']='0'
from livekit.agents import AgentServer, JobExecutorType, cli, inference
from backend.infrastructure.models.chat_gateway import KeyVault
from voice_runtime.database import VoiceDatabase
from voice_runtime.session import VoiceController

runtime_id=str(uuid4())
server=AgentServer(job_executor_type=JobExecutorType.THREAD,num_idle_processes=0,host='127.0.0.1',port=int(os.getenv('VOICE_HEALTH_PORT','0')),
    http_proxy=None,job_memory_warn_mb=1200,log_level='WARN')
background=None


async def advertise():
    db=VoiceDatabase();await db.verify()
    # Local model warmup; no supplier inference and no microphone capture.
    inference.VAD();inference.TurnDetector(version='v1-mini')
    while True:
        try:await db.heartbeat(runtime_id,int(os.getenv('VOICE_MAX_SESSIONS','1')))
        except Exception:logging.getLogger(__name__).warning('voice_runtime_heartbeat_failed')
        await asyncio.sleep(5)


@server.on('worker_registered')
def registered(*_):
    global background
    if background is None or background.done():background=asyncio.create_task(advertise())


async def accept(request):
    try:
        data=json.loads(request.job.metadata)
        if data.get('runtime_id')!=runtime_id:return await request.reject()
        await request.accept(identity=f'interviewer-{data["session_id"]}-{data["epoch"]}-{request.job.id}')
    except (ValueError,KeyError,TypeError):await request.reject()


@server.rtc_session(agent_name='interviewflow-voice',on_request=accept)
async def interview(ctx):
    # Disable logs/transcripts/traces as well as audio recording explicitly.
    ctx.init_recording({'audio':False,'transcript':False,'traces':False,'logs':False})
    metadata=json.loads(ctx.job.metadata)
    ctx.log_context_fields={'session_id':metadata.get('session_id'),'epoch':metadata.get('epoch')}
    controller=VoiceController(ctx,VoiceDatabase(),metadata,KeyVault(os.getenv('MODEL_ENCRYPTION_KEY')))
    try:await controller.start()
    except Exception:
        if controller.cache is not None:
            with contextlib.suppress(Exception):await controller.failure('VOICE_START_FAILED')
            with contextlib.suppress(Exception):await controller.rpc('release')
        if controller.session:
            with contextlib.suppress(Exception):await controller.session.aclose()
        with contextlib.suppress(Exception):await ctx.room.disconnect()
        ctx.shutdown('voice_start_failed')


if __name__=='__main__':
    logging.getLogger('livekit.agents').setLevel(logging.ERROR)
    cli.run_app(server)

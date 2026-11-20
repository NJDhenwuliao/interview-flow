"""Opt-in local LiveKit signaling/media only. No microphone or cloud providers."""
import asyncio
import os
from pathlib import Path
import subprocess
import time
import unittest
from uuid import uuid4

import httpx
from livekit import rtc
from backend.core.config import Settings
from backend.modules.voice_interviews.rtc import RTC


@unittest.skipUnless(os.getenv('INTERVIEWFLOW_MEDIA_TEST')=='1','Opt-in local RTC binary')
class LocalMediaTest(unittest.IsolatedAsyncioTestCase):
    async def test_local_ticket_dispatch_and_silent_audio_track(self):
        root=Path(__file__).resolve().parents[1]
        binary=root/'.local-tools/livekit/livekit-server.exe'
        log=root/'.local-backups/voice-media-offline.log'
        with log.open('wb') as output:
            process=subprocess.Popen([str(binary),'--dev','--bind','127.0.0.1','--port','17880'],stdout=output,stderr=output,
              creationflags=subprocess.CREATE_NO_WINDOW if os.name=='nt' else 0)
            room=rtc.Room()
            try:
                async with httpx.AsyncClient(trust_env=False,timeout=1) as client:
                    for _ in range(30):
                        try:
                            if (await client.get('http://127.0.0.1:17880')).status_code==200:break
                        except httpx.HTTPError:pass
                        await asyncio.sleep(.2)
                    else:self.fail('Local RTC service did not become ready')
                settings=Settings(livekit_url='ws://127.0.0.1:17880',livekit_api_key='devkey',livekit_api_secret='secret')
                media=RTC(settings);name='offline-'+uuid4().hex
                await asyncio.wait_for(room.connect(settings.livekit_url,media.ticket(name,'offline-candidate',1)),8)
                source=rtc.AudioSource(24000,1)
                track=rtc.LocalAudioTrack.create_audio_track('silent-offline',source)
                options=rtc.TrackPublishOptions(source=rtc.TrackSource.SOURCE_MICROPHONE)
                publication=await room.local_participant.publish_track(track,options)
                await source.capture_frame(rtc.AudioFrame(bytes(4800),24000,1,2400))
                await asyncio.to_thread(media.dispatch,name,{'offline':True})
                self.assertTrue(publication.sid)
                await room.local_participant.unpublish_track(publication.sid)
                await source.aclose()
            finally:
                await room.disconnect()
                process.terminate()
                await asyncio.to_thread(process.wait,5)

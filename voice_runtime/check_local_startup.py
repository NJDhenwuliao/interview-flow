"""One bounded local startup check. Synthetic DB only; never dispatches a voice job."""
import os
from pathlib import Path
import subprocess
import time
from uuid import uuid4
import psycopg
from psycopg import sql
from cryptography.fernet import Fernet


def main():
    root=Path(__file__).resolve().parents[1]
    port=os.getenv('VOICE_SYNTHETIC_PORT','55456')
    if port not in ('55454','55456'):raise SystemExit('Synthetic voice check requires a dedicated test port')
    password='offline-'+uuid4().hex
    with psycopg.connect(host='127.0.0.1',port=port,dbname='InterviewFlow',user='postgres') as c:
        c.execute(sql.SQL('ALTER ROLE interviewflow_voice LOGIN PASSWORD {}').format(sql.Literal(password)))
    env={**os.environ,'LIVEKIT_URL':'ws://127.0.0.1:17880','LIVEKIT_API_KEY':'devkey','LIVEKIT_API_SECRET':'secret',
      'VOICE_DB_HOST':'127.0.0.1','VOICE_DB_PORT':port,'VOICE_DB_NAME':'InterviewFlow','VOICE_DB_PASSWORD':password,
      'MODEL_ENCRYPTION_KEY':Fernet.generate_key().decode()}
    media_log=root/'.local-backups/voice-startup-media.log';runtime_log=root/'.local-backups/voice-startup-runtime.log'
    processes=[]
    flags=subprocess.CREATE_NO_WINDOW if os.name=='nt' else 0
    with media_log.open('wb') as media_output,runtime_log.open('wb') as runtime_output:
        try:
            media=subprocess.Popen([str(root/'.local-tools/livekit/livekit-server.exe'),'--dev','--bind','127.0.0.1','--port','17880'],stdout=media_output,stderr=media_output,creationflags=flags)
            processes.append(media);time.sleep(1)
            with psycopg.connect(host='127.0.0.1',port=port,dbname='InterviewFlow',user='postgres',autocommit=True) as c:
                before=c.execute('SELECT count(*) FROM app.voice_runtimes').fetchone()[0]
                runtime=subprocess.Popen([str(root/'voice_runtime/.venv/Scripts/python.exe'),'-m','voice_runtime.main','start'],cwd=root,env=env,stdout=runtime_output,stderr=runtime_output,creationflags=flags)
                processes.append(runtime)
                for _ in range(25):
                    if runtime.poll() is not None:raise SystemExit('Voice runtime exited during offline startup; see private diagnostic log')
                    if c.execute('SELECT count(*) FROM app.voice_runtimes').fetchone()[0]>before:
                        print('Local media + actual runtime + restricted DB heartbeat ready; no voice jobs or cloud calls.');return
                    time.sleep(.5)
                raise SystemExit('Voice runtime did not advertise readiness; see private diagnostic log')
        finally:
            for process in reversed(processes):
                process.terminate()
                try:process.wait(timeout=5)
                except subprocess.TimeoutExpired:process.kill();process.wait(timeout=3)


if __name__=='__main__':main()

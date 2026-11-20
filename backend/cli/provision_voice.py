"""Provision only the new restricted local voice role; never rotate existing keys."""
import json
import os
import re
import secrets
import subprocess
from pathlib import Path

import psycopg
from psycopg import sql
from backend.core.paths import PROJECT_ROOT
from backend.infrastructure.database.migration_config import database_url


def main():
    url=database_url()
    if url.host not in ('localhost','127.0.0.1') or url.port!=5432 or url.database!='InterviewFlow':
        raise SystemExit('Local voice provisioning requires InterviewFlow at localhost:5432')
    directory=PROJECT_ROOT/'.local-backups';directory.mkdir(exist_ok=True)
    path=directory/'voice-runtime.json'
    if path.exists():
        values=json.loads(path.read_text(encoding='utf-8'))
        if not all(values.get(key) for key in ('VOICE_DB_PASSWORD','LIVEKIT_API_KEY','LIVEKIT_API_SECRET')):
            raise SystemExit('Existing local voice config incomplete; refusing automatic key rotation')
    else:
        values={'LIVEKIT_URL':'ws://127.0.0.1:7880','LIVEKIT_API_KEY':'IF'+secrets.token_hex(10),
          'LIVEKIT_API_SECRET':secrets.token_urlsafe(36),'VOICE_DB_PASSWORD':secrets.token_urlsafe(32),
          'VOICE_DB_HOST':'127.0.0.1','VOICE_DB_PORT':'5432','VOICE_DB_NAME':'InterviewFlow'}
        # Persist first so interruption never leaves an unrecoverable generated password.
        path.write_text(json.dumps(values,indent=2),encoding='utf-8')
    if os.name=='nt':
        # Restrict the credential file to the current local identity.
        identity=subprocess.check_output(['whoami','/user','/fo','csv','/nh']).decode('ascii',errors='ignore')
        match=re.search(r'S-1-[0-9-]+',identity)
        if not match:raise SystemExit('Cannot determine Windows user SID; role unchanged')
        user='*'+match.group(0)
        completed=subprocess.run(['icacls',str(path),'/inheritance:r','/grant:r',user+':F'],capture_output=True)
        if completed.returncode:raise SystemExit('Cannot restrict local voice credential file; role unchanged')
    with psycopg.connect(host=url.host,port=url.port,dbname=url.database,user=url.username,password=url.password) as c:
        row=c.execute("SELECT rolsuper,rolbypassrls,rolcreatedb,rolcreaterole,rolreplication,EXISTS(SELECT 1 FROM pg_auth_members WHERE member=r.oid) FROM pg_roles r WHERE rolname='interviewflow_voice'").fetchone()
        if row is None or any(row):raise SystemExit('Restricted voice role not ready; apply migration first')
        c.execute(sql.SQL('ALTER ROLE interviewflow_voice LOGIN PASSWORD {}').format(sql.Literal(values['VOICE_DB_PASSWORD'])))
    config=directory/'livekit-local.yaml'
    config.write_text('port: 7880\nbind_addresses:\n  - "127.0.0.1"\nrtc:\n  tcp_port: 7881\n  port_range_start: 50000\n  port_range_end: 50030\n  use_external_ip: false\nkeys:\n  '+values['LIVEKIT_API_KEY']+': '+values['LIVEKIT_API_SECRET']+'\nlogging:\n  level: warn\n',encoding='utf-8')
    if os.name=='nt':subprocess.run(['icacls',str(config),'/inheritance:r','/grant:r',user+':F'],capture_output=True,check=True)
    print('Local voice credentials and restricted role ready. Existing application keys/passwords unchanged.')
    print('API and Voice Runtime automatically read .local-backups/voice-runtime.json; never commit or share this file.')


if __name__=='__main__':main()

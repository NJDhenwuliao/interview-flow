"""Dedicated acquisition worker; browser subprocess receives no application secrets."""
import json
import logging
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
from uuid import UUID

from sqlalchemy import create_engine,text
from backend.core.config import Settings
from backend.core.paths import PROJECT_ROOT
from backend.infrastructure.models.chat_gateway import KeyVault
from backend.infrastructure.storage.images import LocalImageStorage
from backend.modules.link_imports.schemas import AcquiredPost
from backend.modules.link_imports.urls import identify
from backend.workers.common import verify_worker

logger=logging.getLogger('interviewflow.links')


def child_environment():
    # Explicit allowlist, never forward DB/model/cloud/session credentials.
    names=('SYSTEMROOT','WINDIR','PATH','TEMP','TMP','USERPROFILE','USERNAME','USERDOMAIN','LOCALAPPDATA','APPDATA','PROGRAMFILES','PROGRAMFILES(X86)','COMSPEC')
    return {k:v for k,v in os.environ.items() if k.upper() in names} | {'PYTHONIOENCODING':'utf-8','PYTHONUNBUFFERED':'1'}


def rpc(engine,statement,params=None):
    with engine.begin() as c:
        c.execute(text("SET LOCAL statement_timeout='10s'"))
        return c.scalar(text(statement),params or {})


def process_one(engine,vault,storage):
    job=rpc(engine,'SELECT app.link_claim()')
    if not job: return False
    paths=[];keep=None;error=None;post=None;assets=[]
    profile_root=(PROJECT_ROOT/'.local-link-browser').resolve()
    profile=(profile_root/str(UUID(job['owner_user_id']))/job['platform']).resolve()
    if profile_root not in profile.parents or job['platform'] not in ('nowcoder','douyin','xiaohongshu'): raise RuntimeError('Invalid browser scope')
    try:
        if job['clear']:
            # Validated absolute path within the dedicated profile tree only.
            if profile.exists(): shutil.rmtree(profile)
        else:
            url=vault.decrypt(job['url_ciphertext'])
            with tempfile.TemporaryDirectory(prefix='interviewflow-link-') as output:
                task={'url':url,'profile':str(profile),'interactive':job['interactive'],'output':output}
                process=subprocess.Popen([sys.executable,'-m','backend.modules.link_imports.browser'],cwd=PROJECT_ROOT,
                    stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,env=child_environment(),
                    creationflags=subprocess.CREATE_NO_WINDOW if os.name=='nt' else 0)
                started=time.monotonic();pending=json.dumps(task).encode()+b'\n'
                try:
                    while True:
                        try:
                            stdout,_=process.communicate(input=pending,timeout=4);break
                        except subprocess.TimeoutExpired:
                            pending=None
                            if time.monotonic()-started>220: raise TimeoutError()
                            alive=rpc(engine,'SELECT app.link_pulse(:id,:lease)',{'id':job['id'],'lease':job['lease']})
                            if not alive: raise RuntimeError('Cancelled')
                    if len(stdout)>200000: raise ValueError('Oversized browser result')
                    result=json.loads(stdout)
                    error=result.get('error')
                    if not error:
                        acquired=AcquiredPost.model_validate(result['result'])
                        identity=identify(acquired.canonical_url)
                        if identity.platform!=job['platform'] or identity.external_id!=acquired.external_id: raise ValueError('Wrong post identity')
                        post=acquired.model_dump()
                        for ordinal in range(acquired.image_count):
                            raw=Path(output,f'{ordinal}.image').read_bytes()
                            data=storage.put(raw);assets.append(data);paths.extend((data['object_key'],data['display_key']))
                finally:
                    if process.poll() is None:
                        # Chromium runs under Playwright's process tree; close it on
                        # cancellation too, rather than leave an authenticated tab.
                        if os.name=='nt': subprocess.run(['taskkill','/PID',str(process.pid),'/T','/F'],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=10)
                        else: process.kill()
                        process.wait(timeout=10)
    except Exception as exc:
        error=getattr(exc,'code','LINK_CLEAR_FAILED' if job['clear'] else 'LINK_NETWORK_FAILED')
    try:
        reply=rpc(engine,'SELECT app.link_finish(:id,:lease,CAST(:post AS jsonb),CAST(:assets AS jsonb),:error)',
                  {'id':job['id'],'lease':job['lease'],'post':json.dumps(post,ensure_ascii=False) if post else None,
                   'assets':json.dumps(assets),'error':error})
        keep=bool(reply and reply.get('keep_assets'))
        logger.info('link_finished job=%s result=%s',job['id'],'submitted' if keep else (error or 'reconciled'))
    finally:
        # An ambiguous DB commit may already reference the files. Leave them for
        # reconciliation rather than deleting evidence after a lost response.
        if keep is False:
            for path in paths: storage.remove(path)
    return True


def main():
    config=Settings.from_env();password=os.getenv('WORKER_DB_PASSWORD')
    if not password: raise SystemExit('请为链接获取进程设置 WORKER_DB_PASSWORD，沿用受限 Worker 角色')
    vault=KeyVault(config.model_encryption_key);vault.cipher()
    engine=create_engine(config.database_url.set(username='interviewflow_worker',password=password),hide_parameters=True,pool_pre_ping=True)
    storage=LocalImageStorage(config.upload_root)
    logging.basicConfig(level=logging.INFO,format='%(levelname)s %(message)s')
    try:
        verify_worker(engine)
        while True:
            try:
                if not process_one(engine,vault,storage): time.sleep(3)
            except Exception:
                logger.error('link_worker_unavailable; pending acquisition will resume safely')
                time.sleep(3)
    except KeyboardInterrupt: pass
    finally: engine.dispose()


if __name__=='__main__':main()

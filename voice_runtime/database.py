import asyncio
import json
import os
import time
from uuid import UUID

import psycopg
from psycopg.rows import dict_row
from backend.infrastructure.database.session import HEAD


class VoiceDatabase:
    def __init__(self):
        self.options={'host':os.getenv('VOICE_DB_HOST',os.getenv('APP_DB_HOST','127.0.0.1')),
          'port':int(os.getenv('VOICE_DB_PORT',os.getenv('APP_DB_PORT','5432'))),
          'dbname':os.getenv('VOICE_DB_NAME',os.getenv('APP_DB_NAME','InterviewFlow')),
          'user':'interviewflow_voice','password':os.getenv('VOICE_DB_PASSWORD'),
          'connect_timeout':5,'application_name':'InterviewFlow Voice Runtime','row_factory':dict_row}
        if not self.options['password']:raise RuntimeError('Set VOICE_DB_PASSWORD for restricted interviewflow_voice role')
        self.gate=asyncio.Semaphore(4)
    async def query(self,statement,params=()):
        async with self.gate,asyncio.timeout(6):
            async with await psycopg.AsyncConnection.connect(**self.options) as c:
                await c.execute("SET LOCAL statement_timeout='4s'")
                await c.execute("SET LOCAL jit=off")
                cursor=await c.execute(statement,params)
                row=await cursor.fetchone()
                return next(iter(row.values())) if row else None
    async def verify(self):
        row=await self.query("SELECT jsonb_build_object('role',current_user,'unsafe',rolsuper OR rolbypassrls OR rolcreatedb OR rolcreaterole OR rolinherit OR EXISTS(SELECT 1 FROM pg_auth_members WHERE member=r.oid) OR EXISTS(SELECT 1 FROM pg_class WHERE relowner=r.oid),'head',(SELECT version_num FROM public.alembic_version)) FROM pg_roles r WHERE rolname=current_user")
        if row['role']!='interviewflow_voice' or row['unsafe'] or row['head']!=HEAD:raise RuntimeError('Voice runtime role/schema mismatch; apply verified migration first')
    async def heartbeat(self,runtime_id,capacity):
        return await self.query('SELECT app.voice_heartbeat(%s,%s)',(UUID(str(runtime_id)),capacity))
    async def rpc(self,sid,epoch,lease,operation,payload=None):
        return await self.query('SELECT app.voice_runtime(%s,%s,%s,%s,%s::jsonb)',
          (UUID(str(sid)),epoch,UUID(str(lease)),operation,json.dumps(payload or {},ensure_ascii=False,default=str)))

import json
from uuid import uuid4
from sqlalchemy import text
from backend.core.errors import ApiError
from backend.modules.references.service import digest
from backend.modules.references.chunking import tokens
from backend.modules.sources.service import lock_workspace
from backend.modules.memory.service import rpc
from backend.modules.personalization.service import freeze
from backend.modules.mock_interviews.recovery import RESPONSE_VERSION, retry_state
from backend.modules.mock_interviews.pacing import pacing


def encode(value):
    return json.dumps(value, ensure_ascii=False, default=str)


def allowed_actions(session, intent='answer'):
    if session['turn_count'] >= 24:
        return ['conclude']
    if intent == 'skip':
        return ['ask_new', 'transition', 'conclude']
    if intent == 'clarify':
        return ['clarify', 'transition']
    return ['ask_new', 'transition', 'answer_candidate', 'conclude', 'follow_up', 'clarify']


def bank_candidates(c, query):
    terms = tokens(query)[:40]
    if not terms:
        return []
    rows = c.execute(text('''WITH visible AS MATERIALIZED (
      SELECT q.id,q.current_version_id AS version_id,v.title,v.topic_labels
      FROM app.questions q JOIN app.question_versions v ON v.id=q.current_version_id
      WHERE q.deleted_at IS NULL AND q.status='approved' AND app.library_question_visible(q.id))
      SELECT *, (SELECT count(*) FROM unnest(CAST(:terms AS text[])) term WHERE strpos(lower(title||' '||array_to_string(topic_labels,' ')),term)>0) AS relevance
      FROM visible WHERE EXISTS(SELECT 1 FROM unnest(CAST(:terms AS text[])) term WHERE strpos(lower(title||' '||array_to_string(topic_labels,' ')),term)>0)
      ORDER BY relevance DESC,id LIMIT 6'''), {'terms': terms}).mappings()
    return [{'id': str(x['id']), 'version_id': str(x['version_id']), 'title': x['title'][:1500], 'topics': x['topic_labels']} for x in rows]


class MockInterviewService:
    def __init__(self, db, signal=None, practice=None):
        self.db, self.signal, self.practice = db, signal, practice

    def wake(self):
        if self.signal:
            self.signal.wake()

    def _session(self, c, sid, lock=False):
        row = c.execute(text("SELECT * FROM app.mock_interview_sessions WHERE id=:id AND deleted_at IS NULL" + (' FOR UPDATE' if lock else '')), {'id': sid}).mappings().first()
        if not row:
            raise ApiError(404, 'RESOURCE_NOT_FOUND', '模拟面试不存在或已删除')
        if not c.scalar(text('SELECT app.mock_sources_valid(:id)'), {'id':sid}):
            raise ApiError(410, 'SOURCE_UNAVAILABLE', '本场引用的题库来源已撤回，请创建新面试')
        return dict(row)

    def _snapshot(self, c, sid):
        self._session(c, sid)
        rpc(c, 'SELECT app.mock_reconcile(:s)', {'s': sid})
        s = self._session(c, sid)
        # Deliberate allowlist: decisions, coverage, blueprint and draft inputs never leak.
        public = {k: s[k] for k in ('id','role','company','minutes','interaction_mode','status','row_version','turn_count','current_question_id','current_job_id','elapsed_seconds','waiting_since','created_at','finished_at','report_status','error_code')}
        public.update(can_retry=False, retry_blocked_reason=None, job_status=None)
        if s['current_job_id']:
            job = c.execute(text('SELECT status,error_code,attempt,payload FROM app.coaching_jobs WHERE id=:id'), {'id': s['current_job_id']}).mappings().first()
            if job:
                public['job_status'] = job['status']
                public['can_retry'], public['retry_blocked_reason'] = retry_state(job)
            if job and job['status'] in ('failed','outcome_unknown','invalidated') and s['status'] not in ('ended','cancelled','paused'):
                public.update(status='needs_attention', error_code=job['error_code'] or 'INPUT_CHANGED')
        public['messages'] = [dict(x) for x in c.execute(text('''SELECT id,sequence_no,role,body,action,topic,root_id,parent_id,intent,created_at,submission_key
          FROM app.mock_interview_messages WHERE session_id=:s ORDER BY sequence_no LIMIT 100'''), {'s': sid}).mappings()]
        public['draft'] = dict(c.execute(text('SELECT question_id,body,row_version FROM app.mock_interview_drafts WHERE session_id=:s'), {'s': sid}).mappings().first() or {'body':'','question_id':None,'row_version':0})
        public['event_cursor'] = c.scalar(text('SELECT COALESCE(max(sequence_no),0) FROM app.mock_interview_events WHERE session_id=:s'), {'s': sid})
        public['progress'] = c.scalar(text("SELECT data->>'text' FROM app.mock_interview_events WHERE session_id=:s AND job_id=:j AND kind='speech_progress' ORDER BY sequence_no DESC LIMIT 1"), {'s':sid,'j':s['current_job_id']}) if s['current_job_id'] and public['status'] in ('preparing','generating') else ''
        if s['interaction_mode']=='voice':
            public['voice']=c.scalar(text('SELECT app.voice_snapshot(:s)'),{'s':sid})
            if public['voice']:public['elapsed_seconds']=public['voice']['elapsed_seconds']
        return public

    def detail(self, token, sid):
        with self.db.authenticated(token) as (c, _):
            return self._snapshot(c, sid)

    def list(self, token, before=None):
        with self.db.authenticated(token) as (c, _):
            rows = c.execute(text('''SELECT id,role,company,status,created_at,report_status FROM app.mock_interview_sessions
             WHERE deleted_at IS NULL AND (CAST(:before AS uuid) IS NULL OR (created_at,id)<(SELECT created_at,id FROM app.mock_interview_sessions WHERE id=CAST(:before AS uuid)))
             ORDER BY created_at DESC,id DESC LIMIT 21'''), {'before': before}).mappings().all()
            return {'items': [dict(x) for x in rows[:20]], 'next_cursor': rows[19]['id'] if len(rows)>20 else None}

    def _enqueue(self, c, s, kind, payload, bid, key=None):
        payload = {**payload, 'response_version': RESPONSE_VERSION}
        return rpc(c, 'SELECT app.coaching_enqueue(:k,:s,CAST(:p AS jsonb),:b,:m,:key,:hash,0)', {
            'k': kind, 's': s['id'], 'p': encode(payload), 'b': bid, 'm': s['model_config_id'], 'key': key or uuid4(), 'hash': digest(payload)})

    def create(self, token, payload, key):
        hashed = digest(payload.model_dump(mode='json'))
        with self.db.authenticated(token) as (c, who):
            lock_workspace(c, who)
            old = c.execute(text('SELECT id,payload_hash FROM app.mock_interview_sessions WHERE request_key=:key'), {'key':key}).mappings().first()
            if old:
                if old['payload_hash'] != hashed:
                    raise ApiError(409,'IDEMPOTENCY_CONFLICT','请求标识已用于不同设置')
                return self._snapshot(c, old['id'])
            if c.scalar(text("SELECT count(*) FROM app.mock_interview_sessions WHERE deleted_at IS NULL AND status NOT IN ('ended','cancelled')")) >= 5:
                raise ApiError(409,'SESSION_LIMIT','最多保留5场未结束模拟面试，请先结束旧会话')
            speech=None
            if payload.interaction_mode=='voice':
                speech=c.execute(text('SELECT id,row_version,chat_model_id FROM app.speech_configs WHERE enabled')).mappings().first()
                if not speech:raise ApiError(422,'VOICE_NOT_CONFIGURED','请先在模型设置中保存实时语音配置')
            selected=payload.model_config_id or (speech['chat_model_id'] if speech else None)
            model = c.scalar(text("""SELECT id FROM app.model_configs WHERE purpose='chat' AND enabled AND deleted_at IS NULL
              AND (CAST(:id AS uuid) IS NULL OR id=CAST(:id AS uuid)) ORDER BY is_default DESC,created_at,id LIMIT 1"""), {'id':selected})
            if not model:
                raise ApiError(422,'MODEL_NOT_FOUND','请先配置可用的聊天模型')
            bid, _ = freeze(c, 'mock_interview', payload.role+' '+payload.jd)
            sid = uuid4()
            c.execute(text('''INSERT INTO app.mock_interview_sessions(id,workspace_id,owner_user_id,role,company,jd,minutes,use_bank,bundle_id,model_config_id,request_key,payload_hash)
              VALUES(:id,:w,:u,:role,:company,:jd,:minutes,:bank,:bundle,:model,:key,:hash)'''),
              {'id':sid,'w':who['workspace_id'],'u':who['user_id'],'role':payload.role,'company':payload.company,'jd':payload.jd,'minutes':payload.minutes,'bank':payload.use_bank,'bundle':bid,'model':model,'key':key,'hash':hashed})
            if speech:
                c.execute(text("UPDATE app.mock_interview_sessions SET interaction_mode='voice',blueprint=CAST(:blueprint AS jsonb) WHERE id=:s"),
                    {'s':sid,'blueprint':encode({'level':payload.role,'competencies':[{'name':'技术基础','weight':4},{'name':'项目实践','weight':4},{'name':'表达与分析','weight':2}],'emphasis':'结合岗位、技术栈与回答动态调整'})})
                bank=bank_candidates(c,payload.role+' '+payload.jd) if payload.use_bank else []
                c.execute(text("INSERT INTO app.voice_sessions(session_id,workspace_id,owner_user_id,config_id,config_version,model_hash,bank) VALUES(:s,:w,:u,:config,:version,'',CAST(:bank AS jsonb))"),
                    {'s':sid,'w':who['workspace_id'],'u':who['user_id'],'config':speech['id'],'version':speech['row_version'],'bank':encode(bank)})
            else:
                s = self._session(c, sid)
                job = self._enqueue(c, s, 'mock_prepare', self._context(c,s,[],'answer'), bid)
                c.execute(text('UPDATE app.mock_interview_sessions SET current_job_id=:j WHERE id=:s'), {'j':job,'s':sid})
            result = self._snapshot(c,sid)
        self.wake()
        return result

    def _context(self, c, s, messages, intent):
        messages=[dict(m) for m in messages]
        # Decisions are private controller data; only the bounded area label enters the model context.
        message_areas = {str(x['id']): x['area'] for x in c.execute(text("""SELECT m.id,j.result->'control'->>'area' AS area
            FROM app.mock_interview_messages m LEFT JOIN app.coaching_jobs j ON j.id=m.job_id
            WHERE m.session_id=:s AND m.role='assistant'"""), {'s':s['id']}).mappings()}
        for m in messages:
            if m['role']=='assistant':m['area']=message_areas.get(str(m['id'])) or 'project'
        # Keep the latest answer intact; older messages retain their IDs for traceability.
        total=0
        for message in reversed(messages):
            cap=8000 if total==0 else (2000 if total<18000 else 350)
            message['body']=message['body'][:cap]
            total+=len(message['body'])
        query = s['role']+' '+s['jd'][:1200]+' '+(' '.join(m['body'][:600] for m in messages[-2:]))
        bank = bank_candidates(c, query) if s['use_bank'] else []
        remaining=max(0,s['minutes']*60-s['elapsed_seconds'])
        return {'epoch':s['epoch'],'target':{'role':s['role'],'company':s['company'],'jd':s['jd']},'blueprint':s['blueprint'],
            'coverage':s['coverage'],'messages':messages,'allowed_actions':allowed_actions(s,intent),'bank':bank,
            'remaining_seconds':remaining,'turn_count':s['turn_count'],'intent':intent,
            'pacing':pacing(messages,s['turn_count'],remaining)}

    def _begin(self,c,who,sid,payload,key,kind):
        lock_workspace(c,who)
        s=self._session(c,sid,True)
        hashed=digest([str(sid),kind,payload.model_dump(mode='json')])
        prior=c.execute(text('SELECT payload_hash,session_id FROM app.mock_interview_receipts WHERE request_key=:k'),{'k':key}).mappings().first()
        if prior:
            if prior['payload_hash']!=hashed: raise ApiError(409,'IDEMPOTENCY_CONFLICT','请求标识已用于不同操作')
            return s,True
        if payload.row_version!=s['row_version']: raise ApiError(409,'SESSION_STATE_CONFLICT','会话已更新，请保留输入并刷新')
        c.execute(text('INSERT INTO app.mock_interview_receipts VALUES(:w,:u,:s,:k,:h)'),{'w':who['workspace_id'],'u':who['user_id'],'s':sid,'k':key,'h':hashed})
        return s,False

    def send(self,token,sid,payload,key):
        with self.db.authenticated(token) as (c,who):
            s,replay=self._begin(c,who,sid,payload,key,'send')
            if replay:return self._snapshot(c,sid)
            if s['interaction_mode']=='voice':raise ApiError(409,'VOICE_MODE_ACTIVE','请通过实时语音回答，或先切换到文字模式')
            if s['status']!='waiting_user' or s['current_question_id']!=payload.current_question_id:
                raise ApiError(409,'SESSION_STATE_CONFLICT','当前问题已变化，输入已保留')
            root=c.scalar(text('SELECT root_id FROM app.mock_interview_messages WHERE id=:id AND session_id=:s'),{'id':payload.current_question_id,'s':sid})
            c.execute(text('''INSERT INTO app.mock_interview_messages(workspace_id,owner_user_id,session_id,sequence_no,role,body,root_id,parent_id,intent,submission_key)
                VALUES(:w,:u,:s,(SELECT COALESCE(max(sequence_no),0)+1 FROM app.mock_interview_messages WHERE session_id=:s),'user',:body,:root,:parent,:intent,:key)'''),
                {'w':who['workspace_id'],'u':who['user_id'],'s':sid,'body':payload.body,'root':root,'parent':payload.current_question_id,'intent':payload.intent,'key':key})
            c.execute(text("""UPDATE app.mock_interview_sessions SET status='generating',elapsed_seconds=elapsed_seconds+
              LEAST(600,GREATEST(0,COALESCE(EXTRACT(epoch FROM (clock_timestamp()-waiting_since)),0)))::integer,waiting_since=NULL,row_version=row_version+1 WHERE id=:s"""),{'s':sid})
            s=self._session(c,sid)
            messages=[dict(x) for x in c.execute(text('SELECT id,role,body,topic,action,root_id FROM app.mock_interview_messages WHERE session_id=:s ORDER BY sequence_no'),{'s':sid}).mappings()]
            # Retain current answer in full, compress older bodies deterministically with original IDs.
            for m in messages[:-6]: m['body']=m['body'][:650]
            bid,_=freeze(c,'mock_turn',s['role']+' '+payload.body[:2000])
            job=self._enqueue(c,s,'mock_turn',self._context(c,s,messages,payload.intent),bid)
            c.execute(text("UPDATE app.mock_interview_sessions SET current_job_id=:j WHERE id=:s"),{'j':job,'s':sid})
            c.execute(text("UPDATE app.mock_interview_drafts SET body='',row_version=row_version+1 WHERE session_id=:s"),{'s':sid})
            result=self._snapshot(c,sid)
        self.wake();return result

    def action(self,token,sid,operation,payload,key):
        with self.db.authenticated(token) as (c,who):
            s,replay=self._begin(c,who,sid,payload,key,operation)
            if replay:return self._snapshot(c,sid)
            if s['interaction_mode']=='voice':raise ApiError(409,'VOICE_MODE_ACTIVE','请使用语音面试中的暂停、恢复或结束按钮')
            rpc(c, 'SELECT app.mock_reconcile(:s)', {'s': sid})
            if operation=='pause' and s['status'] in ('preparing','waiting_user','generating'):
                c.execute(text("""UPDATE app.mock_interview_sessions SET paused_from=status,status='paused',elapsed_seconds=elapsed_seconds+
                  LEAST(600,GREATEST(0,COALESCE(EXTRACT(epoch FROM(clock_timestamp()-waiting_since)),0)))::integer,waiting_since=NULL,row_version=row_version+1 WHERE id=:s"""),{'s':sid})
            elif operation=='resume' and s['status']=='paused':
                c.execute(text("""UPDATE app.mock_interview_sessions SET status=COALESCE(paused_from,'waiting_user'),waiting_since=CASE WHEN paused_from='waiting_user' THEN clock_timestamp() ELSE NULL END,row_version=row_version+1 WHERE id=:s"""),{'s':sid})
                rpc(c,'SELECT app.mock_resume_saved(:s)',{'s':sid})
            elif operation=='finish' and s['status'] not in ('ended','cancelled'):
                c.execute(text("UPDATE app.mock_interview_sessions SET status='ended',epoch=epoch+1,finished_at=clock_timestamp(),current_job_id=NULL,waiting_since=NULL,row_version=row_version+1 WHERE id=:s"),{'s':sid})
                rpc(c,'SELECT app.mock_finish_request(:s)',{'s':sid})
            elif operation=='retry' and s['current_job_id']:
                job=c.execute(text('SELECT * FROM app.coaching_jobs WHERE id=:id'),{'id':s['current_job_id']}).mappings().one()
                retryable, reason = retry_state(job)
                if not retryable:
                    raise ApiError(409,'RETRY_UNAVAILABLE',reason or '任务仍在处理，请先刷新状态；不会重复创建请求')
                bid,_=freeze(c,'mock_retry',s['role']+' '+s['jd'])
                messages=[dict(x) for x in c.execute(text('SELECT id,role,body,topic,action,root_id FROM app.mock_interview_messages WHERE session_id=:s ORDER BY sequence_no'),{'s':sid}).mappings()]
                newjob=self._enqueue(c,s,job['kind'],self._context(c,s,messages,'answer'),bid,key)
                # attempt counters are set through the same restricted job API.
                rpc(c,'SELECT app.coaching_retry_link(:old,:new)',{'old':job['id'],'new':newjob})
                c.execute(text("UPDATE app.mock_interview_sessions SET current_job_id=:j,status=CASE WHEN turn_count=0 THEN 'preparing' ELSE 'generating' END,error_code=NULL,row_version=row_version+1 WHERE id=:s"),{'j':newjob,'s':sid})
            else:raise ApiError(409,'SESSION_STATE_CONFLICT','当前状态不能执行此操作')
            result=self._snapshot(c,sid)
        self.wake();return result

    def continue_text(self,token,sid):
        """Explicit user fallback; never automatically replays an unknown provider call."""
        with self.db.authenticated(token) as (c,who):
            lock_workspace(c,who);s=self._session(c,sid,True)
            if s['interaction_mode']!='text' or s['status']!='needs_attention' or s['error_code']!='VOICE_TEXT_CONTINUE':return
            messages=[dict(x) for x in c.execute(text('SELECT id,role,body,topic,action,root_id,intent FROM app.mock_interview_messages WHERE session_id=:s ORDER BY sequence_no'),{'s':sid}).mappings()]
            last=messages[-1] if messages else None
            if last and last['role']=='assistant' and last['intent']!='partial_question':
                c.execute(text("UPDATE app.mock_interview_sessions SET status='waiting_user',waiting_since=clock_timestamp(),error_code=NULL WHERE id=:s"),{'s':sid})
            else:
                bid,_=freeze(c,'mock_interview',s['role']+' '+s['jd'])
                kind='mock_turn' if messages else 'mock_prepare'
                job=self._enqueue(c,s,kind,self._context(c,s,messages,'clarify' if last and last['intent']=='partial_question' else 'answer'),bid)
                c.execute(text("UPDATE app.mock_interview_sessions SET status='generating',current_job_id=:j,error_code=NULL WHERE id=:s"),{'j':job,'s':sid})
        self.wake()

    def draft(self,token,sid,payload):
        with self.db.authenticated(token) as (c,who):
            s=self._session(c,sid,True)
            if s['status'] not in ('waiting_user','generating','paused') or payload.question_id!=s['current_question_id']:
                raise ApiError(409,'DRAFT_CONFLICT','当前问题已变化，输入已保留')
            old=c.execute(text('SELECT row_version FROM app.mock_interview_drafts WHERE session_id=:s FOR UPDATE'),{'s':sid}).scalar() or 0
            if old!=payload.row_version:raise ApiError(409,'DRAFT_CONFLICT','草稿已在其他页面更新')
            return dict(c.execute(text('''INSERT INTO app.mock_interview_drafts(workspace_id,owner_user_id,session_id,question_id,body) VALUES(:w,:u,:s,:q,:body)
              ON CONFLICT(session_id) DO UPDATE SET question_id=EXCLUDED.question_id,body=EXCLUDED.body,row_version=app.mock_interview_drafts.row_version+1,updated_at=now() RETURNING body,question_id,row_version'''),
              {'w':who['workspace_id'],'u':who['user_id'],'s':sid,'q':payload.question_id,'body':payload.body}).mappings().one())

    def events(self,token,sid,after):
        with self.db.authenticated(token) as (c,_):
            self._session(c,sid)
            return [dict(x) for x in c.execute(text('SELECT sequence_no,kind,job_id,data FROM app.mock_interview_events WHERE session_id=:s AND sequence_no>:n ORDER BY sequence_no LIMIT 100'),{'s':sid,'n':after}).mappings()]

    def report(self,token,sid):
        with self.db.authenticated(token) as (c,_):
            s=self._session(c,sid)
            if s['status']!='ended':raise ApiError(409,'REPORT_NOT_READY','面试结束后可查看复盘')
            rpc(c, 'SELECT app.mock_reconcile(:s)', {'s': sid})
            reviews=[dict(x) for x in c.execute(text('''SELECT r.root_id,r.job_id,r.result,j.status,j.error_code,j.attempt,j.payload,m.topic,m.body AS question,m.sources
              FROM app.mock_interview_reviews r JOIN app.coaching_jobs j ON j.id=r.job_id JOIN app.mock_interview_messages m ON m.id=r.root_id
              WHERE r.session_id=:s ORDER BY m.sequence_no'''),{'s':sid}).mappings()]
            weights={x['name']:x['weight'] for x in s['blueprint'].get('competencies',[])}
            observed={}
            for r in reviews:
                r['can_retry'], r['retry_blocked_reason'] = retry_state(r)
                r.pop('payload', None)
                if r['result']:
                    for name in r['result']['competencies']:observed.setdefault(name,[]).append(r['result']['score'])
            denom=sum(weights.get(name,1) for name in observed)
            score=round(sum(sum(scores)/len(scores)*weights.get(name,1) for name,scores in observed.items())/denom,1) if denom else None
            status='running' if s['interaction_mode']=='voice' and s['report_status']=='not_requested' else ('ready' if all(x['result'] for x in reviews) else ('running' if any(x['status'] in ('queued','running','saved') for x in reviews) else 'partial'))
            practice_available = bool(self.practice and s["interaction_mode"] == "text" and not
                c.scalar(text("SELECT app.practice_has_voice(:s)"), {"s": sid}))
            suggestions = self.practice.suggestions(c, s, reviews) if practice_available else []
            for r in reviews:
                if r['result']:
                    r['result'].pop('practice_candidates', None)
            return {'status':status,'reviews':reviews,'score':score,'practice_available':practice_available,
                'practice_suggestions':suggestions[:3],
                'competencies':[{'name':n,'weight':w,'covered':n in observed} for n,w in weights.items()],
                'limitations':'AI练习评价，依据本场回答；技术结论未独立核验。未覆盖能力不计0分，分数不能代表招聘结果。'}

    def retry_review(self,token,sid,root_id,key):
        with self.db.authenticated(token) as (c,who):
            lock_workspace(c,who);s=self._session(c,sid,True)
            if s['status']!='ended':raise ApiError(409,'REPORT_NOT_READY','请先结束面试')
            rpc(c, 'SELECT app.mock_reconcile(:s)', {'s': sid})
            prior=c.execute(text("SELECT id FROM app.coaching_jobs WHERE request_key=:k AND resource_id=:s AND kind='mock_review'"),{'k':key,'s':sid}).scalar()
            if prior:return {'id':prior}
            row=c.execute(text('''SELECT j.* FROM app.mock_interview_reviews r JOIN app.coaching_jobs j ON j.id=r.job_id
              WHERE r.session_id=:s AND r.root_id=:root'''),{'s':sid,'root':root_id}).mappings().first()
            retryable, reason = retry_state(row)
            if not retryable:
                raise ApiError(409,'RETRY_UNAVAILABLE',reason or '该话题正在处理或已经完成，请刷新状态')
            bid,_=freeze(c,'mock_grading',s['role']+' '+s['jd'],grading=True)
            messages=[dict(x) for x in c.execute(text('SELECT id,role,body,intent FROM app.mock_interview_messages WHERE session_id=:s AND root_id=:r ORDER BY sequence_no'),{'s':sid,'r':root_id}).mappings()]
            payload={'epoch':s['epoch'],'root_id':str(root_id),'blueprint':s['blueprint'],'target':{'role':s['role'],'jd':s['jd'],'company':s['company']},'messages':messages}
            jid=self._enqueue(c,s,'mock_review',payload,bid,key)
            rpc(c,'SELECT app.coaching_retry_link(:old,:new)',{'old':row['id'],'new':jid})
            rpc(c,'SELECT app.mock_review_rebind(:s,:root,:old,:new)',{'s':sid,'root':root_id,'old':row['id'],'new':jid})
        self.wake();return {'id':jid}

    def explain(self,token,sid,payload,key):
        with self.db.authenticated(token) as (c,who):
            lock_workspace(c,who);s=self._session(c,sid)
            if s['status']!='ended':raise ApiError(409,'REPORT_NOT_READY','结束面试后可以继续讲解')
            review=c.execute(text('SELECT result FROM app.mock_interview_reviews WHERE session_id=:s AND root_id=:r'),{'s':sid,'r':payload.root_id}).scalar()
            if not review:raise ApiError(409,'REPORT_NOT_READY','该话题的评价尚未生成')
            prior=c.execute(text('SELECT id,payload_hash FROM app.coaching_jobs WHERE request_key=:key'),{'key':key}).mappings().first()
            hashed=digest(payload.model_dump(mode='json'))
            if prior:
                existing=c.execute(text("SELECT payload FROM app.coaching_jobs WHERE id=:id AND resource_id=:s AND kind='mock_explain'"),{'id':prior['id'],'s':sid}).scalar()
                if existing is None or existing.get('root_id')!=str(payload.root_id) or existing.get('question')!=payload.question:
                    raise ApiError(409,'IDEMPOTENCY_CONFLICT','请求标识已用于不同讲解')
                return {'id':prior['id']}
            messages=[dict(x) for x in c.execute(text('SELECT id,role,body FROM app.mock_interview_messages WHERE session_id=:s AND root_id=:r ORDER BY sequence_no'),{'s':sid,'r':payload.root_id}).mappings()]
            history=[dict(x) for x in c.execute(text("""SELECT payload->>'question' AS question,left(result->>'body',2500) AS answer
              FROM app.coaching_jobs WHERE resource_id=:s AND kind='mock_explain' AND status='succeeded'
              AND payload->>'root_id'=:root ORDER BY created_at DESC,id DESC LIMIT 3"""),{'s':sid,'root':str(payload.root_id)}).mappings()][::-1]
            bid,_=freeze(c,'mock_explain',payload.question)
            jid=self._enqueue(c,s,'mock_explain',{'epoch':s['epoch'],'root_id':str(payload.root_id),'messages':messages,'review':review,'question':payload.question,'learning_history':history},bid,key)
        self.wake();return {'id':jid}

    def explanation(self,token,sid,jid):
        with self.db.authenticated(token) as (c,_):
            self._session(c,sid)
            rpc(c,'SELECT app.mock_reconcile(:s)',{'s':sid})
            row=c.execute(text("SELECT status,error_code,result FROM app.coaching_jobs WHERE id=:id AND resource_id=:s AND kind='mock_explain'"),{'id':jid,'s':sid}).mappings().first()
            if not row:raise ApiError(404,'RESOURCE_NOT_FOUND','讲解任务不存在')
            result=dict(row)
            if row['status']!='succeeded':result['result']=None
            result['progress']=c.scalar(text("""SELECT data->>'text' FROM app.mock_interview_events
              WHERE session_id=:s AND job_id=:j AND kind='learning_progress' ORDER BY sequence_no DESC LIMIT 1"""),
              {'s':sid,'j':jid}) if row['status']=='running' else ''
            return result

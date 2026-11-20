import hashlib
from uuid import UUID
from sqlalchemy import text

from backend.core.errors import ApiError
from backend.modules.link_imports.urls import from_share
from backend.modules.sources.service import lock_workspace

FIELDS = '''j.id,j.platform,j.canonical_url,j.title,j.status,j.error_code,j.row_version,j.created_at,
j.image_count,j.acquired_at,j.clear_requested,COALESCE(j.document_id,parent.document_id) AS document_id,
COALESCE(j.image_import_id,parent.image_import_id) AS image_import_id,j.extraction_job_id,j.duplicate_job_id,
i.status AS image_status,COALESCE(i.extraction_job_id,j.extraction_job_id,parent.extraction_job_id) AS review_job_id,
e.status AS extraction_status,e.review_origin'''
FROM = ''' FROM app.link_imports j LEFT JOIN app.link_imports parent ON parent.id=j.duplicate_job_id
LEFT JOIN app.image_imports i ON i.id=COALESCE(j.image_import_id,parent.image_import_id)
LEFT JOIN app.extraction_jobs e ON e.id=COALESCE(i.extraction_job_id,j.extraction_job_id,parent.extraction_job_id)'''


class LinkImportService:
    def __init__(self, db, vault): self.db, self.vault = db, vault

    def create(self, token, payload, key):
        link = from_share(payload.share_text)
        digest = hashlib.sha256((link.fetch_url + ':' + payload.mode).encode()).hexdigest()
        with self.db.authenticated(token) as (c, who):
            lock_workspace(c,who)
            prior = c.execute(text('SELECT id,payload_hash FROM app.link_imports WHERE client_request_id=:key'),{'key':key}).mappings().first()
            if prior:
                if prior['payload_hash'] != digest: raise ApiError(409,'IDEMPOTENCY_CONFLICT','相同请求标识不能用于不同链接')
                return {'id':prior['id']}
            prior = c.scalar(text("""SELECT id FROM app.link_imports WHERE platform=:p AND canonical_url=:url
                AND status NOT IN ('cancelled','failed') ORDER BY created_at LIMIT 1"""),{'p':link.platform,'url':link.canonical_url})
            if prior: return {'id':prior}
            counts = c.execute(text("""SELECT count(*) FILTER(WHERE status IN ('queued','acquiring','waiting_login')) AS active,
                count(*) FILTER(WHERE created_at>now()-interval '24 hours') AS daily FROM app.link_imports""")).mappings().one()
            model_budget = c.scalar(text('SELECT app.extraction_budget()'))
            if counts['active'] + model_budget['active'] >= 5 or counts['daily'] + model_budget['daily'] >= 30:
                raise ApiError(429,'LINK_TASK_LIMIT','同时最多5个导入任务，24小时导入/抽取最多30次')
            configs = {}
            for purpose in ('chat','vision'):
                configs[purpose] = c.execute(text('''SELECT id,row_version FROM app.model_configs
                  WHERE purpose=:purpose AND is_default AND enabled AND deleted_at IS NULL'''),{'purpose':purpose}).mappings().first()
            if not configs['chat']: raise ApiError(422,'MODEL_NOT_FOUND','请先在模型设置中保存默认聊天模型')
            v = configs['vision']
            jid = c.scalar(text('''INSERT INTO app.link_imports(workspace_id,owner_user_id,platform,external_id,canonical_url,
              url_ciphertext,client_request_id,payload_hash,mode,chat_config_id,chat_config_version,vision_config_id,vision_config_version)
              VALUES(:w,:u,:p,:ext,:url,:cipher,:key,:hash,:mode,:c,:cv,:v,:vv) RETURNING id'''),{
                'w':who['workspace_id'],'u':who['user_id'],'p':link.platform,'ext':link.external_id,'url':link.canonical_url,
                'cipher':self.vault.encrypt(link.fetch_url),'key':key,'hash':digest,'mode':payload.mode,
                'c':configs['chat']['id'],'cv':configs['chat']['row_version'],'v':v['id'] if v else None,'vv':v['row_version'] if v else None})
            return {'id':jid}

    def list(self,token,page=1):
        with self.db.authenticated(token) as (c,_):
            rows = c.execute(text('SELECT '+FIELDS+FROM+' ORDER BY j.created_at DESC,j.id DESC LIMIT 21 OFFSET :offset'),{'offset':(page-1)*20}).mappings().all()
            return {'items':[dict(r) for r in rows[:20]],'has_more':len(rows)>20,'page':page,
                    'worker_online':bool(c.scalar(text('SELECT app.link_worker_online()')))}

    def action(self,token,jid,payload):
        with self.db.authenticated(token) as (c,who):
            lock_workspace(c,who)
            job=c.execute(text('SELECT * FROM app.link_imports WHERE id=:id FOR UPDATE'),{'id':jid}).mappings().first()
            if not job: raise ApiError(404,'LINK_IMPORT_NOT_FOUND','链接导入任务不存在')
            if payload.row_version != job['row_version']: raise ApiError(409,'VERSION_CONFLICT','状态已变化，请刷新后操作')
            if payload.action == 'disconnect':
                # Clear this user's dedicated platform profile, never their normal browser.
                c.execute(text("""UPDATE app.link_imports SET status='cancelled',lease_token=NULL,lease_until=NULL
                 WHERE platform=:p AND status IN ('queued','acquiring','waiting_login','failed')"""),{'p':job['platform']})
                c.execute(text('UPDATE app.link_imports SET clear_requested=true,lease_token=NULL,lease_until=NULL WHERE id=:id'),{'id':jid})
                return
            if payload.action == 'cancel':
                if job['status'] in ('submitted','duplicate'): raise ApiError(409,'LINK_ALREADY_SUBMITTED','已开始识别/整理，请在对应任务中取消')
                c.execute(text("UPDATE app.link_imports SET status='cancelled',lease_token=NULL,lease_until=NULL WHERE id=:id"),{'id':jid}); return
            if job['status'] == 'acquiring' and (job['lease_until'] is not None):
                live=c.scalar(text('SELECT :deadline > now()'),{'deadline':job['lease_until']})
                if live: raise ApiError(409,'LINK_STILL_RUNNING','正在获取，请稍后查看，无需重复提交')
            if job['status'] not in ('failed','waiting_login','acquiring') or not job['url_ciphertext']:
                raise ApiError(409,'LINK_NOT_RETRYABLE','请在对应识别/整理任务中处理，获取阶段无需重试')
            if job['vision_config_id'] is None:
                cfg=c.execute(text("SELECT id,row_version FROM app.model_configs WHERE purpose='vision' AND is_default AND enabled AND deleted_at IS NULL")).mappings().first()
                if cfg: c.execute(text('UPDATE app.link_imports SET vision_config_id=:id,vision_config_version=:v WHERE id=:j'),{'id':cfg['id'],'v':cfg['row_version'],'j':jid})
            c.execute(text("""UPDATE app.link_imports SET status='queued',interactive=:interactive,error_code=NULL,
                lease_token=NULL,lease_until=NULL WHERE id=:id"""),{'id':jid,'interactive':payload.action=='connect'})

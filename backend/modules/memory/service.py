import json
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from backend.core.errors import ApiError

ERRORS = {
    'RESOURCE_NOT_FOUND': (404, '记忆不存在或已删除'),
    'VERSION_CONFLICT': (409, '内容已变化，请保留草稿并刷新后重试'),
    'MEMORY_LIMIT': (409, '最多保存1000条记忆，请先整理不再需要的内容'),
    'PERSONALIZATION_CHANGED': (409, '个人上下文已变化，请重新提交'),
    'MODEL_CONFIG_CHANGED': (409, '请先配置可用的聊天模型'),
    'BUDGET_EXCEEDED': (429, '今日任务数量已达上限，请稍后重试'),
    'IDEMPOTENCY_CONFLICT': (409, '请求标识已用于不同内容'),
    'SESSION_STATE_CONFLICT': (409, '会话已更新，请保留输入并刷新状态'),
    'DRAFT_CONFLICT': (409, '其他页面已修改草稿，当前输入已保留'),
}


def rpc(c, function, params):
    try:
        return c.scalar(text(function), params)
    except DBAPIError as exc:
        code = getattr(getattr(exc.orig, 'diag', None), 'message_primary', '')
        if code in ERRORS:
            raise ApiError(ERRORS[code][0], code, ERRORS[code][1]) from None
        raise


class MemoryService:
    def __init__(self, db):
        self.db = db

    def settings(self, token):
        with self.db.authenticated(token) as (c, _):
            c.execute(text('SELECT app.personalization_init()'))
            return dict(c.execute(text('SELECT revision,use_profile,use_memory,auto_record FROM app.personalization_settings')).mappings().one())

    def list(self, token, query='', state='', kind='', before=None):
        with self.db.authenticated(token) as (c, _):
            rows = c.execute(text('''SELECT m.*,CASE WHEN m.origin='manual' THEN true ELSE EXISTS(
              SELECT 1 FROM app.memory_evidence e WHERE e.item_id=m.id AND app.memory_source_valid(e.source_id)) END AS evidence_available
              FROM app.memory_items m WHERE state<>'forgotten' AND (:state='' OR state=:state)
              AND (:kind='' OR kind=:kind) AND (content ILIKE :q OR topic ILIKE :q)
              AND (CAST(:before AS uuid) IS NULL OR (updated_at,id)<(SELECT updated_at,id FROM app.memory_items WHERE id=CAST(:before AS uuid)))
              ORDER BY updated_at DESC,id DESC LIMIT 31'''),
              {'state': state, 'kind': kind, 'q': '%' + query.replace('\\', '\\\\').replace('%', '\\%').replace('_', '\\_') + '%', 'before': before}).mappings().all()
            return {'items': [dict(x) for x in rows[:30]], 'next_cursor': rows[29]['id'] if len(rows) > 30 else None}

    def detail(self, token, mid):
        with self.db.authenticated(token) as (c, _):
            row = c.execute(text("SELECT * FROM app.memory_items WHERE id=:id AND state<>'forgotten'"), {'id': mid}).mappings().first()
            if not row:
                raise ApiError(404, 'RESOURCE_NOT_FOUND', '记忆不存在或已删除')
            evidence = c.execute(text('''SELECT e.source_id,e.quote,e.start_cp,e.end_cp,s.source_kind,s.parent_id,s.title,s.created_at
              FROM app.memory_evidence e JOIN app.memory_sources s ON s.id=e.source_id
              WHERE e.item_id=:id AND app.memory_source_valid(s.id) ORDER BY s.created_at DESC LIMIT 20'''), {'id': mid}).mappings()
            history = c.execute(text('SELECT action,created_at FROM app.memory_changes WHERE item_id=:id ORDER BY created_at DESC LIMIT 20'), {'id': mid}).mappings()
            return {**dict(row), 'evidence': [dict(x) for x in evidence], 'history': [dict(x) for x in history]}

    def write(self, token, operation, payload, mid=None):
        with self.db.authenticated(token) as (c, _):
            result = rpc(c, 'SELECT app.memory_write(:op,:id,CAST(:p AS jsonb))',
                       {'op': operation, 'id': mid, 'p': json.dumps(payload, ensure_ascii=False)})
            return {k:result[k] for k in ('revision','use_profile','use_memory','auto_record')} if operation=='settings' else result

    def jobs(self, token):
        with self.db.authenticated(token) as (c, _):
            return {'items': [dict(x) for x in c.execute(text("""SELECT id,status,error_code,created_at,finished_at,usage
                FROM app.coaching_jobs WHERE kind='memory' ORDER BY created_at DESC LIMIT 10""")).mappings()]}

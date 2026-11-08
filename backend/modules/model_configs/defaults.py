"""Change only the default selection, without resubmitting credentials or model parameters."""
from uuid import UUID

from sqlalchemy import text

from backend.core.errors import ApiError
from backend.infrastructure.database.session import Database
from backend.modules.sources.service import lock_workspace


def select_default(db: Database, token: str | None, config_id: UUID, expected: int,
                   *, embedding: bool = False) -> dict[str, object]:
    table = 'embedding_configs' if embedding else 'model_configs'
    with db.authenticated(token) as (c, who):
        lock_workspace(c, who)
        row = c.execute(text(f'SELECT id,row_version,enabled,is_default'+('' if embedding else ',purpose')+
            f' FROM app.{table} WHERE id=:id AND deleted_at IS NULL FOR UPDATE'), {'id':config_id}).mappings().first()
        if not row:
            raise ApiError(404, 'EMBEDDING_CONFIG_NOT_FOUND' if embedding else 'MODEL_NOT_FOUND',
                           '模型配置不存在或不可访问')
        if not row['enabled']:
            raise ApiError(422,'MODEL_DISABLED','请先启用该模型，再设为默认')
        if row['row_version'] != expected:
            raise ApiError(409,'VERSION_CONFLICT','模型配置已变化，请刷新列表后重试')
        if row['is_default']:
            return {'id':row['id'],'row_version':row['row_version'],'is_default':True}
        params = {'id':config_id,'w':who['workspace_id'],'u':who['user_id']}
        scope = 'workspace_id=:w AND owner_user_id=:u'
        if not embedding:
            scope += ' AND purpose=:purpose'
            params['purpose'] = row['purpose']
        c.execute(text(f'UPDATE app.{table} SET is_default=false WHERE {scope} AND is_default AND id<>:id'),params)
        result = c.execute(text(f'UPDATE app.{table} SET is_default=true WHERE id=:id RETURNING id,row_version,is_default'),params).mappings().one()
        return dict(result)

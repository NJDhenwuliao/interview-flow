"""Guard concurrent context changes and source revocation for adaptive coaching."""
from pathlib import Path
from alembic import op
from sqlalchemy import text

revision='0035_coaching_guards'
down_revision='0034_personalization_context'
branch_labels=None
depends_on=None

def replace(signature,old,new):
    definition=op.get_bind().scalar(text('SELECT pg_get_functiondef(CAST(:s AS regprocedure))'),{'s':'app.'+signature})
    if definition.count(old)!=1:raise RuntimeError('Unexpected prior function: '+signature)
    op.execute(definition.replace(old,new))

def upgrade():
    op.execute(Path(__file__).with_suffix('.sql').read_text(encoding='utf-8'))
    replace('personalization_freeze(text,jsonb,jsonb)',
        'INSERT INTO app.personalization_bundles(workspace_id,owner_user_id,purpose,profile_version,revocation_epoch,context)',
        """IF p_context ? 'settings_revision' AND (p_context->>'settings_revision')::bigint<>s.revision THEN RAISE EXCEPTION 'PERSONALIZATION_CHANGED'; END IF;
 INSERT INTO app.personalization_bundles(workspace_id,owner_user_id,purpose,profile_version,revocation_epoch,context)""")
    replace('mock_job_valid(uuid)',"IF s.id IS NULL OR s.deleted_at IS NOT NULL", "IF NOT app.mock_sources_valid(s.id) THEN RETURN false; END IF; IF s.id IS NULL OR s.deleted_at IS NOT NULL")
    replace('memory_write(text,uuid,jsonb)',"UPDATE app.memory_items SET content=p->>'content',topic=lower(btrim(p->>'topic')),kind=p->>'kind',state=p->>'state',",
        """UPDATE app.memory_items SET origin=CASE WHEN content IS DISTINCT FROM p->>'content' OR topic IS DISTINCT FROM lower(btrim(p->>'topic'))
          OR (state='needs_review' AND p->>'state'='active') THEN 'manual' ELSE origin END,
          content=p->>'content',topic=lower(btrim(p->>'topic')),kind=p->>'kind',state=p->>'state',""")

def downgrade():
    raise RuntimeError('Use a reviewed forward migration.')

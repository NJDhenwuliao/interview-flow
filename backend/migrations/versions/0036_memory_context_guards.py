"""Keep withdrawn sources out of memory and enrich bounded evidence context."""
from pathlib import Path
from alembic import op
from sqlalchemy import text

revision='0036_memory_context_guards'
down_revision='0035_coaching_guards'
branch_labels=None
depends_on=None

def replace(signature,old,new):
    definition=op.get_bind().scalar(text('SELECT pg_get_functiondef(CAST(:s AS regprocedure))'),{'s':'app.'+signature})
    if definition.count(old)!=1:raise RuntimeError('Unexpected prior function: '+signature)
    op.execute(definition.replace(old,new))

def upgrade():
    op.execute(Path(__file__).with_suffix('.sql').read_text(encoding='utf-8'))
    replace('memory_source_valid(uuid)',
        "WHERE m.id=s.id AND m.role='user' AND i.owner_user_id=s.owner_user_id AND i.deleted_at IS NULL)",
        "WHERE m.id=s.id AND m.role='user' AND i.owner_user_id=s.owner_user_id AND i.deleted_at IS NULL AND app.mock_sources_valid(i.id))")
    replace('memory_queue(uuid)',
        "SELECT id,body,title,source_kind,created_at FROM app.memory_sources a",
        "SELECT id,body,title,source_kind,created_at,app.memory_source_context(id) AS context FROM app.memory_sources a")
    replace('memory_write(text,uuid,jsonb)',
        "RETURN to_jsonb(m); END IF;",
        """IF m.state='forgotten' OR m.content IS DISTINCT FROM p->>'content' OR m.topic IS DISTINCT FROM lower(btrim(p->>'topic'))
          OR m.kind IS DISTINCT FROM p->>'kind' THEN RAISE EXCEPTION 'IDEMPOTENCY_CONFLICT'; END IF; RETURN to_jsonb(m); END IF;""")

def downgrade():
    raise RuntimeError('Use a reviewed forward migration.')

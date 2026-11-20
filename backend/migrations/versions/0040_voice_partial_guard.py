"""Do not grade an interruption to an unconfirmed spoken question as an answer."""
from alembic import op
from sqlalchemy import text

revision='0040_voice_partial_guard'
down_revision='0039_realtime_voice'
branch_labels=None
depends_on=None


def upgrade():
    definition=op.get_bind().scalar(text("SELECT pg_get_functiondef('app.voice_runtime(uuid,bigint,uuid,text,jsonb)'::regprocedure)"))
    old="CASE WHEN (SELECT intent FROM app.mock_interview_messages WHERE id=s.current_question_id)='partial_question' THEN 'clarify' ELSE 'answer' END"
    new="""CASE WHEN (SELECT intent FROM app.mock_interview_messages WHERE id=s.current_question_id)='partial_question'
      OR COALESCE((SELECT delivery<>'complete' FROM app.voice_generations WHERE session_id=p_id ORDER BY created_at DESC,id DESC LIMIT 1),false)
      THEN 'clarify' ELSE 'answer' END"""
    if definition.count(old)!=1:raise RuntimeError('Unexpected voice answer projection')
    op.execute(definition.replace(old,new))


def downgrade():
    raise RuntimeError('Use a reviewed forward migration.')

"""Separate bounded review/learning lanes and persist scoped learning stream progress."""
from pathlib import Path
from alembic import op
from sqlalchemy import text

revision = '0038_mock_learning_stream'
down_revision = '0037_mock_recovery'
branch_labels = None
depends_on = None


def upgrade():
    op.execute(Path(__file__).with_suffix('.sql').read_text(encoding='utf-8'))
    definition = op.get_bind().scalar(text("SELECT pg_get_functiondef('app.coaching_claim(text)'::regprocedure)"))
    old = "CASE WHEN p_lane='live' THEN kind IN ('mock_prepare','mock_turn') ELSE kind NOT IN ('mock_prepare','mock_turn') END"
    new = """CASE WHEN p_lane='live' THEN kind IN ('mock_prepare','mock_turn')
      WHEN p_lane='review' THEN kind='mock_review' WHEN p_lane='learning' THEN kind='mock_explain'
      WHEN p_lane='memory' THEN kind='memory' WHEN p_lane='background' THEN kind NOT IN ('mock_prepare','mock_turn') ELSE false END"""
    if definition.count(old) != 1:raise RuntimeError('Unexpected coaching_claim function')
    op.execute(definition.replace(old,new))
    definition=op.get_bind().scalar(text("SELECT pg_get_functiondef('app.coaching_retry_link(uuid,uuid)'::regprocedure)"))
    if definition.count("::integer,1)<2")!=1 or definition.count("b.payload->>'response_version'='2'")!=1:
        raise RuntimeError('Unexpected coaching_retry_link function')
    op.execute(definition.replace('::integer,1)<2','::integer,1)<3').replace("b.payload->>'response_version'='2'","b.payload->>'response_version'='3'"))
    definition=op.get_bind().scalar(text("SELECT pg_get_functiondef('app.mock_reports_enqueue(uuid)'::regprocedure)"))
    if definition.count("'response_version',2")!=1:raise RuntimeError('Unexpected mock_reports_enqueue function')
    op.execute(definition.replace("'response_version',2","'response_version',3"))


def downgrade():
    raise RuntimeError('Use a reviewed forward migration.')

"""Evidence-based practice, using the existing coaching leases."""
from pathlib import Path

from alembic import op
from sqlalchemy import text

revision = "0042_evidence_practice"
down_revision = "0041_link_imports"
branch_labels = None
depends_on = None


def replace(signature, old, new):
    definition = op.get_bind().scalar(text("SELECT pg_get_functiondef(CAST(:f AS regprocedure))"), {"f": signature})
    if definition.count(old) != 1:
        raise RuntimeError(f"Unexpected definition for {signature}")
    op.execute(definition.replace(old, new))


def upgrade():
    op.execute(Path(__file__).with_suffix(".sql").read_text(encoding="utf-8"))
    replace("app.coaching_claim(text)", "WHEN p_lane='memory' THEN kind='memory'",
            "WHEN p_lane='practice' THEN kind='practice_assess' WHEN p_lane='memory' THEN kind='memory'")
    replace("app.coaching_claim(text)", "WHEN p_lane='background' THEN kind NOT IN ('mock_prepare','mock_turn')",
            "WHEN p_lane='background' THEN kind NOT IN ('mock_prepare','mock_turn','practice_assess')")
    replace("app.coaching_valid(uuid)", "IF j.kind<>'memory'",
            "IF j.kind='practice_assess' AND NOT app.practice_job_valid(j.id) THEN RETURN false; END IF; IF j.kind<>'memory'")
    replace("app.coaching_start(uuid,uuid)", "'payload',j.payload,",
            "'payload',CASE WHEN j.kind='practice_assess' THEN app.practice_model_input(j.id) ELSE j.payload END,")


def downgrade():
    raise RuntimeError("Use a reviewed forward migration.")

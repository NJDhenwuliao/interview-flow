"""Optional reference evidence for explicitly marked general answers."""
from alembic import op
from sqlalchemy import text

revision = "0026_general_answers"
down_revision = "0025_default_embedding_config"
branch_labels = None
depends_on = None


def replace_function(signature, old, new):
    definition = op.get_bind().execute(text(
        "SELECT pg_get_functiondef(CAST(:s AS regprocedure))"), {"s": "app." + signature}).scalar_one()
    if definition.count(old) != 1:
        raise RuntimeError(f"Unexpected prior definition: {signature}")
    # CREATE OR REPLACE retains the existing executor owner and narrow ACL.
    op.execute(definition.replace(old, new))


def upgrade():
    op.execute("""ALTER TABLE app.answer_generation_jobs ADD COLUMN answer_mode text NOT NULL
      DEFAULT 'grounded' CHECK(answer_mode IN ('grounded','general'))""")
    replace_function("answer_dependencies(uuid,boolean)",
                     "AND EXISTS(SELECT 1 FROM app.answer_job_evidence e WHERE e.job_id=j.id)",
                     """AND ((j.answer_mode='grounded' AND EXISTS(
                       SELECT 1 FROM app.answer_job_evidence e WHERE e.job_id=j.id))
                       OR (j.answer_mode='general' AND NOT EXISTS(
                         SELECT 1 FROM app.answer_job_evidence e WHERE e.job_id=j.id)
                         AND NOT EXISTS(SELECT 1 FROM app.answer_job_sources s WHERE s.job_id=j.id)))""")
    replace_function("claim_answer()", "'provider',job.provider", "'answer_mode',job.answer_mode,'provider',job.provider")
    replace_function("finish_answer(uuid,uuid,jsonb,jsonb,text)",
                     "OR (entry->>'kind' NOT IN ('follow_up','limitations') AND jsonb_array_length(entry->'evidence')=0)",
                     """OR (job.answer_mode='grounded' AND entry->>'kind' NOT IN ('follow_up','limitations')
                       AND jsonb_array_length(entry->'evidence')=0)
                       OR (job.answer_mode='general' AND jsonb_array_length(entry->'evidence')<>0)""")
    replace_function("interview_invocation(uuid,uuid,text,jsonb)",
                     "IF s.call_count>=2+s.question_limit*(1+s.followup_limit)+s.retry_count THEN",
                     """IF s.call_count>=(CASE WHEN s.policy_version='training_policy_v1' THEN 1 ELSE 2 END)
                       +s.question_limit*(1+s.followup_limit)+s.retry_count THEN""")
    replace_function("interview_worker_step(uuid,uuid,text,jsonb)",
                     "SET status='awaiting_confirmation',plan_hash=p_data->>'hash'",
                     """SET status=CASE WHEN s.policy_version='training_policy_v1' THEN 'processing'
                       ELSE 'awaiting_confirmation' END,plan_hash=p_data->>'hash'""")


def downgrade():
    raise RuntimeError("Use a reviewed forward migration; destructive downgrade disabled.")

"""Freeze bounded interview source context for learning-oriented answers."""
from alembic import op
from sqlalchemy import text

revision = "0028_answer_learning_context"
down_revision = "0027_study_context"
branch_labels = None
depends_on = None


def replace_function(signature, old, new):
    definition = op.get_bind().execute(text("SELECT pg_get_functiondef(CAST(:s AS regprocedure))"),
                                       {"s": "app."+signature}).scalar_one()
    if definition.count(old) != 1:
        raise RuntimeError("Unexpected prior definition: "+signature)
    op.execute(definition.replace(old, new))


def upgrade():
    op.execute("""ALTER TABLE app.answer_generation_jobs ADD COLUMN interview_context jsonb NOT NULL
      DEFAULT '[]' CHECK(jsonb_typeof(interview_context)='array' AND jsonb_array_length(interview_context)<=3
        AND octet_length(interview_context::text)<=16000)""")
    replace_function("claim_answer()", "'answer_mode',job.answer_mode,",
                     "'prompt_version',job.prompt_version,'interview_context',job.interview_context,'answer_mode',job.answer_mode,")
    # Missing/revoked sources invalidate answers even if another merged source remains.
    # Classification/profile changes invalidate pending generation, historical answers
    # retain the old version while those original sources remain accessible.
    replace_function("answer_dependencies(uuid,boolean)",
                     "WHERE j.id=p_job AND (NOT p_current OR q.current_version_id=j.question_version_id)",
                     """WHERE j.id=p_job AND (NOT p_current OR q.current_version_id=j.question_version_id)
          AND NOT EXISTS(SELECT 1 FROM jsonb_array_elements(j.interview_context) ctx WHERE NOT EXISTS(
            SELECT 1 FROM app.occurrence_question_links cl
            JOIN app.question_occurrences co ON co.id=cl.occurrence_id AND co.workspace_id=w.id
              AND co.review_state='approved' AND co.invalidated_at IS NULL
            JOIN app.extraction_jobs cx ON cx.id=co.extraction_job_id AND cx.status='approved'
              AND cx.workspace_id=w.id AND cx.owner_user_id=u.id
            JOIN app.documents cd ON cd.id=cx.document_id AND cd.workspace_id=w.id AND cd.owner_user_id=u.id
              AND cd.deleted_at IS NULL AND cd.current_version_id=cx.document_version_id
              AND cd.publication_state<>'withdrawn' AND cd.license_state<>'revoked'
            JOIN app.document_versions dv ON dv.id=cx.document_version_id AND dv.content_status='available'
            JOIN app.real_interview_rounds cr ON cr.id=co.round_id
            JOIN app.real_interview_cases cc ON cc.id=cr.case_id
            JOIN app.real_interview_case_versions cv ON cv.id=cc.current_version_id
            WHERE cl.question_id=q.id AND cl.workspace_id=w.id AND cl.status='accepted' AND cl.valid_to IS NULL
              AND co.id::text=ctx->>'occurrence_id' AND cd.id::text=ctx->>'document_id'
              AND dv.id::text=ctx->>'document_version_id'
              AND (NOT p_current OR (cv.id::text=ctx->>'case_version_id'
                AND cv.target_profile_version_id::text=ctx->>'profile_version_id'
                AND COALESCE((SELECT max(version_no) FROM app.occurrence_classifications
                  WHERE occurrence_id=co.id),0)=(ctx->>'classification_version')::integer))))""")


def downgrade():
    raise RuntimeError("Use a reviewed forward migration; destructive downgrade disabled.")

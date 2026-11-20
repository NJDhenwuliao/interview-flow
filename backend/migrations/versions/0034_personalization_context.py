"""Scene-specific personal context for existing learning jobs; preserve legacy contracts."""
from pathlib import Path
from alembic import op
from sqlalchemy import text

revision='0034_personalization_context'
down_revision='0033_dynamic_mock_interviews'
branch_labels=None
depends_on=None


def replace(signature,old,new):
    definition=op.get_bind().scalar(text('SELECT pg_get_functiondef(CAST(:s AS regprocedure))'),{'s':'app.'+signature})
    if definition.count(old)!=1:raise RuntimeError('Unexpected prior function: '+signature)
    op.execute(definition.replace(old,new))


def upgrade():
    op.execute(Path(__file__).with_suffix('.sql').read_text(encoding='utf-8'))
    for table in ('answer_generation_jobs','study_previews','interview_sessions'):
        op.execute(f'ALTER TABLE app.{table} ADD COLUMN personalization_bundle_id uuid REFERENCES app.personalization_bundles(id)')
    op.execute('GRANT UPDATE(personalization_bundle_id) ON app.study_previews TO interviewflow_app')
    replace('answer_dependencies(uuid,boolean)',
        'WHERE j.id=p_job AND (NOT p_current OR q.current_version_id=j.question_version_id)',
        'WHERE j.id=p_job AND (NOT p_current OR (q.current_version_id=j.question_version_id AND app.personalization_valid(j.personalization_bundle_id)))')
    replace('claim_answer()',"'prompt_version',job.prompt_version,",
        "'personalization',app.personalization_context(job.personalization_bundle_id),'prompt_version',job.prompt_version,")
    replace('study_preview_valid(uuid,boolean)','WHERE p.id=p_id AND app.study_thread_valid(t.id,p_current)',
        'WHERE p.id=p_id AND (NOT p_current OR app.personalization_valid(p.personalization_bundle_id)) AND app.study_thread_valid(t.id,p_current)')
    replace('mark_study_started(uuid,uuid)',"'mode',p.mode,'context',jsonb_build_object(",
        "'personalization',app.personalization_context(p.personalization_bundle_id),'mode',p.mode,'context',jsonb_build_object(")
    replace('interview_worker_read(uuid,uuid)',"'session',to_jsonb(s),",
        """'session',to_jsonb(s)||jsonb_build_object('learner_context',CASE WHEN s.personalization_bundle_id IS NULL THEN s.learner_context
          ELSE COALESCE(app.personalization_context(s.personalization_bundle_id)->'profile','{}')||jsonb_build_object('memories',COALESCE(app.personalization_context(s.personalization_bundle_id)->'memories','[]')) END),""")
    replace('coaching_valid(uuid)',"IF j.kind='memory' THEN", "IF j.kind<>'memory' AND NOT app.mock_job_valid(j.id) THEN RETURN false; END IF; IF j.kind='memory' THEN")


def downgrade():
    raise RuntimeError('Use a reviewed forward migration.')

"""Private learning profile and bounded durable resume-image extraction."""
from alembic import op

revision = '0030_personal_profile'
down_revision = '0029_training_coaching'
branch_labels = None
depends_on = None


def upgrade():
    op.execute('''CREATE TABLE app.personal_profiles(
      owner_user_id uuid PRIMARY KEY REFERENCES app.app_users(id),workspace_id uuid NOT NULL REFERENCES app.workspaces(id),
      data jsonb NOT NULL CHECK(jsonb_typeof(data)='object' AND octet_length(data::text)<=60000),
      row_version bigint NOT NULL DEFAULT 1,updated_at timestamptz NOT NULL DEFAULT now(),
      UNIQUE(workspace_id,owner_user_id))''')
    op.execute('''CREATE TABLE app.resume_jobs(
      id uuid PRIMARY KEY DEFAULT gen_random_uuid(),workspace_id uuid NOT NULL REFERENCES app.workspaces(id),
      owner_user_id uuid NOT NULL REFERENCES app.app_users(id),request_key uuid NOT NULL UNIQUE,payload_hash text NOT NULL,
      status text NOT NULL DEFAULT 'queued' CHECK(status IN ('queued','running','succeeded','failed','cancelled','invalidated')),
      stage text NOT NULL DEFAULT 'ocr' CHECK(stage IN ('ocr','extract')),current_ordinal integer,
      vision_config_id uuid NOT NULL,vision_version bigint NOT NULL,chat_config_id uuid NOT NULL,chat_version bigint NOT NULL,
      lease uuid,lease_until timestamptz,error_code text,proposal jsonb,usage jsonb NOT NULL DEFAULT '[]',
      created_at timestamptz NOT NULL DEFAULT now(),UNIQUE(workspace_id,id),
      FOREIGN KEY(workspace_id,vision_config_id) REFERENCES app.model_configs(workspace_id,id),
      FOREIGN KEY(workspace_id,chat_config_id) REFERENCES app.model_configs(workspace_id,id),
      CHECK(proposal IS NULL OR (jsonb_typeof(proposal)='object' AND octet_length(proposal::text)<=65000)))''')
    op.execute('''CREATE TABLE app.resume_images(
      workspace_id uuid NOT NULL,job_id uuid NOT NULL,asset_id uuid NOT NULL,ordinal integer NOT NULL CHECK(ordinal BETWEEN 0 AND 3),
      recognized_text text CHECK(length(recognized_text)<=20000),
      PRIMARY KEY(job_id,ordinal),UNIQUE(job_id,asset_id),
      FOREIGN KEY(workspace_id,job_id) REFERENCES app.resume_jobs(workspace_id,id),
      FOREIGN KEY(workspace_id,asset_id) REFERENCES app.assets(workspace_id,id))''')
    for table in ('personal_profiles','resume_jobs','resume_images'):
        op.execute(f'ALTER TABLE app.{table} ENABLE ROW LEVEL SECURITY')
        op.execute(f'ALTER TABLE app.{table} FORCE ROW LEVEL SECURITY')
        op.execute(f'GRANT SELECT,INSERT,UPDATE ON app.{table} TO interviewflow_auth_executor')
        op.execute(f'CREATE POLICY profile_executor ON app.{table} TO interviewflow_auth_executor USING(true) WITH CHECK(true)')
    for table in ('personal_profiles','resume_jobs'):
        rule = 'workspace_id=app.request_workspace_id() AND owner_user_id=app.request_user_id()'
        op.execute(f'CREATE POLICY profile_owner ON app.{table} TO interviewflow_app USING({rule}) WITH CHECK({rule})')
    op.execute('''CREATE POLICY resume_image_owner ON app.resume_images TO interviewflow_app
      USING(workspace_id=app.request_workspace_id() AND EXISTS(SELECT 1 FROM app.resume_jobs j WHERE j.id=job_id))
      WITH CHECK(workspace_id=app.request_workspace_id() AND EXISTS(SELECT 1 FROM app.resume_jobs j WHERE j.id=job_id)
        AND EXISTS(SELECT 1 FROM app.assets a WHERE a.id=asset_id AND a.deleted_at IS NULL))''')
    op.execute('GRANT SELECT,INSERT,UPDATE ON app.personal_profiles TO interviewflow_app')
    op.execute('GRANT SELECT,INSERT ON app.resume_jobs,app.resume_images TO interviewflow_app')
    op.execute('GRANT UPDATE(status) ON app.resume_jobs TO interviewflow_app')
    op.execute('''CREATE FUNCTION app.guard_resume_cancel() RETURNS trigger LANGUAGE plpgsql SET search_path=pg_catalog,app AS $$ BEGIN
      IF current_user='interviewflow_app' AND (NEW.status<>'cancelled' OR OLD.status NOT IN ('queued','running'))
        THEN RAISE EXCEPTION 'Only cancellation allowed'; END IF; RETURN NEW; END $$''')
    op.execute('REVOKE ALL ON FUNCTION app.guard_resume_cancel() FROM PUBLIC')
    op.execute('CREATE TRIGGER resume_cancel BEFORE UPDATE ON app.resume_jobs FOR EACH ROW EXECUTE FUNCTION app.guard_resume_cancel()')
    op.execute("ALTER TABLE app.interview_sessions ADD COLUMN learner_context jsonb NOT NULL DEFAULT '{}' CHECK(jsonb_typeof(learner_context)='object' AND octet_length(learner_context::text)<=40000)")
    op.execute('''CREATE FUNCTION app.resume_valid(p_job uuid) RETURNS boolean LANGUAGE sql STABLE SECURITY DEFINER
      SET search_path=pg_catalog,app AS $$ SELECT EXISTS(SELECT 1 FROM app.resume_jobs j
      JOIN app.app_users u ON u.id=j.owner_user_id AND u.status='active'
      JOIN app.workspaces w ON w.id=j.workspace_id AND w.owner_user_id=u.id AND w.status='active'
      JOIN app.workspace_memberships m ON m.workspace_id=w.id AND m.user_id=u.id AND m.status='active' AND m.role='owner'
      JOIN app.model_configs v ON v.id=j.vision_config_id AND v.workspace_id=w.id AND v.owner_user_id=u.id
        AND v.purpose='vision' AND v.row_version=j.vision_version AND v.enabled AND v.deleted_at IS NULL
      JOIN app.model_configs c ON c.id=j.chat_config_id AND c.workspace_id=w.id AND c.owner_user_id=u.id
        AND c.purpose='chat' AND c.row_version=j.chat_version AND c.enabled AND c.deleted_at IS NULL
      WHERE j.id=p_job AND EXISTS(SELECT 1 FROM app.resume_images i WHERE i.job_id=j.id)
        AND NOT EXISTS(SELECT 1 FROM app.resume_images i LEFT JOIN app.assets a ON a.id=i.asset_id
          WHERE i.job_id=j.id AND (a.id IS NULL OR a.workspace_id<>w.id OR a.owner_user_id<>u.id
            OR a.deleted_at IS NOT NULL OR a.scan_state<>'clean' OR a.storage_backend<>'local'))) $$''')
    op.execute('''CREATE FUNCTION app.claim_resume() RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER
      SET search_path=pg_catalog,app AS $$ DECLARE j app.resume_jobs; img app.resume_images; config app.model_configs; BEGIN
      UPDATE app.resume_jobs SET status='failed',error_code='MODEL_OUTCOME_UNKNOWN',lease=NULL,lease_until=NULL
        WHERE status='running' AND lease_until<clock_timestamp();
      SELECT * INTO j FROM app.resume_jobs WHERE status='queued' ORDER BY created_at,id FOR UPDATE SKIP LOCKED LIMIT 1;
      IF j.id IS NULL THEN RETURN NULL; END IF;
      IF NOT app.resume_valid(j.id) THEN UPDATE app.resume_jobs SET status='invalidated',error_code='INPUT_VERSION_CHANGED' WHERE id=j.id;
        RETURN jsonb_build_object('skipped',true); END IF;
      SELECT * INTO img FROM app.resume_images WHERE job_id=j.id AND recognized_text IS NULL ORDER BY ordinal LIMIT 1;
      UPDATE app.resume_jobs SET stage=CASE WHEN img.job_id IS NULL THEN 'extract' ELSE 'ocr' END,
        current_ordinal=img.ordinal,status='running',lease=gen_random_uuid(),lease_until=clock_timestamp()+interval '3 minutes'
        WHERE id=j.id RETURNING * INTO j;
      SELECT * INTO config FROM app.model_configs WHERE id=CASE WHEN j.stage='ocr' THEN j.vision_config_id ELSE j.chat_config_id END;
      RETURN jsonb_build_object('id',j.id,'lease',j.lease,'stage',j.stage,'config',jsonb_build_object(
        'provider',config.provider,'model',config.model,'base_url',config.base_url,'recognition_mode',config.recognition_mode,
        'ocr_prompt',config.ocr_prompt,'json_mode',config.json_mode,'key_ciphertext',config.key_ciphertext),
        'object_key',(SELECT object_key FROM app.assets WHERE id=img.asset_id),
        'texts',CASE WHEN j.stage='extract' THEN (SELECT jsonb_agg(recognized_text ORDER BY ordinal) FROM app.resume_images WHERE job_id=j.id) END);
      END $$''')
    op.execute('''CREATE FUNCTION app.finish_resume(p_id uuid,p_lease uuid,p_result jsonb,p_usage jsonb,p_error text)
      RETURNS boolean LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,app AS $$ DECLARE j app.resume_jobs; BEGIN
      SELECT * INTO j FROM app.resume_jobs WHERE id=p_id FOR UPDATE;
      IF j.id IS NULL OR j.status<>'running' OR j.lease IS DISTINCT FROM p_lease OR j.lease_until<clock_timestamp() THEN RETURN false; END IF;
      IF NOT app.resume_valid(j.id) THEN
        UPDATE app.resume_jobs SET status='invalidated',error_code='INPUT_VERSION_CHANGED',lease=NULL,lease_until=NULL WHERE id=j.id; RETURN false; END IF;
      IF p_error IS NOT NULL OR p_result IS NULL THEN
        UPDATE app.resume_jobs SET status='failed',error_code=left(COALESCE(p_error,'RESUME_INVALID'),80),usage=usage||jsonb_build_array(COALESCE(p_usage,'{}')),
          lease=NULL,lease_until=NULL WHERE id=j.id; RETURN true; END IF;
      IF j.stage='ocr' THEN
        IF jsonb_typeof(p_result->'text') IS DISTINCT FROM 'string' OR length(p_result->>'text') NOT BETWEEN 1 AND 20000
          THEN RAISE EXCEPTION 'Invalid resume transcription'; END IF;
        UPDATE app.resume_images SET recognized_text=p_result->>'text' WHERE job_id=j.id AND ordinal=j.current_ordinal AND recognized_text IS NULL;
        UPDATE app.resume_jobs SET status='queued',lease=NULL,lease_until=NULL,usage=usage||jsonb_build_array(COALESCE(p_usage,'{}')) WHERE id=j.id;
      ELSE
        IF jsonb_typeof(p_result->'data') IS DISTINCT FROM 'object' OR octet_length(p_result::text)>65000
          THEN RAISE EXCEPTION 'Invalid resume profile'; END IF;
        UPDATE app.resume_jobs SET status='succeeded',proposal=p_result,lease=NULL,lease_until=NULL,
          usage=usage||jsonb_build_array(COALESCE(p_usage,'{}')) WHERE id=j.id;
      END IF; RETURN true; END $$''')
    for name in ('resume_valid(uuid)','claim_resume()','finish_resume(uuid,uuid,jsonb,jsonb,text)'):
        op.execute(f'ALTER FUNCTION app.{name} OWNER TO interviewflow_auth_executor')
        op.execute(f'REVOKE ALL ON FUNCTION app.{name} FROM PUBLIC')
    for name in ('claim_resume()','finish_resume(uuid,uuid,jsonb,jsonb,text)'):
        op.execute(f'GRANT EXECUTE ON FUNCTION app.{name} TO interviewflow_worker')


def downgrade():
    raise RuntimeError('Use a reviewed forward migration; destructive downgrade disabled.')

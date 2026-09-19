"""Private classification, multi-source canonical questions and immutable audit."""
from alembic import op

revision = "0008_question_library"
down_revision = "0007_extraction"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""CREATE TABLE app.library_terms(
      id uuid PRIMARY KEY DEFAULT gen_random_uuid(), workspace_id uuid NOT NULL REFERENCES app.workspaces(id),
      kind text NOT NULL CHECK(kind IN ('company','role')), name text NOT NULL CHECK(length(name) BETWEEN 1 AND 500),
      normalized_name text NOT NULL, created_at timestamptz NOT NULL DEFAULT now(),
      UNIQUE(workspace_id,id), UNIQUE(workspace_id,kind,normalized_name), UNIQUE(workspace_id,kind,id)
    )""")
    op.execute("""CREATE TABLE app.occurrence_classifications(
      id uuid PRIMARY KEY DEFAULT gen_random_uuid(), workspace_id uuid NOT NULL,
      occurrence_id uuid NOT NULL, version_no integer NOT NULL CHECK(version_no>0),
      company_id uuid, role_id uuid,
      company_kind text NOT NULL DEFAULT 'company' CHECK(company_kind='company'),
      role_kind text NOT NULL DEFAULT 'role' CHECK(role_kind='role'),
      employment text NOT NULL CHECK(employment IN ('internship','regular','unknown')),
      recruitment text NOT NULL CHECK(recruitment IN ('campus','social','unknown')),
      reason text NOT NULL, created_by uuid REFERENCES app.app_users(id),
      created_at timestamptz NOT NULL DEFAULT now(),
      UNIQUE(workspace_id,id), UNIQUE(workspace_id,occurrence_id,version_no),
      FOREIGN KEY(workspace_id,occurrence_id) REFERENCES app.question_occurrences(workspace_id,id),
      FOREIGN KEY(workspace_id,company_kind,company_id) REFERENCES app.library_terms(workspace_id,kind,id),
      FOREIGN KEY(workspace_id,role_kind,role_id) REFERENCES app.library_terms(workspace_id,kind,id)
    )""")
    op.execute("""CREATE TABLE app.question_changes(
      id uuid PRIMARY KEY DEFAULT gen_random_uuid(), workspace_id uuid NOT NULL,
      question_id uuid NOT NULL, actor_id uuid NOT NULL REFERENCES app.app_users(id),
      operation text NOT NULL CHECK(operation IN ('edit','classify','merge')),
      request_key uuid NOT NULL, payload_hash text NOT NULL, reason text NOT NULL,
      before_snapshot jsonb NOT NULL, after_snapshot jsonb NOT NULL,
      created_at timestamptz NOT NULL DEFAULT now(),
      FOREIGN KEY(workspace_id,question_id) REFERENCES app.questions(workspace_id,id),
      UNIQUE(workspace_id,request_key)
    )""")
    op.execute("CREATE INDEX ix_question_changes ON app.question_changes(workspace_id,question_id,created_at)")
    op.execute("ALTER TABLE app.question_versions ADD COLUMN topic_labels text[] NOT NULL DEFAULT '{}'")
    op.execute("""ALTER TABLE app.question_versions ADD CHECK(cardinality(topic_labels)<=20)""")
    op.execute("CREATE INDEX ix_question_topic_labels ON app.question_versions USING gin(topic_labels)")
    op.execute("""ALTER TABLE app.extraction_jobs DROP CONSTRAINT extraction_jobs_status_check""")
    op.execute("""ALTER TABLE app.extraction_jobs ADD CHECK(status IN
      ('queued','running','awaiting_review','failed','approved','rejected','cancelled','withdrawn'))""")
    op.execute("ALTER TABLE app.extraction_jobs ADD COLUMN withdrawal_reason text")
    op.execute("GRANT UPDATE(withdrawal_reason) ON app.extraction_jobs TO interviewflow_app")
    # Bootstrap classification from reviewed raw labels, not guessed company aliases.
    for kind, column in (("company", "company_raw"), ("role", "role_raw")):
        op.execute(f"""INSERT INTO app.library_terms(workspace_id,kind,name,normalized_name)
          SELECT DISTINCT workspace_id,'{kind}',btrim({column}),btrim({column})
          FROM app.target_profile_versions WHERE extraction_job_id IS NOT NULL AND length(btrim({column}))>0
          ON CONFLICT DO NOTHING""")
    op.execute("""INSERT INTO app.occurrence_classifications
      (workspace_id,occurrence_id,version_no,company_id,role_id,employment,recruitment,reason,created_by)
      SELECT o.workspace_id,o.id,1,co.id,ro.id,p.employment_kind,
        CASE p.extensions->'evidence_fields'->'recruitment'->>'value'
          WHEN '校招' THEN 'campus' WHEN '社招' THEN 'social' ELSE 'unknown' END,
        '从已审核原文标签初始化；未执行别名推断',q.owner_user_id
      FROM app.question_occurrences o
      JOIN app.real_interview_rounds r ON r.id=o.round_id
      JOIN app.real_interview_cases c ON c.id=r.case_id
      JOIN app.real_interview_case_versions cv ON cv.id=c.current_version_id
      JOIN app.target_profile_versions p ON p.id=cv.target_profile_version_id
      JOIN app.extraction_jobs q ON q.id=o.extraction_job_id
      LEFT JOIN app.library_terms co ON co.workspace_id=o.workspace_id AND co.kind='company'
        AND co.normalized_name=btrim(p.company_raw)
      LEFT JOIN app.library_terms ro ON ro.workspace_id=o.workspace_id AND ro.kind='role'
        AND ro.normalized_name=btrim(p.role_raw)""")
    for table in ("library_terms", "occurrence_classifications", "question_changes"):
        op.execute(f"ALTER TABLE app.{table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE app.{table} FORCE ROW LEVEL SECURITY")
        op.execute(f"GRANT SELECT,INSERT ON app.{table} TO interviewflow_app")
        op.execute(f"""CREATE TRIGGER protect_content BEFORE UPDATE ON app.{table}
          FOR EACH ROW EXECUTE FUNCTION app.protect_version_content('')""")
    op.execute("""CREATE POLICY private_terms ON app.library_terms TO interviewflow_app
      USING(workspace_id=app.request_workspace_id()) WITH CHECK(workspace_id=app.request_workspace_id())""")
    op.execute("""CREATE POLICY private_classification ON app.occurrence_classifications TO interviewflow_app
      USING(workspace_id=app.request_workspace_id() AND EXISTS(
        SELECT 1 FROM app.question_occurrences o WHERE o.id=occurrence_id AND o.workspace_id=occurrence_classifications.workspace_id))
      WITH CHECK(workspace_id=app.request_workspace_id() AND created_by=app.request_user_id() AND EXISTS(
        SELECT 1 FROM app.question_occurrences o WHERE o.id=occurrence_id AND o.workspace_id=occurrence_classifications.workspace_id))""")
    # Avoid recursive RLS through questions -> links -> versions -> questions.
    # Executor cannot login; the helper returns only a boolean for the session owner.
    for table in ("questions", "question_occurrences", "occurrence_question_links"):
        op.execute(f"GRANT SELECT ON app.{table} TO interviewflow_auth_executor")
        op.execute(f"""CREATE POLICY library_executor ON app.{table} FOR SELECT TO interviewflow_auth_executor USING(true)""")
    op.execute("GRANT CREATE ON SCHEMA app TO interviewflow_auth_executor")
    op.execute("""CREATE FUNCTION app.library_question_visible(p_id uuid) RETURNS boolean
      LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog,app AS $$
      SELECT EXISTS(SELECT 1 FROM app.questions q
        JOIN app.occurrence_question_links l ON l.question_id=q.id AND l.question_workspace_id=q.workspace_id
          AND l.status='accepted' AND l.valid_to IS NULL
        JOIN app.question_occurrences o ON o.id=l.occurrence_id AND o.workspace_id=l.workspace_id
          AND o.review_state='approved' AND o.invalidated_at IS NULL
        JOIN app.extraction_jobs j ON j.id=o.extraction_job_id AND j.status='approved'
        JOIN app.documents d ON d.id=j.document_id AND d.workspace_id=q.workspace_id
          AND d.deleted_at IS NULL AND d.current_version_id=j.document_version_id
          AND d.license_state<>'revoked' AND d.publication_state<>'withdrawn'
        JOIN app.document_versions v ON v.id=j.document_version_id AND v.content_status='available'
        WHERE q.id=p_id AND q.workspace_id=app.request_workspace_id() AND q.owner_user_id=app.request_user_id()
          AND j.owner_user_id=q.owner_user_id AND j.workspace_id=q.workspace_id AND l.workspace_id=q.workspace_id
          AND q.deleted_at IS NULL AND q.status='approved')
      $$""")
    op.execute("ALTER FUNCTION app.library_question_visible(uuid) OWNER TO interviewflow_auth_executor")
    op.execute("REVOKE ALL ON FUNCTION app.library_question_visible(uuid) FROM PUBLIC")
    op.execute("GRANT EXECUTE ON FUNCTION app.library_question_visible(uuid) TO interviewflow_app")
    op.execute("REVOKE CREATE ON SCHEMA app FROM interviewflow_auth_executor")
    for table, key in (("questions", "id"), ("question_versions", "question_id")):
        op.execute(f"DROP POLICY reviewed_source ON app.{table}")
        # Pending publication needs INSERT RETURNING before the first occurrence link.
        pending = f"""EXISTS(SELECT 1 FROM app.extraction_jobs j JOIN app.documents d ON d.id=j.document_id
          WHERE j.id={table}.extraction_job_id AND j.workspace_id={table}.workspace_id
            AND j.status='awaiting_review' AND d.current_version_id=j.document_version_id AND d.deleted_at IS NULL)"""
        op.execute(f"""CREATE POLICY library_question ON app.{table} TO interviewflow_app
          USING(workspace_id=app.request_workspace_id() AND (app.library_question_visible({key}) OR {pending}))
          WITH CHECK(workspace_id=app.request_workspace_id() AND (app.library_question_visible({key}) OR {pending}))""")
    op.execute("""CREATE POLICY private_question_changes ON app.question_changes TO interviewflow_app
      USING(workspace_id=app.request_workspace_id() AND app.library_question_visible(question_id))
      WITH CHECK(workspace_id=app.request_workspace_id() AND actor_id=app.request_user_id()
        AND app.library_question_visible(question_id))""")
    op.execute("GRANT UPDATE(status,valid_to) ON app.occurrence_question_links TO interviewflow_app")
    op.execute("GRANT UPDATE(status,merged_into_id) ON app.questions TO interviewflow_app")
    # A merge hides the source question, so its UPDATE check cannot require remaining links.
    op.execute("""CREATE POLICY merge_question_update ON app.questions FOR UPDATE TO interviewflow_app
      USING(workspace_id=app.request_workspace_id() AND owner_user_id=app.request_user_id()
        AND app.library_question_visible(id))
      WITH CHECK(workspace_id=app.request_workspace_id() AND owner_user_id=app.request_user_id())""")
    op.execute("CREATE INDEX ix_library_accepted_question ON app.occurrence_question_links(question_workspace_id,question_id) WHERE status='accepted' AND valid_to IS NULL")
    op.execute("CREATE INDEX ix_library_company ON app.occurrence_classifications(workspace_id,company_id)")
    op.execute("CREATE INDEX ix_library_role ON app.occurrence_classifications(workspace_id,role_id)")
    op.execute("CREATE INDEX ix_source_content_hash ON app.document_versions(workspace_id,content_hash)")


def downgrade():
    raise RuntimeError("Use a reviewed forward migration; destructive downgrade disabled.")

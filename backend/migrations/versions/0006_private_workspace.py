"""Replace broad policies with a least-privilege personal-library boundary.

Existing revisions stay frozen. Runtime cannot edit membership, read password
tables or set its identity using a client-supplied user UUID.
"""

from alembic import op

revision = "0006_private_workspace"
down_revision = "0005_rls_function_grants"
branch_labels = None
depends_on = None


def upgrade() -> None:
    for role in ("interviewflow_app", "interviewflow_auth_executor"):
        op.execute(f"""DO $$ BEGIN
          IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname='{role}') THEN
            CREATE ROLE {role} NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS;
            COMMENT ON ROLE {role} IS 'InterviewFlow managed role';
          ELSIF NOT EXISTS (
            SELECT 1 FROM pg_roles WHERE rolname='{role}' AND NOT rolsuper
              AND NOT rolbypassrls AND NOT rolcreatedb AND NOT rolcreaterole AND NOT rolreplication
              AND shobj_description(oid,'pg_authid')='InterviewFlow managed role'
          ) THEN RAISE EXCEPTION 'Refusing to reuse an unmanaged or privileged role: {role}';
          END IF;
          IF EXISTS (SELECT 1 FROM pg_auth_members
                     WHERE member=(SELECT oid FROM pg_roles WHERE rolname='{role}')) THEN
            RAISE EXCEPTION 'Managed roles must not inherit other roles';
          END IF;
        END $$""")

    # Drop only the policies introduced by revision 0004, not arbitrary user policy.
    for name, table in [
        ("auth_sessions_owner", "auth_sessions"), ("app_users_self", "app_users"),
        ("identities_self", "auth_identities"), ("workspace_self", "workspaces"),
        ("companies_catalog_read", "companies"), ("company_aliases_catalog_read", "company_aliases"),
        ("classification_read", "classification_terms"), ("embedding_spaces_read", "embedding_spaces"),
    ]:
        op.execute(f"DROP POLICY {name} ON app.{table}")
    for table in (
        "workspace_memberships documents document_versions assets document_asset_links "
        "document_segments real_interview_cases real_interview_case_versions real_interview_rounds "
        "real_interview_round_versions round_source_links question_occurrences questions question_versions "
        "question_topics occurrence_question_links review_decisions answer_sets answer_versions "
        "answer_sections user_question_states study_events learning_notes compensation_items "
        "target_profiles target_profile_versions target_profile_topics retrieval_chunks chunk_embeddings "
        "retrieval_indexes retrieval_index_items answer_citations"
    ).split():
        op.execute(f"DROP POLICY workspace_member_{table} ON app.{table}")
    op.execute("REVOKE ALL ON ALL FUNCTIONS IN SCHEMA app FROM PUBLIC")
    op.execute("REVOKE ALL ON SCHEMA app FROM PUBLIC")
    op.execute("GRANT USAGE ON SCHEMA app TO interviewflow_app, interviewflow_auth_executor")
    op.execute("GRANT USAGE ON SCHEMA public TO interviewflow_app")
    op.execute("GRANT SELECT ON public.alembic_version TO interviewflow_app")
    for table in ("app_users", "auth_identities", "workspaces", "workspace_memberships", "auth_sessions"):
        # Executor has no login or membership from the API role. Only narrow
        # SECURITY DEFINER functions execute under it; FORCE RLS remains enabled.
        op.execute(f"GRANT SELECT, INSERT ON app.{table} TO interviewflow_auth_executor")
        op.execute(f"""CREATE POLICY auth_executor ON app.{table} TO interviewflow_auth_executor
                       USING (true) WITH CHECK (true)""")
    op.execute("GRANT UPDATE ON app.auth_sessions TO interviewflow_auth_executor")
    op.execute("GRANT EXECUTE ON FUNCTION app.bump_row_version() TO interviewflow_auth_executor")
    op.execute("CREATE INDEX ix_auth_session_user ON app.auth_sessions(user_id,expires_at)")
    op.execute("CREATE INDEX ix_auth_session_expiry ON app.auth_sessions(expires_at)")
    op.execute("ALTER TABLE app.documents ADD COLUMN is_demo boolean NOT NULL DEFAULT false")
    op.execute("ALTER TABLE app.documents ADD COLUMN authorization_ack_at timestamptz")
    op.execute("""CREATE TABLE app.request_deduplications (
      id uuid PRIMARY KEY DEFAULT gen_random_uuid(), created_at timestamptz NOT NULL DEFAULT now(),
      workspace_id uuid NOT NULL REFERENCES app.workspaces(id),
      owner_user_id uuid NOT NULL REFERENCES app.app_users(id),
      operation text NOT NULL CHECK(operation IN ('source.create','source.update')),
      client_request_id uuid NOT NULL, payload_hash text NOT NULL,
      document_id uuid NOT NULL,
      UNIQUE(workspace_id,id),
      UNIQUE(workspace_id,owner_user_id,operation,client_request_id),
      FOREIGN KEY(workspace_id,document_id) REFERENCES app.documents(workspace_id,id)
    )""")
    op.execute("ALTER TABLE app.request_deduplications ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE app.request_deduplications FORCE ROW LEVEL SECURITY")

    functions = {
        "session_identity(text)": """CREATE FUNCTION app.session_identity(p_hash text)
          RETURNS TABLE(user_id uuid,workspace_id uuid,display_name text,locale text,timezone text)
          LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog,app AS $$
          SELECT u.id,w.id,u.display_name,u.locale,u.timezone
          FROM app.auth_sessions s JOIN app.app_users u ON u.id=s.user_id
          JOIN app.workspaces w ON w.owner_user_id=u.id AND w.kind='personal' AND w.status='active'
          JOIN app.workspace_memberships m ON m.workspace_id=w.id AND m.user_id=u.id
          WHERE s.token_hash=p_hash AND s.revoked_at IS NULL AND s.expires_at>statement_timestamp()
            AND u.status='active' AND m.status='active' AND m.role='owner' $$""",
        "register_personal(text,text,text,text,timestamptz,text)": """
          CREATE FUNCTION app.register_personal(p_name text,p_email text,p_password text,
              p_token text,p_expires timestamptz,p_old_token text)
          RETURNS uuid LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,app AS $$
          DECLARE uid uuid; wid uuid; BEGIN
            IF length(p_name) NOT BETWEEN 1 AND 80 OR length(p_email) NOT BETWEEN 3 AND 254
              OR p_email <> lower(p_email) OR length(p_password)>512
              OR p_password NOT LIKE 'scrypt$%' OR p_token !~ '^[a-f0-9]{64}$'
              OR p_expires<=now() OR p_expires>now()+interval '30 days'
            THEN RAISE EXCEPTION 'Invalid registration input' USING ERRCODE='23514'; END IF;
            INSERT INTO app.app_users(display_name) VALUES(p_name) RETURNING id INTO uid;
            INSERT INTO app.auth_identities(user_id,provider,subject,email_normalized,password_hash)
              VALUES(uid,'password',p_email,p_email,p_password);
            INSERT INTO app.workspaces(name,kind,owner_user_id)
              VALUES(p_name || ' 的空间','personal',uid) RETURNING id INTO wid;
            INSERT INTO app.workspace_memberships(workspace_id,user_id,role) VALUES(wid,uid,'owner');
            UPDATE app.auth_sessions SET revoked_at=now() WHERE token_hash=p_old_token AND revoked_at IS NULL;
            INSERT INTO app.auth_sessions(user_id,token_hash,expires_at) VALUES(uid,p_token,p_expires);
            RETURN uid;
          END $$""",
        "lookup_password(text)": """CREATE FUNCTION app.lookup_password(p_email text)
          RETURNS TABLE(password_hash text) LANGUAGE sql STABLE SECURITY DEFINER
          SET search_path=pg_catalog,app AS $$
          SELECT i.password_hash FROM app.auth_identities i JOIN app.app_users u ON u.id=i.user_id
          WHERE i.provider='password' AND i.subject=p_email AND u.status='active' $$""",
        "issue_session(text,text,text,timestamptz,text)": """
          CREATE FUNCTION app.issue_session(p_email text,p_expected_password text,p_token text,
              p_expires timestamptz,p_old_token text)
          RETURNS boolean LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,app AS $$
          DECLARE uid uuid; BEGIN
            IF p_token !~ '^[a-f0-9]{64}$' OR p_expires<=now() OR p_expires>now()+interval '30 days'
            THEN RAISE EXCEPTION 'Invalid session' USING ERRCODE='23514'; END IF;
            SELECT u.id INTO uid FROM app.auth_identities i JOIN app.app_users u ON u.id=i.user_id
              JOIN app.workspaces w ON w.owner_user_id=u.id AND w.kind='personal' AND w.status='active'
              JOIN app.workspace_memberships m ON m.workspace_id=w.id AND m.user_id=u.id
              WHERE i.provider='password' AND i.subject=p_email AND u.status='active'
              AND i.password_hash=p_expected_password AND m.role='owner' AND m.status='active';
            IF uid IS NULL THEN RETURN false; END IF;
            UPDATE app.auth_sessions SET revoked_at=now() WHERE token_hash=p_old_token AND revoked_at IS NULL;
            INSERT INTO app.auth_sessions(user_id,token_hash,expires_at) VALUES(uid,p_token,p_expires);
            RETURN true;
          END $$""",
        "revoke_session(text)": """CREATE FUNCTION app.revoke_session(p_hash text)
          RETURNS void LANGUAGE sql SECURITY DEFINER SET search_path=pg_catalog,app AS $$
          UPDATE app.auth_sessions SET revoked_at=now() WHERE token_hash=p_hash AND revoked_at IS NULL $$""",
    }
    # Required only while transferring function ownership; never leave CREATE.
    op.execute("GRANT CREATE ON SCHEMA app TO interviewflow_auth_executor")
    for signature, definition in functions.items():
        op.execute(definition)
        op.execute(f"ALTER FUNCTION app.{signature} OWNER TO interviewflow_auth_executor")
        op.execute(f"REVOKE ALL ON FUNCTION app.{signature} FROM PUBLIC")
        op.execute(f"GRANT EXECUTE ON FUNCTION app.{signature} TO interviewflow_app")
    op.execute("REVOKE CREATE ON SCHEMA app FROM interviewflow_auth_executor")

    # Identity derives from a secret session digest, never app.user_id.
    for name, column in (("request_user_id", "user_id"), ("request_workspace_id", "workspace_id")):
        op.execute(f"""CREATE OR REPLACE FUNCTION app.{name}() RETURNS uuid LANGUAGE sql STABLE
          SECURITY INVOKER SET search_path=pg_catalog,app AS $$
          SELECT {column} FROM app.session_identity(NULLIF(current_setting('app.session_hash',true),''))
          $$""")
        op.execute(f"GRANT EXECUTE ON FUNCTION app.{name}() TO interviewflow_app")
    op.execute("""CREATE OR REPLACE FUNCTION app.can_access_workspace(candidate uuid)
      RETURNS boolean LANGUAGE sql STABLE SECURITY INVOKER SET search_path=pg_catalog,app AS $$
      SELECT candidate=app.request_workspace_id() $$""")
    op.execute("GRANT EXECUTE ON FUNCTION app.can_access_workspace(uuid) TO interviewflow_app")
    op.execute("GRANT SELECT ON app.app_users,app.workspaces TO interviewflow_app")
    op.execute("""CREATE POLICY own_user_read ON app.app_users FOR SELECT TO interviewflow_app
                  USING(id=app.request_user_id())""")
    op.execute("""CREATE POLICY own_workspace_read ON app.workspaces FOR SELECT TO interviewflow_app
                  USING(id=app.request_workspace_id())""")
    op.execute("""CREATE POLICY own_workspace_update ON app.workspaces FOR UPDATE TO interviewflow_app
                  USING(id=app.request_workspace_id()) WITH CHECK(id=app.request_workspace_id())""")
    op.execute("GRANT UPDATE(content_revision,access_revision) ON app.workspaces TO interviewflow_app")
    op.execute("GRANT EXECUTE ON FUNCTION app.bump_row_version() TO interviewflow_app")
    op.execute("GRANT SELECT, INSERT ON app.documents,app.document_versions,app.request_deduplications TO interviewflow_app")
    op.execute("GRANT UPDATE(title,current_version_id,deleted_at) ON app.documents TO interviewflow_app")
    # Owner can see tombstone metadata for idempotent deletion; all API responses
    # exclude it. Contents always require a non-deleted parent.
    owner = "workspace_id=app.request_workspace_id() AND owner_user_id=app.request_user_id()"
    op.execute(f"CREATE POLICY own_documents ON app.documents TO interviewflow_app USING({owner}) WITH CHECK({owner})")
    visible_parent = """EXISTS (SELECT 1 FROM app.documents d WHERE d.id=document_id
      AND d.workspace_id=document_versions.workspace_id AND d.deleted_at IS NULL
      AND d.license_state<>'revoked' AND d.publication_state<>'withdrawn')"""
    op.execute(f"""CREATE POLICY own_document_versions ON app.document_versions TO interviewflow_app
      USING({visible_parent} AND content_status='available')
      WITH CHECK({visible_parent} AND created_by=app.request_user_id() AND content_status='available')""")
    op.execute(f"""CREATE POLICY own_dedup ON app.request_deduplications TO interviewflow_app
      USING({owner}) WITH CHECK({owner})""")
    op.execute("CREATE INDEX ix_dedup_document ON app.request_deduplications(workspace_id,document_id)")
    # All other business tables deliberately return to default deny this iteration.


def downgrade() -> None:
    raise RuntimeError("Use a reviewed forward migration or restore; no destructive downgrade.")

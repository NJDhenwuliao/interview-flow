"""Authentication sessions and application RLS policies."""

from alembic import op

revision = "0004_auth_rls"
down_revision = "0003_integrity"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""CREATE TABLE app.auth_sessions (
        id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
        user_id uuid NOT NULL REFERENCES app.app_users(id),
        token_hash text NOT NULL UNIQUE,
        created_at timestamptz NOT NULL DEFAULT now(),
        last_seen_at timestamptz NOT NULL DEFAULT now(),
        expires_at timestamptz NOT NULL,
        revoked_at timestamptz,
        user_agent text,
        CHECK(expires_at > created_at)
    )""")
    op.execute("ALTER TABLE app.auth_sessions ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE app.auth_sessions FORCE ROW LEVEL SECURITY")
    op.execute("""CREATE FUNCTION app.request_user_id() RETURNS uuid
        LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, app AS $$
        SELECT NULLIF(current_setting('app.user_id', true), '')::uuid $$""")
    op.execute("""CREATE FUNCTION app.request_workspace_id() RETURNS uuid
        LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, app AS $$
        SELECT NULLIF(current_setting('app.workspace_id', true), '')::uuid $$""")
    op.execute("""CREATE FUNCTION app.can_access_workspace(candidate uuid) RETURNS boolean
        LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, app AS $$
        SELECT EXISTS (SELECT 1 FROM app.workspace_memberships m
          WHERE m.workspace_id = candidate AND m.user_id = app.request_user_id() AND m.status='active') $$""")
    op.execute("REVOKE ALL ON ALL FUNCTIONS IN SCHEMA app FROM PUBLIC")
    op.execute("GRANT EXECUTE ON FUNCTION app.request_user_id() TO PUBLIC")
    op.execute("GRANT EXECUTE ON FUNCTION app.request_workspace_id() TO PUBLIC")
    op.execute("GRANT EXECUTE ON FUNCTION app.can_access_workspace(uuid) TO PUBLIC")
    op.execute("""CREATE POLICY auth_sessions_owner ON app.auth_sessions
        USING (user_id = app.request_user_id()) WITH CHECK (user_id = app.request_user_id())""")
    op.execute("""CREATE POLICY app_users_self ON app.app_users
        USING (id = app.request_user_id()) WITH CHECK (id = app.request_user_id())""")
    op.execute("""CREATE POLICY identities_self ON app.auth_identities
        USING (user_id = app.request_user_id()) WITH CHECK (user_id = app.request_user_id())""")
    op.execute("""CREATE POLICY workspace_self ON app.workspaces
        USING (app.can_access_workspace(id))
        WITH CHECK (owner_user_id = app.request_user_id())""")
    for table in [
        'workspace_memberships','documents','document_versions','assets','document_asset_links',
        'document_segments','real_interview_cases','real_interview_case_versions','real_interview_rounds',
        'real_interview_round_versions','round_source_links','question_occurrences','questions','question_versions',
        'question_topics','occurrence_question_links','review_decisions','answer_sets','answer_versions',
        'answer_sections','user_question_states','study_events','learning_notes','compensation_items',
        'target_profiles','target_profile_versions','target_profile_topics','retrieval_chunks','chunk_embeddings',
        'retrieval_indexes','retrieval_index_items','answer_citations'
    ]:
        op.execute(f"""CREATE POLICY workspace_member_{table} ON app.{table}
            USING (app.can_access_workspace(workspace_id))
            WITH CHECK (app.can_access_workspace(workspace_id))""")
    op.execute("""CREATE POLICY companies_catalog_read ON app.companies FOR SELECT
        USING (status='active')""")
    op.execute("""CREATE POLICY company_aliases_catalog_read ON app.company_aliases FOR SELECT
        USING (EXISTS (SELECT 1 FROM app.companies c WHERE c.id=company_id AND c.status='active'))""")
    op.execute("""CREATE POLICY classification_read ON app.classification_terms FOR SELECT
        USING (active=true)""")
    op.execute("""CREATE POLICY embedding_spaces_read ON app.embedding_spaces FOR SELECT
        USING (status IN ('active','retired'))""")


def downgrade() -> None:
    raise RuntimeError("Destructive downgrade is disabled. Use a reviewed restore/forward migration.")

"""User-selected OpenAI-compatible chat and embedding endpoints."""
from alembic import op
from sqlalchemy import text

revision = "0016_openai_compatible"
down_revision = "0015_retrieval_guards"
branch_labels = None
depends_on = None


def _replace_function(signature: str, old: str, new: str) -> None:
    connection = op.get_bind()
    definition = connection.execute(text(
        "SELECT pg_get_functiondef(CAST(:signature AS regprocedure))"
    ), {"signature": "app." + signature}).scalar_one()
    if definition.count(old) != 1:
        raise RuntimeError(f"Unexpected prior definition of app.{signature}")
    op.execute(definition.replace(old, new))


def upgrade():
    op.execute("""ALTER TABLE app.model_configs
      DROP CONSTRAINT model_configs_provider_check, DROP CONSTRAINT model_configs_model_check,
      ADD COLUMN base_url text NOT NULL DEFAULT 'https://api.deepseek.com',
      ADD CONSTRAINT model_configs_provider_check CHECK(provider IN ('deepseek','openai_compatible')),
      ADD CONSTRAINT model_configs_model_check CHECK(length(model) BETWEEN 1 AND 200),
      ADD CONSTRAINT model_configs_base_url_check CHECK(length(base_url) BETWEEN 9 AND 512)""")
    op.execute("ALTER TABLE app.model_configs ALTER COLUMN base_url DROP DEFAULT")
    op.execute("GRANT UPDATE(provider,model,base_url) ON app.model_configs TO interviewflow_app")
    op.execute("""ALTER TABLE app.embedding_configs
      ADD COLUMN base_url text NOT NULL DEFAULT 'https://api.siliconflow.cn/v1',
      ADD COLUMN dimensions integer NOT NULL DEFAULT 1024,
      ADD COLUMN request_dimensions boolean NOT NULL DEFAULT true,
      ADD CONSTRAINT embedding_configs_base_url_check CHECK(length(base_url) BETWEEN 9 AND 512),
      ADD CONSTRAINT embedding_configs_dimensions_check CHECK(dimensions BETWEEN 1 AND 2000),
      ADD CONSTRAINT embedding_configs_space_dimensions_fkey
        FOREIGN KEY(embedding_space_id,dimensions) REFERENCES app.embedding_spaces(id,dimensions)""")
    op.execute("ALTER TABLE app.embedding_configs ALTER COLUMN base_url DROP DEFAULT")
    op.execute("ALTER TABLE app.embedding_configs ALTER COLUMN dimensions DROP DEFAULT")
    op.execute("ALTER TABLE app.embedding_configs ALTER COLUMN request_dimensions DROP DEFAULT")
    op.execute("""CREATE FUNCTION app.register_embedding_space(p_url text,p_model text,p_dimensions integer,
      p_request_dimensions boolean) RETURNS uuid LANGUAGE plpgsql SECURITY DEFINER
      SET search_path=pg_catalog,app AS $$
      DECLARE identity text; result uuid; BEGIN
        IF app.request_user_id() IS NULL OR app.request_workspace_id() IS NULL
          OR p_url IS NULL OR length(p_url) NOT BETWEEN 9 AND 512
          OR p_url !~ '^https://[a-z0-9.-]+(/[A-Za-z0-9_~./-]+)?$'
          OR p_model IS NULL OR length(p_model) NOT BETWEEN 1 AND 200
          OR p_model !~ '^[A-Za-z0-9_./:-]+$'
          OR p_dimensions NOT BETWEEN 1 AND 2000 OR p_request_dimensions IS NULL
          THEN RAISE EXCEPTION 'Invalid embedding configuration'; END IF;
        identity:=encode(sha256(convert_to('openai_compatible' || E'\\x1f' || p_url || E'\\x1f'
          || p_model || E'\\x1f' || p_dimensions || E'\\x1f' || p_request_dimensions,
          'UTF8')),'hex');
        INSERT INTO app.embedding_spaces(provider_code,model_identifier,dimensions,distance_metric,
          normalization,preprocessing_version,configuration_hash,status)
          VALUES('openai_compatible',p_model,p_dimensions,'cosine','client_l2','reference_raw_v1',identity,'active')
          ON CONFLICT(configuration_hash) DO NOTHING;
        SELECT id INTO result FROM app.embedding_spaces WHERE configuration_hash=identity
          AND provider_code='openai_compatible' AND model_identifier=p_model AND dimensions=p_dimensions
          AND status='active';
        IF result IS NULL THEN RAISE EXCEPTION 'Embedding space unavailable'; END IF;
        RETURN result;
      END $$""")
    op.execute("ALTER FUNCTION app.register_embedding_space(text,text,integer,boolean) OWNER TO interviewflow_auth_executor")
    op.execute("REVOKE ALL ON FUNCTION app.register_embedding_space(text,text,integer,boolean) FROM PUBLIC")
    op.execute("GRANT EXECUTE ON FUNCTION app.register_embedding_space(text,text,integer,boolean) TO interviewflow_app")
    op.execute("""ALTER POLICY embedding_catalog ON app.embedding_spaces TO interviewflow_app
      USING(provider_code='siliconflow' OR EXISTS(
        SELECT 1 FROM app.embedding_configs c WHERE c.embedding_space_id=embedding_spaces.id
          AND c.workspace_id=app.request_workspace_id() AND c.owner_user_id=app.request_user_id()
          AND c.deleted_at IS NULL))""")

    # pg_get_functiondef normalizes spaces; match the stable expression rather than source formatting.
    _replace_function("claim_extraction()", "'key_ciphertext',c.key_ciphertext",
                      "'base_url',c.base_url,'key_ciphertext',c.key_ciphertext")
    _replace_function("claim_answer()", "'key_ciphertext',c.key_ciphertext",
                      "'base_url',c.base_url,'key_ciphertext',c.key_ciphertext")
    _replace_function("claim_embedding()", "'key_ciphertext',c.key_ciphertext",
                      "'base_url',c.base_url,'dimensions',(SELECT e.dimensions FROM app.embedding_spaces e WHERE e.id=job.embedding_space_id),'request_dimensions',c.request_dimensions,'key_ciphertext',c.key_ciphertext")
    _replace_function("claim_preview()", "'key_ciphertext',",
                      "'base_url',c.base_url,'dimensions',(SELECT e.dimensions FROM app.embedding_spaces e WHERE e.id=job.embedding_space_id),'request_dimensions',c.request_dimensions,'key_ciphertext',")
    _replace_function("preview_candidates(uuid,uuid,text)", "public.vector_dims(query_vector)<>1024",
                      "public.vector_dims(query_vector)<>(SELECT dimensions FROM app.embedding_spaces WHERE id=job.embedding_space_id)")


def downgrade():
    raise RuntimeError("Use a reviewed forward migration; destructive downgrade disabled.")

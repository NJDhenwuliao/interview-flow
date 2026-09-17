"""Versioned retrieval storage; ANN waits for an explicitly chosen model."""

from alembic import op

revision = "0002_retrieval"
down_revision = "0001_foundation"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS vector WITH SCHEMA public")
    op.execute("""CREATE TABLE app.retrieval_chunks (
        id uuid PRIMARY KEY DEFAULT gen_random_uuid(), workspace_id uuid NOT NULL REFERENCES app.workspaces(id),
        created_at timestamptz NOT NULL DEFAULT now(), source_kind text NOT NULL
        CHECK(source_kind IN ('document_segment','question_version','answer_section')),
        document_segment_id uuid, question_version_id uuid, answer_section_id uuid, answer_version_id uuid,
        chunking_profile text NOT NULL, ordinal integer NOT NULL CHECK(ordinal >= 0),
        body text NOT NULL, content_hash text NOT NULL, token_count integer CHECK(token_count >= 0),
        source_char_start integer, source_char_end integer, search_terms tsvector, tokenizer_version text,
        invalidated_at timestamptz, UNIQUE(workspace_id,id), UNIQUE(workspace_id,id,content_hash),
        FOREIGN KEY(workspace_id,document_segment_id) REFERENCES app.document_segments(workspace_id,id),
        FOREIGN KEY(workspace_id,question_version_id) REFERENCES app.question_versions(workspace_id,id),
        FOREIGN KEY(workspace_id,answer_version_id,answer_section_id) REFERENCES app.answer_sections(workspace_id,answer_version_id,id),
        CHECK(num_nonnulls(document_segment_id,question_version_id,answer_section_id)=1),
        CHECK((source_kind='document_segment' AND document_segment_id IS NOT NULL AND answer_version_id IS NULL) OR
          (source_kind='question_version' AND question_version_id IS NOT NULL AND answer_version_id IS NULL) OR
          (source_kind='answer_section' AND answer_section_id IS NOT NULL AND answer_version_id IS NOT NULL)),
        CHECK((source_char_start IS NULL AND source_char_end IS NULL) OR
          (source_char_start IS NOT NULL AND source_char_end IS NOT NULL AND source_char_start >= 0 AND source_char_end >= source_char_start))
    )""")
    for source in ("document_segment_id", "question_version_id", "answer_section_id"):
        op.execute(f"CREATE UNIQUE INDEX uq_chunks_{source} ON app.retrieval_chunks(workspace_id,{source},chunking_profile,ordinal) WHERE {source} IS NOT NULL")
    op.execute("CREATE INDEX ix_chunk_keywords ON app.retrieval_chunks USING gin(search_terms) WHERE invalidated_at IS NULL")
    op.execute("""CREATE TABLE app.embedding_spaces (
        id uuid PRIMARY KEY DEFAULT gen_random_uuid(), created_at timestamptz NOT NULL DEFAULT now(),
        provider_code text NOT NULL, model_identifier text NOT NULL, provider_revision text,
        dimensions integer NOT NULL CHECK(dimensions > 0), distance_metric text NOT NULL
        CHECK(distance_metric IN ('cosine','inner_product','l2')), normalization text NOT NULL,
        preprocessing_version text NOT NULL, configuration_hash text NOT NULL UNIQUE,
        status text NOT NULL CHECK(status IN ('draft','active','retired')), UNIQUE(id,dimensions)
    )""")
    op.execute("""CREATE TABLE app.chunk_embeddings (
        workspace_id uuid NOT NULL, chunk_id uuid NOT NULL, embedding_space_id uuid NOT NULL,
        dimensions integer NOT NULL, embedding public.vector NOT NULL, source_content_hash text NOT NULL,
        created_at timestamptz NOT NULL DEFAULT now(), PRIMARY KEY(workspace_id,chunk_id,embedding_space_id),
        FOREIGN KEY(workspace_id,chunk_id,source_content_hash) REFERENCES app.retrieval_chunks(workspace_id,id,content_hash),
        FOREIGN KEY(embedding_space_id,dimensions) REFERENCES app.embedding_spaces(id,dimensions),
        CHECK(public.vector_dims(embedding)=dimensions), CHECK(public.vector_norm(embedding) > 0)
    )""")
    op.execute("""CREATE TABLE app.retrieval_indexes (
        id uuid PRIMARY KEY DEFAULT gen_random_uuid(), workspace_id uuid NOT NULL REFERENCES app.workspaces(id),
        created_at timestamptz NOT NULL DEFAULT now(), updated_at timestamptz NOT NULL DEFAULT now(),
        row_version bigint NOT NULL DEFAULT 1 CHECK(row_version > 0), corpus_key text NOT NULL, purpose text NOT NULL,
        embedding_space_id uuid NOT NULL REFERENCES app.embedding_spaces(id), chunking_profile text NOT NULL,
        tokenizer_version text, generation_no integer NOT NULL CHECK(generation_no > 0),
        state text NOT NULL CHECK(state IN ('building','validating','active','retired','failed')),
        source_watermark bigint NOT NULL CHECK(source_watermark >= 0), validated_at timestamptz, activated_at timestamptz,
        UNIQUE(workspace_id,id), UNIQUE(workspace_id,corpus_key,generation_no),
        CHECK(state <> 'active' OR (validated_at IS NOT NULL AND activated_at IS NOT NULL))
    )""")
    op.execute("CREATE UNIQUE INDEX uq_active_corpus ON app.retrieval_indexes(workspace_id,corpus_key) WHERE state='active'")
    op.execute("CREATE TRIGGER bump_version BEFORE UPDATE ON app.retrieval_indexes FOR EACH ROW EXECUTE FUNCTION app.bump_row_version()")
    op.execute("""CREATE TABLE app.retrieval_index_items (
        workspace_id uuid NOT NULL, index_id uuid NOT NULL, chunk_id uuid NOT NULL,
        PRIMARY KEY(workspace_id,index_id,chunk_id),
        FOREIGN KEY(workspace_id,index_id) REFERENCES app.retrieval_indexes(workspace_id,id),
        FOREIGN KEY(workspace_id,chunk_id) REFERENCES app.retrieval_chunks(workspace_id,id)
    )""")
    op.execute("CREATE INDEX ix_index_chunk ON app.retrieval_index_items(workspace_id,chunk_id,index_id)")
    op.execute("""CREATE TABLE app.answer_citations (
        id uuid PRIMARY KEY DEFAULT gen_random_uuid(), workspace_id uuid NOT NULL,
        created_at timestamptz NOT NULL DEFAULT now(), answer_version_id uuid NOT NULL, answer_section_id uuid NOT NULL,
        claim_start integer, claim_end integer, evidence_workspace_id uuid NOT NULL, evidence_chunk_id uuid NOT NULL,
        support_kind text NOT NULL CHECK(support_kind IN ('supports','contradicts','background')),
        verification_state text NOT NULL CHECK(verification_state IN ('pending','verified','rejected','stale')),
        verified_by uuid REFERENCES app.app_users(id), UNIQUE(workspace_id,id),
        FOREIGN KEY(workspace_id,answer_version_id,answer_section_id) REFERENCES app.answer_sections(workspace_id,answer_version_id,id),
        FOREIGN KEY(evidence_workspace_id,evidence_chunk_id) REFERENCES app.retrieval_chunks(workspace_id,id),
        CHECK((claim_start IS NULL AND claim_end IS NULL) OR
          (claim_start IS NOT NULL AND claim_end IS NOT NULL AND claim_start >= 0 AND claim_end >= claim_start))
    )""")
    op.execute("CREATE INDEX ix_citation_version ON app.answer_citations(workspace_id,answer_version_id)")
    op.execute("CREATE INDEX ix_citation_evidence ON app.answer_citations(evidence_workspace_id,evidence_chunk_id)")
    for name in ("retrieval_chunks", "embedding_spaces", "chunk_embeddings", "retrieval_indexes", "retrieval_index_items", "answer_citations"):
        op.execute(f"ALTER TABLE app.{name} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE app.{name} FORCE ROW LEVEL SECURITY")
    op.execute("REVOKE ALL ON ALL TABLES IN SCHEMA app FROM PUBLIC")


def downgrade() -> None:
    raise RuntimeError("Destructive downgrade is disabled. Use a reviewed restore/forward migration.")

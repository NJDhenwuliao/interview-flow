"""Private text reference versions and narrowly scoped lexical chunks."""
from alembic import op

revision = "0010_reference_library"
down_revision = "0009_text_segment_guard"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""ALTER TABLE app.document_versions ADD COLUMN reference_metadata jsonb
      NOT NULL DEFAULT '{}' CHECK(jsonb_typeof(reference_metadata)='object')""")
    op.execute("ALTER TABLE app.request_deduplications DROP CONSTRAINT request_deduplications_operation_check")
    op.execute("""ALTER TABLE app.request_deduplications ADD CHECK(operation IN
      ('source.create','source.update','reference.create','reference.update'))""")
    parent = """workspace_id=app.request_workspace_id() AND extraction_job_id IS NULL
      AND EXISTS(SELECT 1 FROM app.document_versions v JOIN app.documents d ON d.id=v.document_id
        AND d.workspace_id=v.workspace_id WHERE v.id=document_version_id
        AND v.workspace_id=document_segments.workspace_id AND d.document_kind='technical_reference'
        AND d.deleted_at IS NULL AND d.license_state<>'revoked' AND d.publication_state<>'withdrawn')"""
    op.execute(f"CREATE POLICY reference_segment ON app.document_segments TO interviewflow_app USING({parent}) WITH CHECK({parent})")
    chunk = """workspace_id=app.request_workspace_id() AND source_kind='document_segment'
      AND EXISTS(SELECT 1 FROM app.document_segments s JOIN app.document_versions v ON v.id=s.document_version_id
        JOIN app.documents d ON d.id=v.document_id
        WHERE s.id=document_segment_id AND s.workspace_id=retrieval_chunks.workspace_id
        AND s.extraction_job_id IS NULL AND d.document_kind='technical_reference'
        AND d.deleted_at IS NULL AND d.license_state<>'revoked' AND d.publication_state<>'withdrawn')"""
    op.execute(f"CREATE POLICY reference_chunk ON app.retrieval_chunks TO interviewflow_app USING({chunk}) WITH CHECK({chunk})")
    op.execute("GRANT SELECT,INSERT ON app.retrieval_chunks TO interviewflow_app")
    # Do not grant broad UPDATE on immutable content or relax old extraction policies.


def downgrade():
    raise RuntimeError("Use a reviewed forward migration; destructive downgrade disabled.")

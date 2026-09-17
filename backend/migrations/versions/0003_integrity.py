"""Typed classification and source-location guards; FK access indexes."""

from alembic import op

revision = "0003_integrity"
down_revision = "0002_retrieval"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""CREATE FUNCTION app.check_term_kind() RETURNS trigger
        LANGUAGE plpgsql SET search_path = pg_catalog, app AS $$
        DECLARE term_id uuid; actual_kind text;
        BEGIN
            term_id := (to_jsonb(NEW)->>TG_ARGV[0])::uuid;
            IF term_id IS NULL THEN RETURN NEW; END IF;
            SELECT kind INTO actual_kind FROM app.classification_terms WHERE id=term_id;
            IF actual_kind IS NULL OR NOT actual_kind=ANY(string_to_array(TG_ARGV[1],',')) THEN
                RAISE EXCEPTION 'Invalid classification kind for %', TG_ARGV[0] USING ERRCODE='23514';
            END IF;
            RETURN NEW;
        END $$""")
    for table, field, kinds in [
        ("target_profile_versions", "role_id", "role"),
        ("target_profile_versions", "seniority_id", "seniority"),
        ("target_profile_versions", "recruitment_type_id", "recruitment_type"),
        ("target_profile_topics", "topic_id", "topic"),
        ("question_topics", "topic_id", "topic,skill"),
        ("real_interview_round_versions", "round_type_id", "round_type"),
    ]:
        op.execute(f"CREATE TRIGGER check_{field}_kind BEFORE INSERT OR UPDATE ON app.{table} FOR EACH ROW EXECUTE FUNCTION app.check_term_kind('{field}','{kinds}')")
    # Reclassifying a referenced global term would invalidate those child checks.
    op.execute("""CREATE FUNCTION app.keep_term_kind() RETURNS trigger
        LANGUAGE plpgsql AS $$ BEGIN
        IF NEW.kind IS DISTINCT FROM OLD.kind THEN
            RAISE EXCEPTION 'Create a new term instead of changing its kind' USING ERRCODE='23514';
        END IF; RETURN NEW; END $$""")
    op.execute("CREATE TRIGGER keep_term_kind BEFORE UPDATE ON app.classification_terms FOR EACH ROW EXECUTE FUNCTION app.keep_term_kind()")
    op.execute("""CREATE FUNCTION app.check_segment_source() RETURNS trigger
        LANGUAGE plpgsql SET search_path = pg_catalog, app AS $$
        DECLARE source_text text;
        BEGIN
            IF NEW.asset_id IS NOT NULL AND NOT EXISTS (
                SELECT 1 FROM app.document_asset_links WHERE workspace_id=NEW.workspace_id
                AND document_version_id=NEW.document_version_id AND asset_id=NEW.asset_id
            ) THEN RAISE EXCEPTION 'Asset is not attached to this document version' USING ERRCODE='23514'; END IF;
            IF NEW.char_start IS NOT NULL THEN
                SELECT raw_text INTO source_text FROM app.document_versions
                WHERE workspace_id=NEW.workspace_id AND id=NEW.document_version_id;
                IF source_text IS NULL OR NEW.char_end > char_length(source_text) THEN
                    RAISE EXCEPTION 'Segment character range exceeds source' USING ERRCODE='23514';
                END IF;
            END IF;
            RETURN NEW;
        END $$""")
    op.execute("CREATE TRIGGER check_segment_source BEFORE INSERT OR UPDATE ON app.document_segments FOR EACH ROW EXECUTE FUNCTION app.check_segment_source()")
    # Guard immutable content, allowing only explicit review/lifecycle metadata.
    op.execute("""CREATE FUNCTION app.protect_version_content() RETURNS trigger
        LANGUAGE plpgsql AS $$ BEGIN
        IF (to_jsonb(NEW) - string_to_array(TG_ARGV[0],',')) IS DISTINCT FROM
           (to_jsonb(OLD) - string_to_array(TG_ARGV[0],',')) THEN
            RAISE EXCEPTION 'Content is immutable; create a new version' USING ERRCODE='23514';
        END IF; RETURN NEW; END $$""")
    for table, mutable in [
        ("target_profile_versions", ""), ("document_versions", "content_status"),
        ("real_interview_case_versions", ""), ("real_interview_round_versions", ""),
        ("question_versions", "review_state"),
        ("answer_versions", "review_state,reviewed_by,reviewed_at,withdrawn_at"),
        ("document_segments", ""), ("answer_sections", ""),
        ("compensation_items", ""), ("question_topics", ""), ("target_profile_topics", ""),
        ("retrieval_chunks", "search_terms,tokenizer_version,invalidated_at"),
    ]:
        op.execute(f"CREATE TRIGGER protect_content BEFORE UPDATE ON app.{table} FOR EACH ROW EXECUTE FUNCTION app.protect_version_content('{mutable}')")
    # Cover FK lookups only when no existing non-partial index has that prefix.
    op.execute("""DO $$ DECLARE f record; names text; BEGIN
        FOR f IN SELECT c.oid,c.conrelid,c.conkey,n.nspname,t.relname FROM pg_constraint c
          JOIN pg_class t ON t.oid=c.conrelid JOIN pg_namespace n ON n.oid=t.relnamespace
          WHERE c.contype='f' AND n.nspname='app' LOOP
          IF NOT EXISTS (SELECT 1 FROM pg_index i WHERE i.indrelid=f.conrelid AND i.indpred IS NULL
              AND i.indisvalid AND i.indnkeyatts >= cardinality(f.conkey)
              AND (SELECT array_agg(k.attnum ORDER BY k.pos) FROM unnest(i.indkey::smallint[]) WITH ORDINALITY k(attnum,pos)
                   WHERE k.pos <= cardinality(f.conkey)) = f.conkey) THEN
            SELECT string_agg(quote_ident(a.attname),',' ORDER BY k.pos) INTO names
            FROM unnest(f.conkey) WITH ORDINALITY k(attnum,pos)
            JOIN pg_attribute a ON a.attrelid=f.conrelid AND a.attnum=k.attnum;
            EXECUTE format('CREATE INDEX %I ON %I.%I (%s)', 'ix_fk_'||f.oid, f.nspname,f.relname,names);
          END IF;
        END LOOP;
        END $$""")
    op.execute("REVOKE ALL ON ALL FUNCTIONS IN SCHEMA app FROM PUBLIC")


def downgrade() -> None:
    raise RuntimeError("Destructive downgrade is disabled. Use a reviewed restore/forward migration.")

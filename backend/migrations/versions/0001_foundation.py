"""Private, versioned source/question/learning foundation.

Helpers are frozen inside this revision, not imported from changing app models.
"""

from alembic import op

revision = "0001_foundation"
down_revision = None
branch_labels = None
depends_on = None

B = "id uuid PRIMARY KEY DEFAULT gen_random_uuid(), created_at timestamptz NOT NULL DEFAULT now()"
M = "updated_at timestamptz NOT NULL DEFAULT now(), row_version bigint NOT NULL DEFAULT 1 CHECK(row_version > 0)"
D = "deleted_at timestamptz"
W = B + ", workspace_id uuid NOT NULL REFERENCES app.workspaces(id), UNIQUE(workspace_id,id)"
V = W + ", version_no integer NOT NULL CHECK(version_no > 0), created_by uuid REFERENCES app.app_users(id), schema_version integer NOT NULL DEFAULT 1 CHECK(schema_version > 0), content_hash text NOT NULL"


def table(name: str, fields: str) -> None:
    op.execute(f"CREATE TABLE app.{name} ({fields})")
    op.execute(f"ALTER TABLE app.{name} ENABLE ROW LEVEL SECURITY")
    op.execute(f"ALTER TABLE app.{name} FORCE ROW LEVEL SECURITY")


def fk(child: str, columns: str, parent: str, targets: str = "workspace_id,id") -> None:
    op.execute(f"ALTER TABLE app.{child} ADD FOREIGN KEY ({columns}) REFERENCES app.{parent} ({targets})")


def version(name: str, parent: str, key: str, fields: str) -> None:
    table(name, f"{V}, {key} uuid NOT NULL, {fields}, UNIQUE(workspace_id,{key},version_no), UNIQUE(workspace_id,{key},id)")
    fk(name, f"workspace_id,{key}", parent)
    op.execute(f"ALTER TABLE app.{parent} ADD FOREIGN KEY (workspace_id,id,current_version_id) REFERENCES app.{name}(workspace_id,{key},id) DEFERRABLE INITIALLY DEFERRED")


def index(name: str, target: str, expression: str, unique: bool = False) -> None:
    op.execute(f"CREATE {'UNIQUE ' if unique else ''}INDEX {name} ON app.{target} {expression}")


def upgrade() -> None:
    op.execute("CREATE SCHEMA app")
    op.execute("REVOKE ALL ON SCHEMA app FROM PUBLIC")
    op.execute("CREATE SCHEMA agent_runtime")
    op.execute("REVOKE ALL ON SCHEMA agent_runtime FROM PUBLIC")
    table("app_users", f"""{B}, {M}, display_name text NOT NULL,
        status text NOT NULL DEFAULT 'active' CHECK(status IN ('active','disabled','erasing','erased')),
        locale text NOT NULL DEFAULT 'zh-CN', timezone text NOT NULL DEFAULT 'Asia/Shanghai', erased_at timestamptz""")
    table("auth_identities", f"""{B}, {M}, user_id uuid NOT NULL REFERENCES app.app_users(id),
        provider text NOT NULL, subject text NOT NULL, email_normalized text,
        email_verified_at timestamptz, password_hash text, UNIQUE(provider,subject)""")
    table("workspaces", f"""{B}, {M}, name text NOT NULL,
        kind text NOT NULL CHECK(kind IN ('personal','team','catalog')),
        owner_user_id uuid REFERENCES app.app_users(id),
        status text NOT NULL DEFAULT 'active' CHECK(status IN ('active','disabled','erasing','erased')),
        content_revision bigint NOT NULL DEFAULT 0 CHECK(content_revision >= 0),
        access_revision bigint NOT NULL DEFAULT 0 CHECK(access_revision >= 0),
        CHECK(kind <> 'personal' OR owner_user_id IS NOT NULL)""")
    index("uq_personal_workspace", "workspaces", "(owner_user_id) WHERE kind='personal' AND status='active'", True)
    table("workspace_memberships", """workspace_id uuid NOT NULL REFERENCES app.workspaces(id),
        user_id uuid NOT NULL REFERENCES app.app_users(id),
        role text NOT NULL CHECK(role IN ('owner','editor','viewer','curator')),
        status text NOT NULL DEFAULT 'active' CHECK(status IN ('active','revoked')),
        joined_at timestamptz NOT NULL DEFAULT now(), updated_at timestamptz NOT NULL DEFAULT now(),
        PRIMARY KEY(workspace_id,user_id)""")
    index("ix_memberships_user", "workspace_memberships", "(user_id,status,workspace_id)")
    table("companies", f"""{B}, {M}, canonical_name text NOT NULL, country_code text,
        website_domain text, status text NOT NULL DEFAULT 'active' CHECK(status IN ('active','inactive','merged')),
        merged_into_id uuid REFERENCES app.companies(id), CHECK(merged_into_id IS DISTINCT FROM id)""")
    table("company_aliases", f"""{B}, company_id uuid NOT NULL REFERENCES app.companies(id),
        alias text NOT NULL, normalized_alias text NOT NULL, locale text NOT NULL DEFAULT 'zh-CN',
        provenance text, UNIQUE(company_id,normalized_alias,locale)""")
    index("ix_company_alias", "company_aliases", "(normalized_alias)")
    table("classification_terms", f"""{B}, {M}, kind text NOT NULL
        CHECK(kind IN ('role','topic','skill','recruitment_type','round_type','seniority')),
        code text NOT NULL, name text NOT NULL, description text, parent_id uuid,
        active boolean NOT NULL DEFAULT true, sort_order integer NOT NULL DEFAULT 0,
        UNIQUE(kind,code), UNIQUE(kind,id), CHECK(parent_id IS DISTINCT FROM id),
        FOREIGN KEY(kind,parent_id) REFERENCES app.classification_terms(kind,id)""")
    table("target_profiles", f"""{W}, {M}, {D}, owner_user_id uuid REFERENCES app.app_users(id),
        profile_kind text NOT NULL CHECK(profile_kind IN ('reported_job','user_goal','session_target')),
        name text, current_version_id uuid,
        CHECK(profile_kind='reported_job' OR owner_user_id IS NOT NULL)""")
    version("target_profile_versions", "target_profiles", "profile_id", """
        company_id uuid REFERENCES app.companies(id), company_raw text,
        role_id uuid REFERENCES app.classification_terms(id), role_raw text,
        seniority_id uuid REFERENCES app.classification_terms(id),
        recruitment_type_id uuid REFERENCES app.classification_terms(id),
        employment_kind text NOT NULL DEFAULT 'unknown' CHECK(employment_kind IN ('internship','regular','unknown')),
        experience_rule text NOT NULL DEFAULT 'unknown' CHECK(experience_rule IN ('range','unrestricted','unknown')),
        experience_min_months integer CHECK(experience_min_months >= 0),
        experience_max_months integer CHECK(experience_max_months >= 0),
        city_name text, country_code text, description text,
        origin_kind text NOT NULL CHECK(origin_kind IN ('user_input','extraction_review','copied_goal')),
        extensions jsonb NOT NULL DEFAULT '{}' CHECK(jsonb_typeof(extensions)='object'),
        CHECK(experience_min_months <= experience_max_months),
        CHECK((experience_rule='range' AND (experience_min_months IS NOT NULL OR experience_max_months IS NOT NULL))
           OR (experience_rule IN ('unknown','unrestricted') AND experience_min_months IS NULL AND experience_max_months IS NULL))""")
    table("target_profile_topics", """workspace_id uuid NOT NULL, profile_version_id uuid NOT NULL,
        topic_id uuid NOT NULL REFERENCES app.classification_terms(id), priority integer NOT NULL CHECK(priority > 0),
        PRIMARY KEY(workspace_id,profile_version_id,topic_id)""")
    fk("target_profile_topics", "workspace_id,profile_version_id", "target_profile_versions")
    table("documents", f"""{W}, {M}, {D}, owner_user_id uuid REFERENCES app.app_users(id),
        document_kind text NOT NULL CHECK(document_kind IN ('interview_experience','technical_reference','other')),
        source_type text NOT NULL CHECK(source_type IN ('manual','upload','authorized_api','permitted_web')),
        source_platform text, external_id text, canonical_url text, title text NOT NULL,
        publication_state text NOT NULL DEFAULT 'private' CHECK(publication_state IN ('private','pending','published','withdrawn')),
        license_state text NOT NULL DEFAULT 'unknown' CHECK(license_state IN ('unknown','user_confirmed','licensed','restricted','revoked')),
        license_note text, current_version_id uuid""")
    index("uq_external_document", "documents", "(workspace_id,source_platform,external_id) WHERE deleted_at IS NULL AND source_platform IS NOT NULL AND external_id IS NOT NULL", True)
    index("ix_documents_list", "documents", "(workspace_id,document_kind,created_at DESC,id DESC) WHERE deleted_at IS NULL")
    version("document_versions", "documents", "document_id", """title_snapshot text NOT NULL, raw_text text,
        published_at timestamptz, fetched_at timestamptz, language text,
        content_status text NOT NULL DEFAULT 'available' CHECK(content_status IN ('available','redacted','withdrawn')),
        redacted_at timestamptz""")
    index("ix_document_hash", "document_versions", "(workspace_id,content_hash)")
    table("assets", f"""{W}, {M}, {D}, owner_user_id uuid REFERENCES app.app_users(id),
        storage_backend text NOT NULL, object_key text NOT NULL, mime_type text NOT NULL,
        byte_size bigint NOT NULL CHECK(byte_size >= 0), sha256 text NOT NULL,
        width integer CHECK(width > 0), height integer CHECK(height > 0),
        duration_ms bigint CHECK(duration_ms >= 0),
        scan_state text NOT NULL DEFAULT 'pending' CHECK(scan_state IN ('pending','clean','rejected','failed')),
        CHECK((width IS NULL)=(height IS NULL)), UNIQUE(storage_backend,object_key)""")
    table("document_asset_links", """workspace_id uuid NOT NULL, document_version_id uuid NOT NULL,
        asset_id uuid NOT NULL, ordinal integer NOT NULL CHECK(ordinal >= 0), role text NOT NULL,
        PRIMARY KEY(workspace_id,document_version_id,asset_id,role),
        UNIQUE(workspace_id,document_version_id,ordinal)""")
    fk("document_asset_links", "workspace_id,document_version_id", "document_versions")
    fk("document_asset_links", "workspace_id,asset_id", "assets")
    table("document_segments", f"""{W}, document_version_id uuid NOT NULL, asset_id uuid,
        parser_version text NOT NULL, parse_revision integer NOT NULL CHECK(parse_revision > 0),
        segment_no integer NOT NULL CHECK(segment_no >= 0), text_content text NOT NULL,
        char_start integer, char_end integer, page_no integer CHECK(page_no > 0),
        time_start_ms bigint, time_end_ms bigint, bbox jsonb,
        confidence numeric(5,4) CHECK(confidence BETWEEN 0 AND 1),
        CHECK((char_start IS NULL AND char_end IS NULL) OR
              (char_start IS NOT NULL AND char_end IS NOT NULL AND char_start >= 0 AND char_end >= char_start)),
        CHECK((time_start_ms IS NULL AND time_end_ms IS NULL) OR
              (time_start_ms IS NOT NULL AND time_end_ms IS NOT NULL AND time_start_ms >= 0 AND time_end_ms >= time_start_ms)),
        UNIQUE(workspace_id,document_version_id,parse_revision,segment_no),
        UNIQUE(workspace_id,document_version_id,id)""")
    fk("document_segments", "workspace_id,document_version_id", "document_versions")
    fk("document_segments", "workspace_id,asset_id", "assets")
    table("compensation_items", f"""{W}, profile_version_id uuid NOT NULL,
        kind text NOT NULL CHECK(kind IN ('job_posted','candidate_expected','offer_received')),
        amount_min numeric(18,2) CHECK(amount_min >= 0), amount_max numeric(18,2) CHECK(amount_max >= 0),
        currency char(3), period text CHECK(period IN ('hour','day','month','year','one_time')),
        months_per_year numeric(4,1) CHECK(months_per_year > 0),
        tax_basis text NOT NULL DEFAULT 'unknown' CHECK(tax_basis IN ('gross','net','unknown')),
        component text NOT NULL CHECK(component IN ('base','bonus','equity','total','unknown')),
        raw_text text NOT NULL, source_segment_id uuid,
        CHECK(amount_min <= amount_max),
        CHECK((amount_min IS NULL AND amount_max IS NULL) OR (currency IS NOT NULL AND period IS NOT NULL)),
        CHECK(months_per_year IS NULL OR (period IS NOT NULL AND period='month'))""")
    fk("compensation_items", "workspace_id,profile_version_id", "target_profile_versions")
    fk("compensation_items", "workspace_id,source_segment_id", "document_segments")
    table("real_interview_cases", f"""{W}, {M}, {D}, current_version_id uuid,
        status text NOT NULL DEFAULT 'draft' CHECK(status IN ('draft','approved','rejected','withdrawn')),
        is_demo boolean NOT NULL DEFAULT false""")
    version("real_interview_case_versions", "real_interview_cases", "case_id", """
        target_profile_version_id uuid NOT NULL, candidate_experience_months integer CHECK(candidate_experience_months >= 0),
        candidate_background text, outcome text NOT NULL DEFAULT 'unknown'
        CHECK(outcome IN ('unknown','ongoing','passed','rejected','withdrawn')), summary text""")
    fk("real_interview_case_versions", "workspace_id,target_profile_version_id", "target_profile_versions")
    table("real_interview_rounds", f"""{W}, {M}, {D}, case_id uuid NOT NULL, current_version_id uuid,
        status text NOT NULL DEFAULT 'draft' CHECK(status IN ('draft','approved','rejected','withdrawn','merged')),
        merged_into_id uuid, round_resolution_state text NOT NULL
        CHECK(round_resolution_state IN ('identified','unspecified')), CHECK(merged_into_id IS DISTINCT FROM id)""")
    fk("real_interview_rounds", "workspace_id,case_id", "real_interview_cases")
    fk("real_interview_rounds", "workspace_id,merged_into_id", "real_interview_rounds")
    version("real_interview_round_versions", "real_interview_rounds", "round_id", """
        round_type_id uuid REFERENCES app.classification_terms(id), round_label_raw text,
        sequence_no integer CHECK(sequence_no > 0), occurred_from date, occurred_to date,
        date_precision text NOT NULL DEFAULT 'unknown' CHECK(date_precision IN ('day','month','range','unknown')),
        channel text NOT NULL DEFAULT 'unknown', duration_minutes integer CHECK(duration_minutes >= 0), notes text,
        CHECK((date_precision='unknown' AND occurred_from IS NULL AND occurred_to IS NULL) OR
          (date_precision<>'unknown' AND occurred_from IS NOT NULL AND occurred_to IS NOT NULL AND occurred_to >= occurred_from)),
        CHECK(date_precision <> 'day' OR occurred_from=occurred_to)""")
    table("round_source_links", f"""{W}, round_id uuid NOT NULL, document_version_id uuid NOT NULL,
        evidence_segment_id uuid,
        relation_kind text NOT NULL CHECK(relation_kind IN ('original','repost','supplement','uncertain')),
        review_state text NOT NULL DEFAULT 'pending' CHECK(review_state IN ('pending','approved','rejected','withdrawn')),
        review_decision_id uuid, UNIQUE(workspace_id,round_id,document_version_id),
        UNIQUE(workspace_id,round_id,document_version_id,id)""")
    fk("round_source_links", "workspace_id,round_id", "real_interview_rounds")
    fk("round_source_links", "workspace_id,document_version_id", "document_versions")
    fk("round_source_links", "workspace_id,document_version_id,evidence_segment_id", "document_segments", "workspace_id,document_version_id,id")
    table("question_occurrences", f"""{W}, round_id uuid NOT NULL, source_link_id uuid NOT NULL,
        document_version_id uuid NOT NULL, segment_id uuid NOT NULL, sub_index integer NOT NULL CHECK(sub_index >= 0),
        raw_question text NOT NULL, question_origin text NOT NULL
        CHECK(question_origin IN ('directly_asked','author_suggestion','hearsay','uncertain')),
        review_state text NOT NULL DEFAULT 'pending' CHECK(review_state IN ('pending','approved','rejected','withdrawn')),
        supersedes_id uuid, invalidated_at timestamptz, CHECK(supersedes_id IS DISTINCT FROM id)""")
    fk("question_occurrences", "workspace_id,round_id,document_version_id,source_link_id", "round_source_links", "workspace_id,round_id,document_version_id,id")
    fk("question_occurrences", "workspace_id,document_version_id,segment_id", "document_segments", "workspace_id,document_version_id,id")
    fk("question_occurrences", "workspace_id,supersedes_id", "question_occurrences")
    index("uq_current_occurrence", "question_occurrences", "(workspace_id,source_link_id,segment_id,sub_index) WHERE invalidated_at IS NULL", True)
    table("questions", f"""{W}, {M}, {D}, display_code text NOT NULL,
        owner_user_id uuid REFERENCES app.app_users(id), current_version_id uuid, merged_into_id uuid,
        status text NOT NULL DEFAULT 'draft' CHECK(status IN ('draft','approved','published','withdrawn','merged')),
        UNIQUE(workspace_id,display_code), CHECK(merged_into_id IS DISTINCT FROM id)""")
    fk("questions", "workspace_id,merged_into_id", "questions")
    version("question_versions", "questions", "question_id", """title text NOT NULL, body_markdown text,
        question_kind text NOT NULL CHECK(question_kind IN ('concept','scenario','coding','system_design','behavioral')),
        difficulty_level smallint CHECK(difficulty_level BETWEEN 1 AND 5), language text NOT NULL DEFAULT 'zh-CN',
        answer_expectation text, review_state text NOT NULL DEFAULT 'pending'
        CHECK(review_state IN ('pending','approved','rejected','withdrawn')),
        extensions jsonb NOT NULL DEFAULT '{}' CHECK(jsonb_typeof(extensions)='object')""")
    table("question_topics", """workspace_id uuid NOT NULL, question_version_id uuid NOT NULL,
        topic_id uuid NOT NULL REFERENCES app.classification_terms(id), weight numeric(5,4) NOT NULL DEFAULT 1 CHECK(weight > 0 AND weight <= 1),
        is_primary boolean NOT NULL DEFAULT false, PRIMARY KEY(workspace_id,question_version_id,topic_id)""")
    fk("question_topics", "workspace_id,question_version_id", "question_versions")
    index("uq_primary_topic", "question_topics", "(workspace_id,question_version_id) WHERE is_primary", True)
    table("occurrence_question_links", f"""{W}, occurrence_id uuid NOT NULL, question_workspace_id uuid NOT NULL,
        question_id uuid NOT NULL, question_version_id uuid NOT NULL,
        decision_method text NOT NULL CHECK(decision_method IN ('manual','rule','model')),
        confidence numeric(5,4) CHECK(confidence BETWEEN 0 AND 1), status text NOT NULL
        CHECK(status IN ('suggested','accepted','rejected','revoked')), reviewed_by uuid REFERENCES app.app_users(id),
        reason text, valid_from timestamptz NOT NULL DEFAULT now(), valid_to timestamptz,
        CHECK(valid_to >= valid_from)""")
    fk("occurrence_question_links", "workspace_id,occurrence_id", "question_occurrences")
    fk("occurrence_question_links", "question_workspace_id,question_id,question_version_id", "question_versions", "workspace_id,question_id,id")
    index("uq_accepted_occurrence", "occurrence_question_links", "(workspace_id,occurrence_id) WHERE status='accepted' AND valid_to IS NULL", True)
    table("review_decisions", f"""{W}, reviewer_id uuid NOT NULL REFERENCES app.app_users(id),
        document_version_id uuid, case_id uuid, round_id uuid, occurrence_id uuid,
        decision text NOT NULL CHECK(decision IN ('approve','reject','request_changes','correct','merge','split')),
        reason text, before_snapshot jsonb, after_snapshot jsonb, expected_row_version bigint CHECK(expected_row_version > 0),
        CHECK(num_nonnulls(document_version_id,case_id,round_id,occurrence_id)=1)""")
    for key, parent in [("document_version_id", "document_versions"), ("case_id", "real_interview_cases"), ("round_id", "real_interview_rounds"), ("occurrence_id", "question_occurrences")]:
        fk("review_decisions", f"workspace_id,{key}", parent)
    fk("round_source_links", "workspace_id,review_decision_id", "review_decisions")
    table("answer_sets", f"""{W}, {M}, {D}, owner_user_id uuid REFERENCES app.app_users(id),
        question_workspace_id uuid NOT NULL, question_id uuid NOT NULL, target_profile_version_id uuid,
        locale text NOT NULL DEFAULT 'zh-CN', audience_kind text NOT NULL CHECK(audience_kind IN ('general','personalized')),
        context_key text NOT NULL, current_version_id uuid,
        CHECK(audience_kind <> 'personalized' OR owner_user_id IS NOT NULL),
        UNIQUE(workspace_id,id,question_workspace_id,question_id)""")
    fk("answer_sets", "question_workspace_id,question_id", "questions")
    fk("answer_sets", "workspace_id,target_profile_version_id", "target_profile_versions")
    index("uq_answer_context", "answer_sets", "(workspace_id,question_workspace_id,question_id,locale,context_key) WHERE deleted_at IS NULL", True)
    version("answer_versions", "answer_sets", "answer_set_id", """question_workspace_id uuid NOT NULL,
        question_id uuid NOT NULL, question_version_id uuid NOT NULL,
        review_state text NOT NULL DEFAULT 'pending' CHECK(review_state IN ('pending','approved','rejected','withdrawn','stale')),
        reviewed_by uuid REFERENCES app.app_users(id), reviewed_at timestamptz,
        applicable_tech_versions jsonb NOT NULL DEFAULT '{}' CHECK(jsonb_typeof(applicable_tech_versions)='object'),
        limitations text, withdrawn_at timestamptz, UNIQUE(workspace_id,question_workspace_id,question_id,id)""")
    fk("answer_versions", "workspace_id,answer_set_id,question_workspace_id,question_id", "answer_sets", "workspace_id,id,question_workspace_id,question_id")
    fk("answer_versions", "question_workspace_id,question_id,question_version_id", "question_versions", "workspace_id,question_id,id")
    table("answer_sections", f"""{W}, answer_version_id uuid NOT NULL, section_key text NOT NULL,
        section_kind text NOT NULL CHECK(section_kind IN ('summary','explanation','key_points','pitfall','follow_up','code','limitations')),
        ordinal integer NOT NULL CHECK(ordinal >= 0), title text, body text NOT NULL,
        content_format text NOT NULL CHECK(content_format IN ('plain','markdown','code')), code_language text,
        UNIQUE(workspace_id,answer_version_id,section_key), UNIQUE(workspace_id,answer_version_id,ordinal),
        UNIQUE(workspace_id,answer_version_id,id)""")
    fk("answer_sections", "workspace_id,answer_version_id", "answer_versions")
    table("user_question_states", f"""workspace_id uuid NOT NULL REFERENCES app.workspaces(id),
        owner_user_id uuid NOT NULL REFERENCES app.app_users(id), question_workspace_id uuid NOT NULL, question_id uuid NOT NULL,
        is_favorite boolean NOT NULL DEFAULT false, self_assessment text NOT NULL DEFAULT 'unstudied'
        CHECK(self_assessment IN ('unstudied','review_needed','basic_mastery')),
        last_studied_at timestamptz, last_answer_version_id uuid, last_answer_workspace_id uuid,
        created_at timestamptz NOT NULL DEFAULT now(), {M},
        PRIMARY KEY(workspace_id,owner_user_id,question_workspace_id,question_id),
        CHECK((last_answer_version_id IS NULL)=(last_answer_workspace_id IS NULL))""")
    fk("user_question_states", "question_workspace_id,question_id", "questions")
    fk("user_question_states", "last_answer_workspace_id,question_workspace_id,question_id,last_answer_version_id", "answer_versions", "workspace_id,question_workspace_id,question_id,id")
    table("study_events", f"""{W}, owner_user_id uuid NOT NULL REFERENCES app.app_users(id),
        question_workspace_id uuid NOT NULL, question_id uuid NOT NULL, answer_workspace_id uuid, answer_version_id uuid,
        event_kind text NOT NULL CHECK(event_kind IN ('favorite_added','favorite_removed','self_assessment_changed','review_completed')),
        self_assessment_after text CHECK(self_assessment_after IN ('unstudied','review_needed','basic_mastery')),
        recall_grade text CHECK(recall_grade IN ('not_recalled','partial','independent')), used_hint boolean,
        occurred_at timestamptz NOT NULL, received_at timestamptz NOT NULL DEFAULT now(), client_event_id text NOT NULL,
        payload_schema_version integer NOT NULL DEFAULT 1 CHECK(payload_schema_version > 0),
        details jsonb NOT NULL DEFAULT '{{}}' CHECK(jsonb_typeof(details)='object'),
        UNIQUE(workspace_id,owner_user_id,client_event_id),
        CHECK((answer_workspace_id IS NULL)=(answer_version_id IS NULL)),
        CHECK(recall_grade IS NULL OR event_kind='review_completed')""")
    fk("study_events", "question_workspace_id,question_id", "questions")
    fk("study_events", "answer_workspace_id,question_workspace_id,question_id,answer_version_id", "answer_versions", "workspace_id,question_workspace_id,question_id,id")
    table("learning_notes", f"""{W}, {M}, {D}, owner_user_id uuid NOT NULL REFERENCES app.app_users(id),
        question_workspace_id uuid NOT NULL, question_id uuid NOT NULL, answer_workspace_id uuid, answer_version_id uuid,
        answer_section_id uuid, selected_text text, selection_start integer, selection_end integer, body_markdown text NOT NULL,
        CHECK((answer_workspace_id IS NULL)=(answer_version_id IS NULL)),
        CHECK(answer_section_id IS NULL OR answer_version_id IS NOT NULL),
        CHECK((selection_start IS NULL AND selection_end IS NULL) OR
          (selection_start IS NOT NULL AND selection_end IS NOT NULL AND selection_start >= 0 AND selection_end >= selection_start
           AND answer_section_id IS NOT NULL))""")
    fk("learning_notes", "question_workspace_id,question_id", "questions")
    fk("learning_notes", "answer_workspace_id,question_workspace_id,question_id,answer_version_id", "answer_versions", "workspace_id,question_workspace_id,question_id,id")
    fk("learning_notes", "answer_workspace_id,answer_version_id,answer_section_id", "answer_sections", "workspace_id,answer_version_id,id")
    index("ix_favorites", "user_question_states", "(workspace_id,owner_user_id,updated_at DESC,question_id) WHERE is_favorite")
    index("ix_notes_owner", "learning_notes", "(workspace_id,owner_user_id,question_workspace_id,question_id,updated_at DESC)")
    index("ix_study_owner", "study_events", "(workspace_id,owner_user_id,occurred_at DESC,id)")
    index("ix_target_filter", "target_profile_versions", "(workspace_id,company_id,role_id,employment_kind)")
    index("ix_occurrence_round", "question_occurrences", "(workspace_id,round_id,review_state)")
    index("ix_canonical_occurrences", "occurrence_question_links", "(question_workspace_id,question_id,status,workspace_id)")
    op.execute("""CREATE FUNCTION app.bump_row_version() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN NEW.updated_at := clock_timestamp(); NEW.row_version := OLD.row_version + 1; RETURN NEW; END $$""")
    op.execute("""DO $$ DECLARE t record; BEGIN
        FOR t IN SELECT table_name FROM information_schema.columns
                 WHERE table_schema='app' AND column_name='row_version'
        LOOP EXECUTE format('CREATE TRIGGER bump_version BEFORE UPDATE ON app.%I FOR EACH ROW EXECUTE FUNCTION app.bump_row_version()', t.table_name); END LOOP;
        END $$""")
    # No runtime grants/policies until the authenticated service boundary exists.
    op.execute("REVOKE ALL ON ALL TABLES IN SCHEMA app FROM PUBLIC")
    op.execute("REVOKE ALL ON ALL FUNCTIONS IN SCHEMA app FROM PUBLIC")


def downgrade() -> None:
    raise RuntimeError("Destructive downgrade is disabled. Use a reviewed restore/forward migration.")

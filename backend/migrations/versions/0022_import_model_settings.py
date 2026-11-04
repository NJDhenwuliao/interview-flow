"""Explicit OCR protocols and independently configured reference-answer models."""
from alembic import op
from sqlalchemy import text

revision = "0022_import_model_settings"
down_revision = "0021_study_assistant"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""ALTER TABLE app.model_configs
      DROP CONSTRAINT model_configs_purpose_check,
      ADD CONSTRAINT model_configs_purpose_check CHECK(purpose IN ('chat','vision','answer')),
      ADD COLUMN recognition_mode text NOT NULL DEFAULT 'multimodal'
        CHECK(recognition_mode IN ('multimodal','paddleocr','mistral_ocr')),
      ADD CONSTRAINT model_configs_recognition_purpose_check
        CHECK(purpose='vision' OR recognition_mode='multimodal')""")
    op.execute("GRANT UPDATE(recognition_mode) ON app.model_configs TO interviewflow_app")
    # Preserve the shipped function, its owner and its narrow ACL. Each leased
    # recognition receives the frozen config's protocol, not API-controlled code.
    definition = op.get_bind().execute(text(
        "SELECT pg_get_functiondef('app.claim_image_recognition()'::regprocedure)"
    )).scalar_one()
    old = "'json_mode', c.json_mode"
    # PostgreSQL preserves the source body spacing in pg_get_functiondef.
    if old not in definition:
        old = "'json_mode',c.json_mode"
    if definition.count(old) != 1:
        raise RuntimeError("Unexpected claim_image_recognition definition")
    op.execute(definition.replace(old, "'recognition_mode',c.recognition_mode," + old))
    definition = op.get_bind().execute(text(
        "SELECT pg_get_functiondef('app.finish_image_recognition(uuid,uuid,jsonb,jsonb,text)'::regprocedure)"
    )).scalar_one()
    replacements = {
        "error_code,model_identifier)": "error_code,model_identifier,prompt_version)",
        "left(p_error,80),model": """left(p_error,80),model,
            CASE recognition_mode WHEN 'paddleocr' THEN 'paddleocr-general-v1'
              WHEN 'mistral_ocr' THEN 'mistral-ocr-v1' ELSE 'image-transcription-v1' END""",
    }
    for old, new in replacements.items():
        if definition.count(old) != 1:
            raise RuntimeError("Unexpected finish_image_recognition definition")
        definition = definition.replace(old, new)
    op.execute(definition)


def downgrade():
    raise RuntimeError("Use a reviewed forward migration; destructive downgrade disabled.")

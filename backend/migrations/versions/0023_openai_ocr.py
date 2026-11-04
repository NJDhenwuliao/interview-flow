"""Provider-independent text OCR over the Chat Completions image protocol."""
from alembic import op
from sqlalchemy import text

revision = "0023_openai_ocr"
down_revision = "0022_import_model_settings"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""ALTER TABLE app.model_configs
      DROP CONSTRAINT model_configs_recognition_mode_check,
      ADD CONSTRAINT model_configs_recognition_mode_check
        CHECK(recognition_mode IN ('multimodal','openai_ocr','paddleocr','mistral_ocr')),
      ADD COLUMN ocr_prompt text NOT NULL DEFAULT 'OCR:'
        CHECK(length(btrim(ocr_prompt)) BETWEEN 1 AND 1000)""")
    op.execute("GRANT UPDATE(ocr_prompt) ON app.model_configs TO interviewflow_app")

    # CREATE OR REPLACE preserves the deployed functions' owner and narrow ACL.
    definition = op.get_bind().execute(text(
        "SELECT pg_get_functiondef('app.claim_image_recognition()'::regprocedure)"
    )).scalar_one()
    old = "'recognition_mode',c.recognition_mode,"
    if definition.count(old) != 1:
        raise RuntimeError("Unexpected claim_image_recognition definition")
    op.execute(definition.replace(old, old + "'ocr_prompt',c.ocr_prompt,"))

    definition = op.get_bind().execute(text(
        "SELECT pg_get_functiondef('app.finish_image_recognition(uuid,uuid,jsonb,jsonb,text)'::regprocedure)"
    )).scalar_one()
    old = "CASE recognition_mode WHEN 'paddleocr'"
    if definition.count(old) != 1:
        raise RuntimeError("Unexpected finish_image_recognition definition")
    op.execute(definition.replace(old, "CASE recognition_mode WHEN 'openai_ocr' THEN 'openai-ocr-v1' WHEN 'paddleocr'"))


def downgrade():
    raise RuntimeError("Use a reviewed forward migration; destructive downgrade disabled.")

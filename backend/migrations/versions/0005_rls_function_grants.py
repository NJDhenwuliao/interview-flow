"""Allow RLS policies to call their restricted security-definer helpers."""

from alembic import op

revision = "0005_rls_function_grants"
down_revision = "0004_auth_rls"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("GRANT EXECUTE ON FUNCTION app.request_user_id() TO PUBLIC")
    op.execute("GRANT EXECUTE ON FUNCTION app.request_workspace_id() TO PUBLIC")
    op.execute("GRANT EXECUTE ON FUNCTION app.can_access_workspace(uuid) TO PUBLIC")


def downgrade() -> None:
    raise RuntimeError("Destructive downgrade is disabled. Use a reviewed restore/forward migration.")

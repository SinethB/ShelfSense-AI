"""Make audit_logs append-only, like the inventory ledger.

An audit trail that its subjects can edit proves nothing, so UPDATE and DELETE are revoked from
the runtime role and rejected by a trigger for everyone else (owner included). Removing a whole
tenant is an administrative job that disables the trigger explicitly; TRUNCATE is not affected.

Revision ID: 0003
Revises: 0002
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0003"
down_revision: str | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

APP_ROLE = "shelfsense_app"


def upgrade() -> None:
    op.execute(
        """
        CREATE OR REPLACE FUNCTION forbid_audit_mutation() RETURNS trigger
        LANGUAGE plpgsql AS $$
        BEGIN
          RAISE EXCEPTION 'audit_logs is append-only'
            USING ERRCODE = 'check_violation';
        END $$;
        CREATE TRIGGER audit_logs_immutable
          BEFORE UPDATE OR DELETE ON audit_logs
          FOR EACH ROW EXECUTE FUNCTION forbid_audit_mutation();
        """
    )
    op.execute(
        f"""
        DO $$
        BEGIN
          IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = '{APP_ROLE}') THEN
            REVOKE UPDATE, DELETE ON audit_logs FROM {APP_ROLE};
          END IF;
        END $$;
        """
    )


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS audit_logs_immutable ON audit_logs")
    op.execute("DROP FUNCTION IF EXISTS forbid_audit_mutation()")
    op.execute(
        f"""
        DO $$
        BEGIN
          IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = '{APP_ROLE}') THEN
            GRANT UPDATE, DELETE ON audit_logs TO {APP_ROLE};
          END IF;
        END $$;
        """
    )

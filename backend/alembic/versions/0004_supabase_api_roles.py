"""Keep Supabase's Data API roles away from application tables.

Supabase exposes the ``public`` schema over its REST/GraphQL API to the ``anon`` and
``authenticated`` roles, and its default privileges grant them access to every new table.
ShelfSense never uses that API: all access goes through the FastAPI service as
``shelfsense_app``. The RLS policies would already return no rows to those roles, but revoking
their privileges removes the surface entirely (defence in depth).

On plain PostgreSQL these roles don't exist and this migration does nothing.

Revision ID: 0004
Revises: 0003
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0004"
down_revision: str | None = "0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

API_ROLES = ("anon", "authenticated")


def upgrade() -> None:
    for role in API_ROLES:
        op.execute(
            f"""
            DO $$
            BEGIN
              IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = '{role}') THEN
                REVOKE ALL ON ALL TABLES IN SCHEMA public FROM {role};
                REVOKE ALL ON ALL SEQUENCES IN SCHEMA public FROM {role};
                REVOKE ALL ON ALL FUNCTIONS IN SCHEMA public FROM {role};
                -- Tables created later by the migration role must not be exposed either.
                ALTER DEFAULT PRIVILEGES IN SCHEMA public REVOKE ALL ON TABLES FROM {role};
                ALTER DEFAULT PRIVILEGES IN SCHEMA public REVOKE ALL ON SEQUENCES FROM {role};
                ALTER DEFAULT PRIVILEGES IN SCHEMA public REVOKE ALL ON FUNCTIONS FROM {role};
              END IF;
            END $$;
            """
        )


def downgrade() -> None:
    # Re-exposing application tables to the public API is never wanted; nothing to restore.
    pass

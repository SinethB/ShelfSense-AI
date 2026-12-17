"""Security hardening: Row Level Security, immutable ledger, runtime role grants.

Tenant isolation model
----------------------
* The API connects as a NON-owner role (``shelfsense_app`` by default) that does not have
  BYPASSRLS. Table owners and superusers bypass RLS, so the runtime role must differ.
* Each request sets ``app.business_id`` and ``app.user_id`` transaction-locally after the
  API has verified the caller's membership. Policies below compare against them.
* ``FORCE ROW LEVEL SECURITY`` is enabled too, so the policies also apply to the table owner
  (only superusers / BYPASSRLS roles are exempt).

Revision ID: 0002
Revises: 0001
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0002"
down_revision: str | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

APP_ROLE = "shelfsense_app"

TENANT_TABLES = [
    "branches",
    "audit_logs",
    "categories",
    "suppliers",
    "products",
    "import_jobs",
    "data_quality_issues",
    "sales",
    "sale_items",
    "inventory_events",
    "stock_snapshots",
    "purchase_orders",
    "purchase_order_items",
    "model_runs",
    "model_registry",
    "forecasts",
    "forecast_explanations",
    "anomalies",
    "product_segments",
    "stockout_predictions",
    "recommendations",
    "notifications",
    "assistant_conversations",
    "assistant_messages",
]

CURRENT_BUSINESS = "NULLIF(current_setting('app.business_id', true), '')::uuid"
CURRENT_USER = "NULLIF(current_setting('app.user_id', true), '')::uuid"


def upgrade() -> None:
    # --- helper functions -------------------------------------------------------------
    op.execute(
        f"""
        CREATE OR REPLACE FUNCTION app_current_business() RETURNS uuid
        LANGUAGE sql STABLE AS $$ SELECT {CURRENT_BUSINESS} $$;
        CREATE OR REPLACE FUNCTION app_current_user() RETURNS uuid
        LANGUAGE sql STABLE AS $$ SELECT {CURRENT_USER} $$;
        """
    )

    # --- tenant-owned tables ------------------------------------------------------------
    for table in TENANT_TABLES:
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
        op.execute(
            f"""CREATE POLICY tenant_isolation ON {table}
                USING (business_id = app_current_business())
                WITH CHECK (business_id = app_current_business())"""
        )

    # --- businesses: visible to members; insert allowed only for the business being created
    op.execute("ALTER TABLE businesses ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE businesses FORCE ROW LEVEL SECURITY")
    op.execute(
        """CREATE POLICY business_member_read ON businesses FOR SELECT
           USING (id = app_current_business() OR EXISTS (
               SELECT 1 FROM business_memberships m
               WHERE m.business_id = businesses.id AND m.user_id = app_current_user()))"""
    )
    op.execute(
        """CREATE POLICY business_create ON businesses FOR INSERT
           WITH CHECK (id = app_current_business() AND app_current_user() IS NOT NULL)"""
    )
    op.execute(
        """CREATE POLICY business_update ON businesses FOR UPDATE
           USING (id = app_current_business()) WITH CHECK (id = app_current_business())"""
    )

    # --- memberships: a user sees their own memberships, and all members of the active business
    op.execute("ALTER TABLE business_memberships ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE business_memberships FORCE ROW LEVEL SECURITY")
    op.execute(
        """CREATE POLICY membership_read ON business_memberships FOR SELECT
           USING (user_id = app_current_user() OR business_id = app_current_business())"""
    )
    op.execute(
        """CREATE POLICY membership_write ON business_memberships FOR ALL
           USING (business_id = app_current_business())
           WITH CHECK (business_id = app_current_business())"""
    )

    # --- users: a user can read/write their own profile, and profiles of co-members
    op.execute("ALTER TABLE users ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE users FORCE ROW LEVEL SECURITY")
    op.execute(
        """CREATE POLICY user_self ON users FOR ALL
           USING (id = app_current_user()) WITH CHECK (id = app_current_user())"""
    )
    op.execute(
        """CREATE POLICY user_comember_read ON users FOR SELECT
           USING (EXISTS (SELECT 1 FROM business_memberships m
                          WHERE m.user_id = users.id AND m.business_id = app_current_business()))"""
    )
    # Exact-email lookup used when an admin invites an existing user to their business.
    op.execute(
        """CREATE POLICY user_invite_lookup ON users FOR SELECT
           USING (app_current_business() IS NOT NULL
                  AND email = NULLIF(current_setting('app.lookup_email', true), ''))"""
    )

    # --- immutable inventory ledger ----------------------------------------------------
    op.execute(
        """
        CREATE OR REPLACE FUNCTION forbid_ledger_mutation() RETURNS trigger
        LANGUAGE plpgsql AS $$
        BEGIN
          RAISE EXCEPTION 'inventory_events is append-only; post a correction event instead'
            USING ERRCODE = 'check_violation';
        END $$;
        CREATE TRIGGER inventory_events_immutable
          BEFORE UPDATE OR DELETE ON inventory_events
          FOR EACH ROW EXECUTE FUNCTION forbid_ledger_mutation();
        """
    )

    # --- runtime role grants (role is created by database/roles.sql or docker init) -----
    op.execute(
        f"""
        DO $$
        BEGIN
          IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = '{APP_ROLE}') THEN
            GRANT USAGE ON SCHEMA public TO {APP_ROLE};
            GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO {APP_ROLE};
            REVOKE UPDATE, DELETE ON inventory_events FROM {APP_ROLE};
            REVOKE ALL ON alembic_version FROM {APP_ROLE};
            GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO {APP_ROLE};
          END IF;
        END $$;
        """
    )


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS inventory_events_immutable ON inventory_events")
    op.execute("DROP FUNCTION IF EXISTS forbid_ledger_mutation()")
    for table in [*TENANT_TABLES]:
        op.execute(f"DROP POLICY IF EXISTS tenant_isolation ON {table}")
        op.execute(f"ALTER TABLE {table} DISABLE ROW LEVEL SECURITY")
    for policy, table in [
        ("business_member_read", "businesses"),
        ("business_create", "businesses"),
        ("business_update", "businesses"),
        ("membership_read", "business_memberships"),
        ("membership_write", "business_memberships"),
        ("user_self", "users"),
        ("user_comember_read", "users"),
        ("user_invite_lookup", "users"),
    ]:
        op.execute(f"DROP POLICY IF EXISTS {policy} ON {table}")
    for table in ("businesses", "business_memberships", "users"):
        op.execute(f"ALTER TABLE {table} DISABLE ROW LEVEL SECURITY")
    op.execute("DROP FUNCTION IF EXISTS app_current_business()")
    op.execute("DROP FUNCTION IF EXISTS app_current_user()")

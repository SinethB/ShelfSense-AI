-- Runtime role for the API. It must NOT own the tables and must NOT have BYPASSRLS,
-- otherwise PostgreSQL Row Level Security would be skipped.
-- Run once per database as an administrator, BEFORE `alembic upgrade head`.
-- Replace the password (or use your platform's secret manager).
DO $$
BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'shelfsense_app') THEN
    CREATE ROLE shelfsense_app LOGIN PASSWORD 'change-me-app-password' NOSUPERUSER NOBYPASSRLS NOCREATEDB NOCREATEROLE;
  END IF;
END $$;

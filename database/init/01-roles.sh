#!/bin/sh
# Runs once when the Postgres container initialises an empty data directory.
# Creates the runtime role the API connects as. It owns nothing and cannot bypass
# Row Level Security; migrations run separately as the owner role.
set -eu

: "${APP_DB_PASSWORD:?APP_DB_PASSWORD must be set}"

psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" -v app_password="$APP_DB_PASSWORD" <<'SQL'
SELECT format('CREATE ROLE shelfsense_app LOGIN PASSWORD %L NOSUPERUSER NOBYPASSRLS NOCREATEDB NOCREATEROLE', :'app_password')
WHERE NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'shelfsense_app')
\gexec
GRANT CONNECT ON DATABASE :"DBNAME" TO shelfsense_app;
SQL

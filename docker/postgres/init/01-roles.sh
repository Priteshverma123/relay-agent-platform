#!/bin/sh
# Runtime role for the application. It does NOT own the tables, so row-level security policies
# always apply to it. Migrations (and the LangGraph checkpointer) run as the owner role.
set -eu
psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" <<-SQL
  CREATE EXTENSION IF NOT EXISTS vector;
  DO \$\$ BEGIN
    IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'relay_app') THEN
      CREATE ROLE relay_app LOGIN PASSWORD '${RELAY_APP_DB_PASSWORD}';
    END IF;
  END \$\$;
  GRANT CONNECT ON DATABASE ${POSTGRES_DB} TO relay_app;
SQL

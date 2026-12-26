-- A login role and a database of the same name for each service and for Keycloak, with the rights of the cluster: a plain
-- login that owns its own database and may not even connect to another one. market-maker has no database.
--
-- The image runs this file when its volume is empty. It skips what exists, so after a new name or a dropped database it
-- can be run again:
--   docker compose exec postgres psql -U postgres -f /docker-entrypoint-initdb.d/10-create-databases.sql

\set ON_ERROR_STOP on

CREATE TEMPORARY VIEW wanted (name) AS
  VALUES ('tenants'), ('payments'), ('audit'), ('markets'), ('trading'), ('market_data'), ('keycloak');

-- The password is the name: for local development only.
SELECT format('CREATE ROLE %I LOGIN PASSWORD %L', name, name) FROM wanted -- hooks:allow local development only
WHERE name NOT IN (SELECT rolname FROM pg_roles)
\gexec

SELECT format('CREATE DATABASE %I OWNER %I', name, name) FROM wanted
WHERE name NOT IN (SELECT datname FROM pg_database)
\gexec

SELECT format('REVOKE ALL ON DATABASE %I FROM PUBLIC', name)
FROM (SELECT name FROM wanted UNION ALL VALUES ('postgres'), ('template1')) AS closed (name)
\gexec

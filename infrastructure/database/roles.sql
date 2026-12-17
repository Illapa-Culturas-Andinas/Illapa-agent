-- Base y rol propios del agente, en el mismo servidor PostgreSQL 17 que el CMS.
-- Sigue el patrón de la API de la plataforma (inquiry_api): cada servicio tiene su propia
-- base y solo puede conectarse a ella; el agente no toca la base del CMS.
--
--   illapa_agent  dueño de su base: migra (`illapa-agent-migrate`) y la usa en ejecución.
--
-- Idempotente; ejecútelo con psql como superusuario. La contraseña llega por variable de
-- entorno (\getenv), nunca en este archivo:
--   DB_AGENT_PASSWORD=... psql -h <host> -U postgres -d postgres -f roles.sql
\set ON_ERROR_STOP on
\getenv agent_password DB_AGENT_PASSWORD

DO $agent$
BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'illapa_agent') THEN CREATE ROLE illapa_agent NOLOGIN; END IF;
  ALTER ROLE illapa_agent NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS;
END
$agent$;
\if :{?agent_password}
ALTER ROLE illapa_agent LOGIN PASSWORD :'agent_password';
\endif
SELECT 'CREATE DATABASE illapa_agent OWNER illapa_agent' WHERE NOT EXISTS (SELECT 1 FROM pg_database WHERE datname = 'illapa_agent') \gexec
REVOKE CONNECT ON DATABASE illapa_agent FROM PUBLIC;
GRANT CONNECT ON DATABASE illapa_agent TO illapa_agent;

-- El esquema public de la base del agente pertenece a su rol (PostgreSQL 15+ lo crea a
-- nombre de pg_database_owner, que ya es illapa_agent; esto lo deja explícito).
\connect illapa_agent
ALTER SCHEMA public OWNER TO illapa_agent;
REVOKE CREATE ON SCHEMA public FROM PUBLIC;

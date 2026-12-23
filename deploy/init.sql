-- Called by the official PostgreSQL entrypoint only on an empty volume.
\set ON_ERROR_STOP on
\getenv app_password CAMPUS_DB_PASSWORD
CREATE ROLE campus_app LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE PASSWORD :'app_password';
REVOKE ALL ON DATABASE campus FROM PUBLIC;
GRANT CONNECT, TEMPORARY ON DATABASE campus TO campus_app;
REVOKE CREATE ON SCHEMA public FROM PUBLIC;
GRANT USAGE, CREATE ON SCHEMA public TO campus_app;

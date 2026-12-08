-- Runs once, the first time the Postgres container starts with an empty data folder.
--
-- Two database users:
--   dukaan_admin (created by Docker from POSTGRES_USER): owns the tables, runs migrations.
--   dukaan_app   (created here): what the web app uses. NOT a superuser and NOT allowed
--                to bypass row-level security, so the database itself keeps shops apart.
-- The password here is a local-development value only; production sets its own.
CREATE ROLE dukaan_app LOGIN PASSWORD 'app_dev_password' NOSUPERUSER NOBYPASSRLS NOCREATEDB NOCREATEROLE;
GRANT CONNECT ON DATABASE dukaanai TO dukaan_app;
GRANT USAGE ON SCHEMA public TO dukaan_app;
-- Tables the admin creates later are automatically readable/writable by the app user.
ALTER DEFAULT PRIVILEGES FOR ROLE dukaan_admin IN SCHEMA public
    GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO dukaan_app;
ALTER DEFAULT PRIVILEGES FOR ROLE dukaan_admin IN SCHEMA public
    GRANT USAGE, SELECT ON SEQUENCES TO dukaan_app;

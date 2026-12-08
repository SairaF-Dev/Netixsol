-- Creates the limited database user the web app runs as, and gives it access to this database.
-- Docker runs it once when the database is first created; the tests run it on their own test
-- database. It is safe to run again (it skips what already exists).
--
-- Two database users:
--   dukaan_admin (created by Docker from POSTGRES_USER): owns the tables, runs migrations.
--   dukaan_app   (created here): what the web app uses. NOT a superuser and NOT allowed
--                to bypass row-level security, so the database itself keeps shops apart.
-- The password here is a local-development value only; production sets its own.
DO $$
BEGIN
    IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'dukaan_app') THEN
        CREATE ROLE dukaan_app LOGIN PASSWORD 'app_dev_password'
            NOSUPERUSER NOBYPASSRLS NOCREATEDB NOCREATEROLE;
    END IF;
    EXECUTE format('GRANT CONNECT ON DATABASE %I TO dukaan_app', current_database());
END $$;

GRANT USAGE ON SCHEMA public TO dukaan_app;
-- Tables the admin creates later are automatically readable/writable by the app user.
ALTER DEFAULT PRIVILEGES FOR ROLE dukaan_admin IN SCHEMA public
    GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO dukaan_app;
ALTER DEFAULT PRIVILEGES FOR ROLE dukaan_admin IN SCHEMA public
    GRANT USAGE, SELECT ON SEQUENCES TO dukaan_app;

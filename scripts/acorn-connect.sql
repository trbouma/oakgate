-- Run once as schema owner with psql -v runtime=oakgate_runtime
\set ON_ERROR_STOP on
BEGIN;
DO $$
BEGIN
    IF (SELECT version_num FROM public.alembic_version) IS DISTINCT FROM '0006_timed_gifts' THEN
        RAISE EXCEPTION 'Expected OakGate revision 0006';
    END IF;
END $$;
CREATE SCHEMA acorn_connect;
REVOKE ALL ON SCHEMA acorn_connect FROM PUBLIC;
CREATE TABLE acorn_connect.applications (
    app_id text PRIMARY KEY,
    name text NOT NULL,
    origin text NOT NULL UNIQUE,
    digest text NOT NULL UNIQUE,
    permissions text NOT NULL,
    disabled_at bigint
);
CREATE TABLE acorn_connect.requests (
    id text PRIMARY KEY,
    issuer text NOT NULL,
    app_id text NOT NULL REFERENCES acorn_connect.applications,
    account_ref text NOT NULL,
    owner text NOT NULL,
    wallet_id text NOT NULL,
    permissions text NOT NULL,
    code text NOT NULL,
    days integer NOT NULL CHECK (days IN (1,7,30)),
    created_at bigint NOT NULL,
    version integer NOT NULL CHECK (version = 1)
);
CREATE INDEX ON acorn_connect.requests(owner, wallet_id);
CREATE INDEX ON acorn_connect.requests(app_id, account_ref);
CREATE TABLE acorn_connect.decisions (
    id text PRIMARY KEY REFERENCES acorn_connect.requests,
    approved boolean NOT NULL,
    allowed text NOT NULL,
    decided_at bigint NOT NULL,
    CHECK (approved = (allowed <> ''))
);
CREATE TABLE acorn_connect.revocations (
    id text PRIMARY KEY REFERENCES acorn_connect.decisions,
    revoked_at bigint NOT NULL
);
REVOKE ALL ON ALL TABLES IN SCHEMA acorn_connect FROM PUBLIC;
GRANT USAGE ON SCHEMA acorn_connect TO :"runtime";
GRANT SELECT ON acorn_connect.applications TO :"runtime";
GRANT SELECT, INSERT ON acorn_connect.requests, acorn_connect.decisions,
    acorn_connect.revocations TO :"runtime";
COMMIT;

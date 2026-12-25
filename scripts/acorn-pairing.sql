-- Run once as acorn_connect schema owner with psql -v runtime=oakgate_runtime
\set ON_ERROR_STOP on
BEGIN;
SET LOCAL lock_timeout = '5s';
CREATE TABLE acorn_connect.invitations (
    seq bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    fingerprint text UNIQUE NOT NULL,
    issuer text NOT NULL,
    owner text NOT NULL,
    wallet_id text NOT NULL,
    expires bigint NOT NULL
);
CREATE INDEX ON acorn_connect.invitations(owner, seq DESC);
CREATE TABLE acorn_connect.pairings (
    id text PRIMARY KEY REFERENCES acorn_connect.requests,
    invitation bigint NOT NULL UNIQUE REFERENCES acorn_connect.invitations,
    session_ref text NOT NULL
);
CREATE TABLE acorn_connect.receipts (
    id text PRIMARY KEY REFERENCES acorn_connect.pairings,
    redeemed_at bigint NOT NULL
);
REVOKE ALL ON acorn_connect.invitations, acorn_connect.pairings, acorn_connect.receipts FROM PUBLIC;
GRANT SELECT, INSERT ON acorn_connect.invitations, acorn_connect.pairings,
    acorn_connect.receipts TO :"runtime";
COMMIT;

-- Once as acorn_connect owner with psql -v runtime=oakgate_runtime
\set ON_ERROR_STOP on
BEGIN;
SET LOCAL lock_timeout='5s';
-- Require the Phase 3 schema. Never store record bodies here.
SELECT 1 FROM acorn_connect.receipts LIMIT 0;
CREATE TABLE acorn_connect.pending_writes (
    collection text PRIMARY KEY,
    request_key text NOT NULL,
    started_at bigint NOT NULL
);
REVOKE ALL ON acorn_connect.pending_writes FROM PUBLIC;
GRANT SELECT, INSERT, DELETE ON acorn_connect.pending_writes TO :"runtime";
COMMIT;

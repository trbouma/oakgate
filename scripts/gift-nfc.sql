-- Explicit, optional pilot install by the schema owner. psql -v runtime=...
\set ON_ERROR_STOP on
BEGIN;
DO $$
BEGIN
    IF (SELECT count(*) FROM public.alembic_version) <> 1 OR NOT EXISTS (
        SELECT 1 FROM public.alembic_version WHERE version_num IN ('0005_gift_settlement', '0006_timed_gifts')
    ) THEN
        RAISE EXCEPTION 'Expected revision 0005 or 0006';
    END IF;
END $$;
CREATE SCHEMA gift_nfc;
REVOKE ALL ON SCHEMA gift_nfc FROM PUBLIC;
CREATE TABLE gift_nfc.issuance (
    provision text PRIMARY KEY REFERENCES public.bearer_provisions(id),
    origin_wallet text NOT NULL REFERENCES public.wallets(wallet_id),
    generation bigint NOT NULL CHECK (generation > 0),
    encrypted_credential bytea NOT NULL,
    fingerprint text NOT NULL UNIQUE,
    issued_at bigint NOT NULL,
    verified_at bigint CHECK (verified_at >= issued_at),
    challenge text UNIQUE,
    expires bigint,
    CHECK ((challenge IS NULL) = (expires IS NULL)),
    CHECK (verified_at IS NULL OR challenge IS NULL)
);
REVOKE ALL ON gift_nfc.issuance FROM PUBLIC;
GRANT USAGE ON SCHEMA gift_nfc TO :"runtime";
GRANT SELECT, INSERT, UPDATE (generation, encrypted_credential, fingerprint,
    issued_at, verified_at, challenge, expires) ON gift_nfc.issuance TO :"runtime";
COMMIT;

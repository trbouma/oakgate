-- Optional 0006 pilot. Supply an empty dedicated LOGIN role as gift_pos.
\set ON_ERROR_STOP on
BEGIN;
DO $$
BEGIN
    IF (SELECT version_num FROM public.alembic_version) IS DISTINCT FROM '0006_timed_gifts' THEN
        RAISE EXCEPTION 'Expected revision 0006';
    END IF;
END $$;
GRANT SELECT ON public.alembic_version,public.wallets,public.wallet_bindings,
    public.bearer_wallets,public.bearer_provisions,public.gift_lifecycle,public.gift_transfers,
    public.gift_reservations,public.pos_terminals TO :"gift_pos";
GRANT USAGE ON SCHEMA gift_nfc TO :"gift_pos";
GRANT SELECT ON gift_nfc.issuance TO :"gift_pos";
GRANT INSERT (payment_id,provision,reserved_at,encrypted_intent),
    UPDATE (outcome,resolved_at,encrypted_intent) ON public.gift_reservations TO :"gift_pos";
GRANT UPDATE (accepted_at) ON public.gift_lifecycle TO :"gift_pos";
COMMIT;

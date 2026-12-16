-- Optional 0006 pilot. Supply two distinct, empty LOGIN roles. Run as schema owner.
\set ON_ERROR_STOP on
BEGIN;
DO $$
BEGIN
    IF (SELECT version_num FROM public.alembic_version) IS DISTINCT FROM '0006_timed_gifts' THEN
        RAISE EXCEPTION 'Expected revision 0006';
    END IF;
END $$;
GRANT SELECT ON public.alembic_version,public.wallets,public.wallet_bindings,
    public.bearer_wallets,public.bearer_provisions,public.gift_lifecycle,public.gift_transfers
    TO :"approval", :"worker";
GRANT SELECT ON public.outgoing_payments TO :"worker";
GRANT UPDATE (state,event_id,encrypted_evidence,lease,lease_until,next_attempt)
    ON public.gift_transfers TO :"worker";
GRANT USAGE ON SCHEMA gift_nfc TO :"approval";
GRANT SELECT ON gift_nfc.issuance TO :"approval";
GRANT INSERT (provision,origin_wallet,encrypted_approval,generation,return_days,approved_at),
    UPDATE (activated_at,deadline) ON public.gift_lifecycle TO :"approval";
GRANT INSERT (operation_id,asset,input_keyset,net,fee,fee_limit,provision,purpose,state,encrypted_intent)
    ON public.gift_transfers TO :"approval";
COMMIT;

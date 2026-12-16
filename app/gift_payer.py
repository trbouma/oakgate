"""A single-use Acorn for a reserved POS debit. No change to ordinary Acorns."""
from acorn.acorn import Acorn
from acorn.sweep import keysets


class GiftPayer(Acorn):
    """Apply the gift budget at the common pre-swap step of the pinned Acorn.

    The invoice method's 'fees' argument is not a limit. The amount Acorn
    chooses for the swap already includes the Lightning reserve and melt fee
    (or the Clear recipient fee). Include the swap input fee as well and
    pass the quote back to Acorn for its independent pre-swap checks.
    """
    budget = None
    dispatched = False

    async def swap_for_payment_multi(self, keyset_to_use, proofs_to_use, payment_amount,
                                     *, unit='sat', persist_cash=True, fee_quote=None, **kwargs):
        if self.dispatched or not self.budget or fee_quote is not None:
            raise ValueError('Unexpected gift swap')
        mint, expected_unit, amount, limit, authorize = self.budget
        if (self.known_mints.get(keyset_to_use) != mint or unit != expected_unit
                or not proofs_to_use or type(payment_amount) is not int or payment_amount < amount):
            raise ValueError('Unexpected gift asset')
        rows = await keysets(mint)
        source = next(r for r in rows if r['id'] == keyset_to_use and r.get('unit') == unit)
        output = next(r for r in rows if r.get('active') is True and r.get('unit') == unit)
        rates = [r.get('input_fee_ppk', 0) for r in (source, output)]
        if any(type(rate) is not int or rate < 0 for rate in rates):
            raise ValueError('Invalid fee schedule')
        fee = (rates[0] * len(proofs_to_use) + 999) // 1000
        if payment_amount + fee > amount + limit:
            raise ValueError('Gift fee limit exceeded')
        quote = dict(input_keyset=keyset_to_use, output_keyset=output['id'],
                     input_fee_ppk=rates[0], output_fee_ppk=rates[1], sender_fee=fee,
                     token_amount=payment_amount, denominations=self.powers_of_2_sum(payment_amount))
        authorize()
        self.dispatched = True
        return await super().swap_for_payment_multi(keyset_to_use, proofs_to_use, payment_amount,
            unit=unit, persist_cash=persist_cash, fee_quote=quote, **kwargs)

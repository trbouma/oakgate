"""Operator-only reconciliation of existing funding attempts. No new sends."""
import argparse
import asyncio
from contextlib import closing
import json
import os
import re

from acorn.outbox import TransferJournal

from app.gift_provisioning import GiftProvisioner
from app.gift_reservations import FundingWriter
from app.gift_settlement import pending_funding, reconcile_funding
from app.wallets import configured_service


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='action', required=True)
    commands.add_parser('pending')
    commands.add_parser('reconcile').add_argument('operation')
    args = parser.parse_args(argv)
    if args.action == 'reconcile' and not re.fullmatch('[0-9a-f]{64}', args.operation):
        parser.error('Expected a funding operation ID')
    if not os.getenv('OAKGATE_DATABASE_URL') or os.getenv('OAKGATE_WALLET_RESOLUTION') != 'explicit':
        parser.error('Explicit PostgreSQL wallet resolution required')
    try:
        wallets = configured_service(sync_handles=False)
        if not wallets:
            raise ValueError()
        with closing(wallets.store.database):
            if not wallets.store.database.has_gift_storage:
                raise ValueError()
            # Empty limits deny every fresh funding attempt even when preparation is enabled.
            service = GiftProvisioner(wallets, [])
            if args.action == 'pending':
                result = pending_funding(service, limit=100)
            else:
                journal = TransferJournal(os.environ['OAKGATE_GIFT_JOURNAL'],
                                          os.environ['OAKGATE_GIFT_JOURNAL_KEY'])
                with closing(FundingWriter(wallets.store, os.environ['OAKGATE_GIFT_WORKER_URL'])) as writer:
                    result = asyncio.run(reconcile_funding(service, args.operation, journal=journal, writer=writer))
    except Exception:
        # Never print database errors, wallet material, journal contents or remote responses.
        parser.exit(1, 'Gift recovery incomplete. Verify configuration and the original journal before retrying.\n')
    print(json.dumps(result))


if __name__ == '__main__':
    main()

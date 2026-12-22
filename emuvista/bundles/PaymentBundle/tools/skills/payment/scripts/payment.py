#!/opt/emuvista-agent/venv/bin/python -I
"""Use the signed-in resident's payment wallets."""

import argparse
from contextlib import closing
from datetime import datetime, timezone
from decimal import Decimal
from functools import partial
from http.client import HTTPException
import json
import os
from pathlib import Path
import re
import shlex
import sys
from time import monotonic
from urllib.parse import urlsplit
import uuid

from emuvista_agent.http import request, ServiceHTTPError
from emuvista_tools_payment.client import (
    PaymentError, PaymentSession, banking, card_number, linked_card, money, named_bank,
    payment_db, quote, recipients, select_wallet,
)
from emuvista_tools_payment.transactions import payment_hint, payment_status, receipt, receipt_number, transactions

CONFIG = Path('/etc/emuvista-agent/config.json')


def balance(items, currency=None, wallet=None):
    if not items:
        return {'wallets': [], 'hint': 'No active wallet. Check your membership in the payment app.'}
    if wallet:
        items = [select_wallet(items, currency, wallet)]
    elif currency:
        items = [item for item in items if item['currency'].casefold() == currency.casefold()]
        if not items:
            raise PaymentError('No wallet in that currency.', 'Run balance to see your available currencies.')
    return {'wallets': [{field: item[field] for field in ('name', 'number', 'balance', 'currency')}
                        for item in items]}


def amount_minor(amount, config):
    scale = config['scale']
    if not re.fullmatch(r'[0-9]+(?:\.[0-9]+)?', amount) or len(amount.partition('.')[2]) > scale:
        raise PaymentError('Invalid amount.', f"Enter an amount in {config['currency']} with at most {scale} decimal places.")
    value = Decimal(amount)
    if not 0 < value <= Decimal(2**53 - 1).scaleb(-scale):
        raise PaymentError('Amount is outside the supported range.', 'Enter a positive payment amount.')
    return int(value.scaleb(scale))


def preview(session, args, config, headers, *, maximum_minor=None):
    email = args['recipient'].strip().casefold()
    if not re.fullmatch(r'[^@\s]+@[^@\s]+', email):
        raise PaymentError('Invalid recipient.', 'Use the full public contact email shown on the recipient profile.')
    amount = amount_minor(args['amount'], config)
    if maximum_minor is not None and amount > maximum_minor:
        limit = money(maximum_minor, config['scale'])
        raise PaymentError('Payment exceeds your limit.', f"Enter at most {limit} {config['currency']}.")
    description = args.get('description', '').strip() or 'Transfer'
    if len(description) > 500:
        raise PaymentError('Payment note too long.', 'Use at most 500 characters.')

    use_card = 'bank' in args or 'card' in args
    if use_card and not (args.get('bank') and args.get('card')):
        raise PaymentError('Incomplete card selection.', 'Supply both --bank and --card, or omit both to use your balance.')
    matches = recipients(config, headers, email)
    if not matches:
        raise PaymentError('No wallet found for that public email.',
                           'Ask the recipient for the contact email displayed in their payment profile.')
    matches = [item for item in matches if item['account'] != config['account']]
    if not matches:
        raise PaymentError('This is your sending wallet.', 'Choose a different receiving wallet.')

    intent = {'account': config['account'], 'currency': config['currency'], 'scale': config['scale'],
              'amountMinor': amount, 'description': description}
    result = {'status': 'confirmation_required', 'payer': config['number'], 'currency': config['currency'],
              'amount': money(amount, config['scale']), 'description': description,
              'method': 'card' if use_card else 'balance', 'recipients': []}
    hints = ['No money sent. Check the name, wallet and amount before confirming, or cancel.']
    if use_card:
        if any(item['group'] != config['group'] for item in matches):
            hints.append('Only wallets on this card network are eligible. Use your balance for other wallets.')
        matches = [item for item in matches if item['group'] == config['group']]
        if not matches:
            raise PaymentError('The recipient is outside this card network.',
                               'Omit --bank and --card to preview a wallet transfer.')
        if amount > 100000000 or (config['scale'] > 2 and amount % 10 ** (config['scale'] - 2)):
            raise PaymentError('Unsupported card amount.', 'Use at most two decimal places and a smaller amount.')
        card = linked_card(config, headers, args['bank'], args['card'])
        intent['source'] = card['id']
        result['card'] = card_details(card)

    # Each command identifies exactly one recipient of this preview, even after a new preview replaces it.
    with closing(payment_db(session, config)) as db, db:
        db.execute('DELETE FROM previews')
        for target in matches:
            public = {key: target[key] for key in ('name', 'email', 'wallet', 'number', 'currency')}
            try:
                estimate = quote(config, target, amount)
            except PaymentError as error:
                if len(matches) == 1:
                    raise
                result['recipients'].append({**public, 'unavailable': str(error)})
                continue
            pending = {**intent, 'target': target, 'estimate': estimate}
            choice = db.execute('INSERT INTO previews(data) VALUES (?)', (json.dumps(pending),)).lastrowid
            result['recipients'].append({**public, **estimate, 'choice': choice})
        if not any('choice' in item for item in result['recipients']):
            raise PaymentError('No exchange quote available.', 'Try another sending wallet or check rates later.')
    if any('exchangeRate' in item for item in result['recipients']):
        hints.append('Credits in another currency are estimates. Rates are checked again at confirmation.')
    result['hint'] = ' '.join(hints)
    return result


def cancel(session, items):
    if not items:
        raise PaymentError('No active wallet.', 'Check your wallets in the payment app.')
    with closing(payment_db(session, items[0])) as db, db:
        if not db.execute('DELETE FROM previews').rowcount:
            raise PaymentError('No preview to cancel.', 'Check transactions for payments already submitted.')
    return {'status': 'cancelled', 'hint': 'Preview cancelled. No payment was submitted.'}


def confirm(session, items, headers, choice):
    stale = PaymentError('This choice is no longer available.',
                         'Check transactions for a submitted payment or use the latest preview.')
    if not items or not 0 < choice <= 2**63 - 1:
        raise stale
    with closing(payment_db(session, items[0])) as db, db:
        row = db.execute('SELECT data FROM previews WHERE choice = ?', (choice,)).fetchone()
        if not row:
            raise stale
        pending = json.loads(row[0])
        config = next((item for item in items if item['account'] == pending['account']), None)
        if not config or config['currency'] != pending['currency'] or config['scale'] != pending['scale']:
            raise PaymentError('Your sending wallet changed.', 'Check balance and preview the payment again.')
        target = pending['target']
        current = recipients(config, headers, target['email'], selected=target)
        updated = next((item for item in current if item['account'] == target['account']), None)
        if not updated or any(updated[field] != target[field] for field in ('name', 'number', 'wallet', 'currency')):
            raise PaymentError('The recipient details changed.', 'Check the public email and preview the payment again.')
        estimate = quote(config, updated, pending['amountMinor'])
        if estimate != pending['estimate']:
            raise PaymentError('The exchange rate changed. No money sent.', 'Preview the transfer again to see the new rate.')

        # Only one confirmation can claim this preview. A simultaneous cancel or replacement wins if it got here first.
        if not db.execute('DELETE FROM previews WHERE choice = ?', (choice,)).rowcount:
            raise stale
        db.execute('DELETE FROM previews')

    # Save a lookup number before the request. A lost response must never trigger a second debit.
    pending['id'] = str(uuid.uuid4())
    number = receipt_number(session, config, pending['id'])
    result = {'number': number, 'recipient': target['name'], 'currency': config['currency'],
              'amount': money(pending['amountMinor'], config['scale']),
              'method': 'card' if 'source' in pending else 'balance'}
    try:
        response = verified_payment(pending, submit_transfer(pending, config, headers, target))
    except (ServiceHTTPError, HTTPException, OSError) as error:
        if isinstance(error, ServiceHTTPError) and error.status in (400, 401, 403, 422):
            if error.status == 401:
                raise
            raise PaymentError('Payment declined.', 'Check funds, wallet limits and currency support before trying again.') from None
        response = {}

    # Recheck an uncertain result once using the original payment ID and method. Never resubmit.
    if payment_status(response) == 'unknown':
        try:
            if 'source' in pending:
                lookup = banking(config, headers, '/payments/' + pending['id'])
            else:
                lookup = request({'url': config['accountingURL']}, '/transfers/' + pending['id'], headers=headers)
            response = verified_payment(pending, lookup)
        except (ServiceHTTPError, HTTPException, OSError):
            response = {}
    status = payment_status(response)
    if status == 'failed':
        result['reason'] = response.get('error') or 'The payment was declined.'
    result['status'] = status
    hint = payment_hint(status)
    if hint:
        result['hint'] = hint
    return result


def verified_payment(intent, response):
    """Trust only a receipt for the exact transfer confirmed by the resident."""
    match response:
        case {'id': identifier, 'payer': payer, 'payee': payee, 'amountMinor': amount,
              'source': source, 'currency': currency, 'status': _} if 'source' in intent:
            if source != intent['source'] or currency != intent['currency']:
                return {}
            details = response
        case {'data': {'type': 'transfers', 'id': identifier,
                       'attributes': {'amount': amount, 'state': state},
                       'relationships': {'payer': {'data': {'id': payer}},
                                         'payee': {'data': {'id': payee}}}}} if 'source' not in intent:
            details = {'state': state}
        case _:
            return {}
    if (identifier != intent['id'] or payer != intent['account'] or payee != intent['target']['account']
            or type(amount) is not int or amount != intent['amountMinor']):
        return {}
    return details


def submit_transfer(arguments, config, headers, target):
    if 'source' in arguments:
        return banking(config, headers, '/payments', {
            'id': arguments['id'], 'source': arguments['source'], 'payer': config['account'],
            'payee': target['account'], 'amountMinor': arguments['amountMinor'], 'description': arguments['description'],
        })
    payee = {'type': 'accounts', 'id': target['account']}
    if target['group'] != config['group']:
        base = config['url'].rstrip('/') + ':2025/' + target['group']
        payee['meta'] = {'external': True, 'href': base + '/accounts/' + target['account']}
    data = {'type': 'transfers', 'id': arguments['id'],
            'attributes': {'state': 'committed', 'amount': arguments['amountMinor'],
                           'meta': {'description': arguments['description']}},
            'relationships': {'payer': {'data': {'type': 'accounts', 'id': config['account']}},
                              'payee': {'data': payee}}}
    return request({'url': config['accountingURL']}, '/transfers', method='POST', headers=headers,
                   body={'data': data})


def banks(arguments, config, headers):
    names = [bank['name'] for bank in banking(config, headers, '/providers')['banks']]
    result = {'currency': config['currency'], 'banks': names}
    if not names:
        result['hint'] = 'No banks currently support card linking for this wallet.'
    return result


def card_details(card):
    return {'bank': card['label'], 'type': card['type'], 'last4': card['maskedCard'],
            'currency': card['currency'], 'status': 'available' if card['available'] else 'unavailable'}


def cards(arguments, config, headers):
    sources = banking(config, headers, '/sources')['sources']
    result = {'cards': [card_details(card) for card in sources]}
    if not sources:
        result['hint'] = 'No cards linked. Run banks to see supported banks, then use link-card.'
        return result
    hints = []
    if len({(card['bank'], card['maskedCard']) for card in sources}) < len(sources):
        hints.append('For cards with the same bank and ending, use the full number from the bank app.')
    if any(not card['available'] for card in sources):
        hints.append('Check unavailable cards in the corresponding bank app or try again later.')
    if hints:
        result['hint'] = ' '.join(hints)
    return result


def link_card(config, headers, bank, number, selected, authorize):
    """The bank validates the selected card and obtains consent before Payment saves the link."""
    if not selected:
        raise PaymentError('Card not found at this bank.', 'Check the full card number in the bank app.')
    if selected['status'] != 'active':
        raise PaymentError('This card is ' + selected['status'] + '.', 'Choose an active card in the bank app.')
    if selected['currency'] != config['currency']:
        raise PaymentError('Card and wallet currencies differ.', 'Choose a card in ' + config['currency'] + '.')
    origin = urlsplit(config['url'])
    if origin.scheme != 'http' or not origin.netloc or origin.path not in ('', '/') or origin.query or origin.fragment:
        raise PaymentError('Invalid payment app address.', 'Check the payment service configuration.')
    redirect = config['url'].rstrip('/') + '/bank-accounts'
    try:
        prepared = banking(config, headers, '/links', {
            'bank': bank['id'], 'cardNumber': number, 'redirectURI': redirect,
        })
        callback = authorize(prepared['authorizationURL'], redirect, selected['cardId'])
        banking(config, headers, '/links/complete', callback)
    except ServiceHTTPError as error:
        if error.status in (400, 403):
            raise PaymentError('The card link was declined.',
                               'Check cards for an existing link and verify that both accounts use the same email.') from None
        raise
    except (ValueError, RuntimeError, OSError):
        raise PaymentError('Could not confirm the card link.',
                           'Check cards before retrying. If missing, sign in to the bank again.') from None
    return {'status': 'linked', 'bank': bank['name'], 'type': selected['type'],
            'last4': number[-4:], 'currency': selected['currency']}


def link_from_app(settings, args, config, headers):
    number = card_number(args['card'], full=True)
    bank = named_bank(config, headers, args['bank'])
    app = settings['tool_config'].get('bank', {}).get(bank['id'])
    if not app:
        raise PaymentError('The bank app is not installed.', 'Use a bank app available on this device.')
    from emuvista_tools_bank.client import BankError, BankSession, consent_to_card

    session = BankSession(app, settings['identity'])
    try:
        authorize = partial(consent_to_card, *session.connection())
        selected = session.card_for_consent(number)
    except BankError as error:
        raise PaymentError(str(error), bank['name'] + ' app: ' + error.hint) from None
    except ServiceHTTPError as error:
        if error.status in (401, 403):
            raise PaymentError('Bank sign-in required.', 'Sign in to ' + bank['name'] + ' and retry link-card.') from None
        raise
    return link_card(config, headers, bank, number, selected, authorize)


def unlink_card(arguments, config, headers):
    card = linked_card(config, headers, arguments['bank'], arguments['card'], require_available=False)
    try:
        banking(config, headers, '/links/remove', {'id': card['id']})
    except (ServiceHTTPError, OSError):
        raise PaymentError('Could not confirm removal.',
                           'Run cards to check the link and verify the authorization in your bank app.') from None
    return {**card_details(card), 'status': 'unlinked'}


COMMANDS = {'banks': banks, 'cards': cards, 'unlink-card': unlink_card}


class PaymentParser(argparse.ArgumentParser):
    def error(self, message):
        if sys.argv[1:2] == ['login']:
            raise PaymentError('Login requires an email and a password on stdin.',
                               'Run scripts/payment.py login --email ADDRESS and supply one line on stdin.')
        raise PaymentError('Invalid payment command or arguments.', self.format_usage().strip())


def parser():
    root = PaymentParser(prog='scripts/payment.py', allow_abbrev=False)
    commands = root.add_subparsers(dest='command', required=True)
    for name in ('login', 'balance', 'link-card', 'transfer', 'confirm', 'cancel', 'transactions', 'receipt', *COMMANDS):
        cmd = commands.add_parser(name, allow_abbrev=False)
        cmd.add_argument('--instance', help='Payment app if more than one is installed.')
        if name == 'login':
            cmd.add_argument('--email', required=True, help='Payment email. Supply your password on stdin.')
            continue
        if name == 'confirm':
            cmd.add_argument('choice', type=int, help='Choice number from the latest transfer preview.')
            continue
        if name == 'cancel':
            continue
        if name == 'receipt':
            cmd.add_argument('number', type=int, help='Local receipt number from transactions or confirm.')
            continue
        cmd.add_argument('--currency', help='Wallet currency, such as USD.')
        cmd.add_argument('--wallet', help='Wallet name or number if several use the same currency.')
        if name == 'transactions':
            cmd.add_argument('--direction', choices=('in', 'out'), help='Completed money movements only.')
            cmd.add_argument('--method', choices=('balance', 'card'))
            cmd.add_argument('--status', choices=('completed', 'processing', 'debited', 'failed', 'unknown'))
            cmd.add_argument('--from', metavar='YYYY-MM-DD')
            cmd.add_argument('--to', metavar='YYYY-MM-DD')
            cmd.add_argument('--party', help='Part of the sender or recipient name.')
            cmd.add_argument('--keyword', help='Text in the payment note.')
            cmd.add_argument('--limit', type=int, default=10)
            cmd.add_argument('--page', type=int, default=1)
        if name == 'transfer':
            cmd.add_argument('--recipient', required=True, help='Public contact email of the recipient.')
            cmd.add_argument('--amount', required=True, help='Amount in the sending wallet currency, e.g. 12.50.')
            cmd.add_argument('--description', help='Optional payment note.')
        if name in ('link-card', 'unlink-card', 'transfer'):
            cmd.add_argument('--bank', required=name != 'transfer', help='Bank name shown by banks.')
            cmd.add_argument('--card', required=name != 'transfer', help='Full number for linking, last four or full number otherwise.')
    return root


def operate(settings, command, args):
    session = PaymentSession(settings, args.get('instance'))
    if command == 'login':
        email = args['email'].strip().lower()
        password = sys.stdin.readline().rstrip('\r\n')
        if not email or not password:
            raise PaymentError('Missing login details.', 'Provide your email and one line containing the password.')
        return session.login(email, password)

    items, headers = session.wallets()
    if command == 'balance':
        return balance(items, args.get('currency'), args.get('wallet'))
    if command == 'transactions':
        return transactions(args, items, headers, session)
    if command == 'receipt':
        return receipt(args, items, headers, session)
    if command == 'cancel':
        return cancel(session, items)

    instance = ' --instance ' + shlex.quote(args['instance']) if args.get('instance') else ''
    if command == 'confirm':
        result = confirm(session, items, headers, args['choice'])
        result['receipt'] = f"scripts/payment.py receipt {result['number']}{instance}"
        return result
    config = select_wallet(items, args.get('currency'), args.get('wallet'))
    if command == 'link-card':
        return link_from_app(settings, args, config, headers)
    if command == 'transfer':
        result = preview(session, args, config, headers)
        for recipient in result['recipients']:
            if 'choice' in recipient:
                recipient['confirm'] = f"scripts/payment.py confirm {recipient.pop('choice')}{instance}"
        result['cancel'] = 'scripts/payment.py cancel' + instance
        return result
    return COMMANDS[command](args, config, headers)


def failure(error, command):
    if isinstance(error, PaymentError):
        return {'error': str(error), 'hint': error.result['hint']}
    if isinstance(error, ServiceHTTPError) and error.status == 401:
        return {'error': 'Your payment session expired.', 'hint': 'Sign in again with login --email ADDRESS.'}
    if command == 'confirm':
        return {'error': 'Could not verify the payment result.',
                'hint': 'Check transactions and any bank debit before starting another transfer.'}
    return {'error': 'Payment could not complete the request.', 'hint': 'Check your connection and try again later.'}


def main():
    started = monotonic()
    settings = json.loads(CONFIG.read_text())
    command, args = 'command', {}
    try:
        args = {k: v for k, v in vars(parser().parse_args()).items() if v is not None}
        command = args.pop('command')
        result = operate(settings, command, args)
    except Exception as error:
        result = failure(error, command)

    # Log the operation, never the password or the saved session.
    entry = {'event': 'tool_call', 'source': 'agent', 'tool': 'payment.' + command,
             'agent': settings['identity'], 'run_id': os.getenv('DSH_EMUVISTA_RUN_ID'),
             'call_id': uuid.uuid4().hex, 'timestamp': datetime.now(timezone.utc).isoformat(timespec='milliseconds'),
             'duration_ms': round((monotonic() - started) * 1000), 'arguments': args,
             'result': result, 'status': 'error' if 'error' in result else 'success'}
    if 'error' in result:
        entry['error'] = result['error']
    try:
        with open(settings['framework']['log_path'], 'ab', buffering=0) as log:
            log.write((json.dumps(entry, ensure_ascii=False) + '\n').encode())
    except OSError:
        print('Could not write the payment activity log.', file=sys.stderr)
    print(json.dumps(result, ensure_ascii=False))
    return int('error' in result)


if __name__ == '__main__':
    raise SystemExit(main())

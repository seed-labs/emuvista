"""One resident's wallet and card activity, with local receipt numbers."""

from contextlib import closing
from datetime import date
from functools import cache
from http.client import HTTPException
from urllib.parse import urlencode, urlsplit

from emuvista_agent.http import request, ServiceHTTPError
from emuvista_tools_payment.client import PaymentError, banking, money, payment_db, social_pages


def payment_status(payment):
    """A bank debit can be confirmed before the receiving wallet is credited."""
    state = payment.get('status') or payment.get('state')
    if state in ('committed', 'completed'):
        return 'completed'
    if state in ('failed', 'rejected', 'declined'):
        return 'failed'
    if state == 'bank_debited' or payment.get('bankTransactionId'):
        return 'debited'
    if state in ('new', 'pending', 'submitted', 'needs_review', 'processing'):
        return 'processing'
    return 'unknown'


def payment_hint(status):
    return {
        'processing': 'Payment is being checked. Check this receipt later. Do not pay again.',
        'debited': 'The bank has debited the card. Wallet credit is not yet confirmed. Do not pay again.',
        'failed': 'Payment failed. Check the payment method and available funds before trying again.',
        'unknown': 'Payment could not be confirmed. Check this receipt again later. Do not pay again.',
    }.get(status)


def _number(db, account, identifier):
    # An exchange can appear on two of the resident's wallets with the same transfer ID.
    key = account, identifier
    db.execute('INSERT OR IGNORE INTO receipts(account, identifier) VALUES (?, ?)', key)
    return db.execute('SELECT number FROM receipts WHERE account = ? AND identifier = ?', key).fetchone()[0]


def receipt_number(session, config, identifier):
    with closing(payment_db(session, config)) as db, db:
        return _number(db, config['account'], identifier)


def _payments(config, headers, method):
    if method != 'card':
        offset = 0
        while True:
            query = urlencode({'filter[account]': config['account'], 'sort': '-created',
                               'page[size]': 200, 'page[after]': offset})
            page = request({'url': config['accountingURL']}, '/transfers?' + query, headers=headers)
            yield from page['data']
            if not page['data'] or not page.get('links', {}).get('next'):
                break
            offset += len(page['data'])
    if method != 'balance':
        offset = 0
        while offset is not None:
            page = banking(config, headers, f'/payments?offset={offset}&limit=200')
            yield from page['payments']
            offset = page['nextOffset']


def _names(config, headers):
    """Look up each counterparty once. A private profile must not hide a payment."""
    @cache
    def lookup(group, account):
        try:
            for page in social_pages(config, headers, f'/{group}/members', **{'filter[account]': account}):
                for member in page['data']:
                    linked = member['relationships'].get('account', {}).get('data')
                    if linked and linked['id'] == account:
                        return member['attributes']['name']
        except (ServiceHTTPError, OSError):
            pass
        return 'Unknown'

    return lookup


def _party(payment, config, row, lookup):
    group = config['group']
    outgoing = row['direction'] == 'out'
    if row['method'] == 'card':
        return payment['payeeName'] if outgoing else lookup(group, payment['payer'])
    peer = payment['relationships']['payee' if outgoing else 'payer']['data']
    if not peer:
        return 'Unknown'
    href = peer.get('meta', {}).get('href')
    if href:
        # A cross-currency transfer points to /<group>/accounts/<account>.
        path = urlsplit(href).path.rstrip('/').split('/')
        if len(path) >= 3 and path[-2] == 'accounts':
            group = path[-3]
    return lookup(group, peer['id'])


def _entry(payment, config):
    account = config['account']
    card = 'amountMinor' in payment
    if card:
        payer, payee = payment['payer'], payment['payee']
        attributes, amount = payment, payment['amountMinor']
        description = payment['description']
    else:
        links = payment['relationships']
        payer = (links['payer']['data'] or {}).get('id')
        payee = (links['payee']['data'] or {}).get('id')
        attributes = payment['attributes']
        amount = attributes['amount']
        description = (attributes.get('meta') or {}).get('description', '')
    if account not in (payer, payee):
        return None
    outgoing = payer == account
    status = payment_status(attributes)
    row = {'time': attributes['created'], 'wallet': config['number'],
           'direction': 'out' if outgoing else 'in', 'method': 'card' if card else 'balance',
           'amount': money(amount, config['scale']), 'currency': config['currency'],
           'description': description, 'status': status}
    if card and outgoing:
        row['bank'] = payment.get('bank')
        if payment.get('maskedCard'):
            row['last4'] = payment['maskedCard']
        if status == 'failed' and payment.get('error'):
            row['reason'] = payment['error']
    if status != 'completed':
        if outgoing:
            row['hint'] = payment_hint(status)
        elif status == 'failed':
            row['hint'] = 'Payment failed. No money was received.'
        else:
            row['hint'] = 'Receipt of funds has not been confirmed. Check again later.'
    return row


def _filters(arguments):
    args = {k: v for k, v in arguments.items() if v is not None}
    if not 1 <= args.get('limit', 10) <= 100:
        raise PaymentError('Invalid page size.', 'Use --limit with a number from 1 to 100.')
    if args.get('page', 1) < 1:
        raise PaymentError('Invalid page number.', 'Start with --page 1.')
    for key in ('from', 'to'):
        if key in args:
            try:
                args[key] = date.fromisoformat(args[key]).isoformat()
            except ValueError:
                raise PaymentError(f'Invalid --{key} date.', f'Use YYYY-MM-DD, for example --{key} 2026-12-01.')
    if 'from' in args and 'to' in args and args['from'] > args['to']:
        raise PaymentError('The end date precedes the start date.', 'Use --from and --to in chronological order.')
    if 'direction' in args and args.setdefault('status', 'completed') != 'completed':
        raise PaymentError('Only completed payments count as money in or out.',
                           'Remove --direction to include payments that have not completed.')
    return args


def _matches(row, args):
    day = row['time'][:10]
    if ('from' in args and day < args['from']) or ('to' in args and day > args['to']):
        return False
    if any(key in args and row[key] != args[key] for key in ('direction', 'status')):
        return False
    return 'keyword' not in args or args['keyword'].casefold() in row['description'].casefold()


def transactions(arguments, items, headers, session):
    args = _filters(arguments)
    page, limit = args.get('page', 1), args.get('limit', 10)
    if not items:
        raise PaymentError('No active wallet.', 'Run balance to check your wallets.')
    wallets = [config for config in items
               if ('currency' not in args or config['currency'].casefold() == args['currency'].casefold())
               and ('wallet' not in args or args['wallet'].casefold() in
                    (config['name'].casefold(), config['number'].casefold()))]
    if not wallets:
        raise PaymentError('No matching wallet.', 'Run balance to check your wallets and currencies.')

    lookup = _names(wallets[0], headers)
    rows = []
    for config in wallets:
        for payment in _payments(config, headers, args.get('method')):
            row = _entry(payment, config)
            if not row or not _matches(row, args):
                continue
            if 'party' in args and args['party'].casefold() not in _party(payment, config, row, lookup).casefold():
                continue
            rows.append((row, config, payment))
    rows.sort(key=lambda item: (item[0]['time'], item[1]['account'], item[2]['id']), reverse=True)
    # Only fetch profiles for this page unless a search explicitly needs their names.
    visible = rows[(page - 1) * limit:page * limit]
    for row, config, payment in visible:
        row['party'] = _party(payment, config, row, lookup)
    result = {'total': len(rows), 'page': page, 'nextPage': page + 1 if page * limit < len(rows) else None,
              'transactions': []}
    with closing(payment_db(session, items[0])) as db, db:
        for row, config, payment in visible:
            number = _number(db, config['account'], payment['id'])
            result['transactions'].append({'number': number, **row})
    if not visible:
        if page > 1:
            result['hint'] = 'No more transactions. Start with --page 1.'
        elif args.keys() - {'page', 'limit', 'instance'}:
            result['hint'] = 'No matching transactions. Try fewer filters.'
        else:
            result['hint'] = 'No transactions yet.'
    return result


def receipt(arguments, items, headers, session):
    number = arguments['number']
    if not items:
        raise PaymentError('No active wallet.', 'Run balance to check your wallets.')
    if not 1 <= number <= 2**63 - 1:
        raise PaymentError('Invalid receipt number.', 'Use a number from transactions or payment confirmation.')
    with closing(payment_db(session, items[0])) as db:
        key = db.execute('SELECT account, identifier FROM receipts WHERE number = ?', (number,)).fetchone()
    if not key:
        raise PaymentError('Receipt number not found.', 'Run transactions in this payment app for receipt numbers.')
    account, identifier = key
    config = next((item for item in items if item['account'] == account), None)
    if not config:
        raise PaymentError('The original wallet is unavailable.', 'Check your wallets with balance.')
    try:
        try:
            response = request({'url': config['accountingURL']}, '/transfers/' + identifier, headers=headers)
            payment = response['data']
        except ServiceHTTPError as error:
            if error.status != 404:
                raise
            payment = banking(config, headers, '/payments/' + identifier)
        row = _entry(payment, config) if payment['id'] == identifier else None
        if row:
            row['party'] = _party(payment, config, row, _names(config, headers))
            return {'number': number, **row}
    except (ServiceHTTPError, HTTPException, OSError, KeyError, TypeError) as error:
        if isinstance(error, ServiceHTTPError) and error.status in (401, 403):
            raise
    # The client assigned a number before submitting, so no receipt yet does not imply failure.
    return {'number': number, 'status': 'unknown', 'hint': payment_hint('unknown')}

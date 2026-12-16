#!/opt/emuvista-agent/venv/bin/python -I
"""Use the bank attached to this installed Skill."""

import argparse
from datetime import date, datetime, timezone
from decimal import Decimal
import json
import os
from pathlib import Path
import re
from shlex import quote
import sys
from time import monotonic
from urllib.parse import urlencode
from uuid import uuid4

from emuvista_tools_bank.client import BankError, BankSession, ServiceHTTPError

APP = Path(__file__).resolve().parents[1].name
CONFIG = Path('/etc/emuvista-agent/config.json')


class BankParser(argparse.ArgumentParser):
    def error(self, message):
        # Never echo unparsed credentials into the log.
        if sys.argv[1:2] == ['login']:
            raise BankError('Login takes only --email ADDRESS.',
                            'Run scripts/bank.py login --email ADDRESS and supply your bank password on standard input.')
        if sys.argv[1:2] == ['verify-email']:
            raise BankError('Verification takes no command-line arguments.',
                            'Run scripts/bank.py verify-email and supply the code on standard input.')
        if sys.argv[1:2] == ['issue-card']:
            raise BankError('Use --account to select a deposit account. Its currency applies automatically.',
                            'Run accounts, then use scripts/bank.py issue-card --account NUMBER. '
                            'Add --additional only to request another card.')
        if sys.argv[1:2] == ['transactions'] and message.startswith('argument '):
            raise BankError(message, 'Run scripts/bank.py transactions --help for filters and examples.')
        if message.startswith('the following arguments are required: --'):
            raise BankError('Missing ' + message.split(': ')[-1] + '.', self.format_usage().strip())
        usage = ' '.join(self.format_usage().split()[1:]).replace(' [-h]', '')
        raise BankError('Unknown bank command or unexpected arguments.', 'Check the command syntax. ' + usage)


def command_parser():
    parser = BankParser(prog='scripts/bank.py', description=f'Use {APP} on this device.', allow_abbrev=False)
    commands = parser.add_subparsers(dest='command', required=True)
    login = commands.add_parser('login', allow_abbrev=False,
                                description='Read your bank password as one line from standard input.')
    login.add_argument('--email', required=True, help='The email address registered at this bank.')
    commands.add_parser('verify-email', description='Read the email code as one line from standard input.')
    for name in ('accounts', 'cards'):
        commands.add_parser(name)
    commands.add_parser('savings-products', help='Compare deposit accounts by currency and annual interest rate.')
    balance = commands.add_parser('balance', allow_abbrev=False)
    balance.add_argument('--card', required=True, help='Full card number or last four digits.')

    history = commands.add_parser(
        'transactions', allow_abbrev=False,
        description='List recent activity across your deposit accounts, newest first.',
        epilog='Example: scripts/bank.py transactions --direction out --from 2026-12-01')
    scope = history.add_mutually_exclusive_group()
    scope.add_argument('--account', help='Full deposit account number from accounts.')
    scope.add_argument('--card', help='Only transactions made with this card. Use the number or last four digits.')
    history.add_argument('--direction', choices=('in', 'out'), help='Only posted money in or out.')
    history.add_argument('--from', help='First date, inclusive (YYYY-MM-DD).')
    history.add_argument('--to', help='Last date, inclusive (YYYY-MM-DD).')
    history.add_argument('--payee', help='Match part of a payee name.')
    history.add_argument('--keyword', help='Search the transaction type, description, platform or payee.')
    history.add_argument('--status', choices=('completed', 'pending', 'needs_review', 'declined', 'reversed'))
    history.add_argument('--limit', type=int, default=10, help='Rows per page, 1 to 100.')
    history.add_argument('--before', type=int, help='Continue with nextBefore from the previous page.')
    opening = commands.add_parser('open-account', allow_abbrev=False)
    opening.add_argument('--currency', required=True, type=str.upper, help='Currency code, such as USD.')
    opening.add_argument('--product', help='Exact name from savings-products if several use this currency.')
    issuing = commands.add_parser('issue-card', allow_abbrev=False)
    issuing.add_argument('--account', required=True, help='Full deposit account number from accounts.')
    issuing.add_argument('--additional', action='store_true', help='Confirm another card sharing this balance.')
    return parser


def select_card(cards, number):
    if re.fullmatch(r'[0-9]{4}', number):
        matches = [card for card in cards if card['number'].endswith(number)]
    elif re.fullmatch(r'[0-9]{16,19}', number):
        matches = [card for card in cards if card['number'] == number]
    else:
        raise BankError('Invalid card number.', 'Use the full number or exactly four trailing digits.')
    if not matches:
        raise BankError('No matching card at this bank.', 'Run cards to see your card numbers.')
    if len(matches) > 1:
        raise BankError('Several cards end in these digits.', 'Run cards and use the full number with --card.')
    return matches[0]


def card_details(card):
    return {'card': card['number'], 'type': card['type'], 'account': card['accountNumber'],
            'currency': card['currency'], 'status': card['status'], 'expires': card['expiresOn']}


def list_cards(session):
    cards = session.get('cards')
    if cards:
        return {'cards': [card_details(card) for card in cards]}

    accounts = session.get('summary/accounts')['savings']
    if not accounts:
        hint = 'Run savings-products, then use open-account --currency CODE to open a deposit account.'
    elif any(account['active'] for account in accounts):
        hint = 'Run accounts to choose an active deposit account, then use issue-card --account NUMBER.'
    else:
        hint = 'You need an active deposit account. Run accounts to check the status of your accounts.'
    return {'cards': [], 'hint': hint}


def card_balance(session, card):
    accounts = session.get('summary/accounts')['savings']
    account = next((a for a in accounts if a['id'] == card['accountId']), None)
    if account is None:
        raise BankError('The linked deposit account was not found.', 'Run accounts to check your deposit accounts.')

    result = {'card': card['number'], 'account': account['accountNo'], 'status': card['status'],
              'currency': account['currency'], 'balance': account['accountBalance'],
              'available': account['availableBalance']}
    if card['status'] in ('blocked', 'expired'):
        result['hint'] = (f"This card is {card['status']} and cannot be used for payments. "
                          "Run cards to check your other cards.")
    return result


def account_summary(session, accounts):
    """Report each deposit once, even when several cards draw on it."""
    if not accounts:
        return {'accounts': [], 'hint': 'Run savings-products to compare options, then use open-account.'}

    endings = {}
    for card in session.get('cards'):
        endings.setdefault(card['accountId'], []).append(card['number'][-4:])

    rows = []
    for account in accounts:
        row = {'account': account['accountNo'], 'status': account['status'],
               'currency': account['currency'], 'balance': account['accountBalance'],
               'available': account['availableBalance'], 'cardEndings': endings.get(account['id'], [])}
        if account['productName'] != account['currency']:
            row['product'] = account['productName']
        rows.append(row)
    return {'accounts': rows}


def transactions(session, args):
    query = {key: value for key, value in args.items() if value is not None}
    if not 1 <= query['limit'] <= 100:
        raise BankError('Invalid page size.', 'Use --limit with a number from 1 to 100.')
    if not 1 <= query.get('before', 1) <= 2_147_483_647:
        raise BankError('Invalid page position.', 'Use --before with the nextBefore value from the previous page.')
    for key in ('from', 'to'):
        if key in query:
            try:
                query[key] = date.fromisoformat(query[key]).isoformat()
            except ValueError:
                raise BankError(f'Invalid --{key} date.', f'Use YYYY-MM-DD, for example --{key} 2026-12-01.')
    if 'from' in query and 'to' in query and query['from'] > query['to']:
        raise BankError('The end date precedes the start date.', 'Use --from and --to in chronological order.')
    if 'direction' in query and query.get('status', 'completed') != 'completed':
        raise BankError('Only posted transactions have a direction.',
                        f"Remove --direction to see transactions with --status {query['status']}.")
    if 'card' in query:
        card = select_card(session.get('cards'), query.pop('card'))
        query.update(account=card['accountNumber'], cardId=card['cardId'])

    page = session.get('transactions?' + urlencode(query))
    if not page['transactions']:
        if 'before' in query:
            page['hint'] = 'No older transactions. Remove --before to see the latest activity.'
        elif 'cardId' in query:
            page['hint'] = ("No matching activity on this card. To include deposits and all linked cards, "
                            f"run scripts/bank.py transactions --account {query['account']}.")
        elif query.keys() & {'from', 'to', 'direction', 'payee', 'keyword', 'status'}:
            page['hint'] = 'No matching transactions. Try a wider date range or fewer filters.'
        else:
            page['hint'] = 'No transactions yet.'
    for row in page['transactions']:
        if row['status'] == 'pending':
            row['hint'] = 'The payment is still processing. Check again later before paying again.'
        elif row['status'] == 'needs_review':
            row['hint'] = 'The bank could not confirm the debit. Check the account and the merchant receipt before retrying.'
        elif row['status'] == 'declined':
            row['hint'] = 'The bank declined this payment. No debit was confirmed.'
        elif row['status'] == 'reversed':
            row['hint'] = 'This transaction was reversed and is excluded from money in and out.'
    return page


def product_details(product):
    # The bank already expresses the annual rate in percentage points.
    rate = Decimal(str(product['nominalAnnualInterestRate'])).normalize()
    return {'name': product['name'], 'currency': product['currency']['code'],
            'annualInterestRate': f'{rate:f}%'}


def open_account(session, args):
    currency = args['currency']
    products = session.get('customer-accounts/products')
    if not products:
        raise BankError('This bank has no deposit products.', 'Try another bank or check again later.')
    choices = [p for p in products if p['currency']['code'] == currency]
    if not choices:
        currencies = sorted({p['currency']['code'] for p in products})
        raise BankError(f'This bank does not offer {currency} deposit accounts.',
                        f"Choose from {', '.join(currencies)}, for example --currency {currencies[0]}.")
    name = args.get('product')
    matches = [p for p in choices if name is None or p['name'] == name]
    if len(matches) != 1:
        return {
            'error': (f'Multiple {currency} products are available.' if matches
                      else f'No {currency} product matches that name.'),
            'products': [product_details(p) for p in choices],
            'hint': f"Choose a product by name, for example --product {quote(choices[0]['name'])}.",
        }
    product = matches[0]
    account = session.apply('customer-accounts', 'productId', product['id'])
    return {'account': account['accountNo'], 'product': product['name'], 'currency': args['currency']}


def issue_card(session, accounts, args):
    if not accounts:
        raise BankError('You have no deposit accounts at this bank.',
                        'Run savings-products and open-account before requesting a card.')
    number = args['account']
    account = next((a for a in accounts if a['accountNo'] == number), None)
    if account is None:
        raise BankError('Deposit account not found at this bank.',
                        'Run accounts and copy the full account number, including leading zeros.')
    if not account['active']:
        raise BankError('This deposit account is inactive.', 'Run accounts and choose an active account.')

    card = session.apply('cards', 'accountId', account['id'], additional=args['additional'])
    if card.get('status') == 'confirmation_required':
        return {**card, 'account': number,
                'hint': 'This account already has an active debit card. To request another card '
                        f'sharing its balance, run scripts/bank.py issue-card --account {number} --additional.'}
    try:
        return card_details(card)
    except (KeyError, TypeError):
        return {'status': 'issued', 'account': number, 'hint': 'The bank issued the card. Run cards to see its details.'}


def operate(session, command, args):
    if command == 'login':
        email = args['email'].strip()
        if not re.fullmatch(r'[^\s@]+@[^\s@]+', email):
            raise BankError('Invalid bank login email.', 'Use your full address, e.g. --email alice@mail.com.')
        password = sys.stdin.readline().rstrip('\r\n')
        if not password.strip():
            raise BankError('Missing bank password.', 'Write your bank password on one line to standard input.')
        return session.login(email, password)
    if command == 'verify-email':
        code = sys.stdin.readline().strip()
        if not code:
            raise BankError('Missing verification code.', 'Write the code from the email to standard input.')
        return session.verify_email(code)

    session.connection()
    if command == 'savings-products':
        return {'products': [product_details(p) for p in session.get('customer-accounts/products')]}
    if command == 'open-account':
        return open_account(session, args)
    if command in ('accounts', 'issue-card'):
        accounts = session.get('summary/accounts')['savings']
        if command == 'issue-card':
            return issue_card(session, accounts, args)
        return account_summary(session, accounts)

    if command == 'cards':
        return list_cards(session)
    if command == 'balance':
        return card_balance(session, select_card(session.get('cards'), args['card']))
    if command == 'transactions':
        return transactions(session, args)


def bank_error(error, command):
    if isinstance(error, BankError):
        return error
    if isinstance(error, ServiceHTTPError):
        if isinstance(error.details, dict) and error.details.get('code') == 'error.msg.consumer.otp.delivery.failed':
            return BankError('The bank could not send the verification email.',
                             'Wait and run login again to request a new code.')
        if error.status == 429:
            return BankError('Too many requests to this bank.', 'Wait before trying again.')
        if command == 'login' and error.status in (400, 401, 403):
            return BankError('The bank did not accept your login.',
                             'Check the email and bank password for this app before trying again.')
        if command == 'verify-email' and error.status in (400, 401, 403):
            return BankError('The bank did not accept this code.',
                             'Check the newest code from this bank. If it still fails, start a new login.')
        if error.status == 401:
            return BankError('Your bank session expired.', 'Run login and verify-email again.')
        if command == 'transactions' and error.status == 404:
            return BankError('Deposit account not found at this bank.',
                             'Run accounts and copy the full account number, including leading zeros.')
        if 400 <= error.status < 500:
            return BankError(f'The bank rejected this request (HTTP {error.status}).',
                             'Check your account and the command arguments before trying again.')
    if command in ('issue-card', 'open-account'):
        return BankError('Could not confirm the application.',
                         'Retry the same command with the same details to check this application.')
    return BankError('The bank did not confirm the request.', 'Check the bank connection and try again later.')


def log_call(settings, command, args, result, started):
    """Keep simulated card numbers visible. Passwords and codes stay on standard input."""
    entry = {
        'event': 'tool_call', 'source': 'agent', 'tool': f'{APP}.{command}',
        'agent': settings['identity'], 'run_id': os.getenv('DSH_EMUVISTA_RUN_ID'),
        'call_id': uuid4().hex, 'timestamp': datetime.now(timezone.utc).isoformat(timespec='milliseconds'),
        'duration_ms': round((monotonic() - started) * 1000),
        'arguments': {} if command == 'login' else args,
        'result': result, 'status': 'success',
    }
    if 'error' in result:
        entry.update(status='error', error=result['error'])
    with open(settings['framework']['log_path'], 'ab', buffering=0) as log:
        log.write((json.dumps(entry, ensure_ascii=False) + '\n').encode())


def main():
    started = monotonic()
    settings = json.loads(CONFIG.read_text())
    session = BankSession(settings['tool_config']['bank'][APP], settings['identity'])
    command, args = 'command', {}
    try:
        args = vars(command_parser().parse_args())
        command = args.pop('command')
        result = operate(session, command, args)
    except Exception as error:
        problem = bank_error(error, command)
        result = {'error': str(problem), 'hint': problem.hint}
    try:
        log_call(settings, command, args, result, started)
    except OSError:
        print('Could not write the bank activity log.', file=sys.stderr)
    print(json.dumps(result, ensure_ascii=False))
    return int('error' in result)


if __name__ == '__main__':
    raise SystemExit(main())

#!/usr/bin/python3 -I
"""A resident's stock app. Credentials and transport identifiers stay on this device."""

import argparse
from datetime import date, datetime, timezone
from decimal import Decimal, ROUND_HALF_UP
import fcntl
from hashlib import sha256
from http.client import HTTPException
import json
import os
from pathlib import Path
import re
import ssl
import sys
from time import monotonic
from urllib.error import HTTPError
from urllib.parse import quote, urlencode
from urllib.request import HTTPSHandler, ProxyHandler, Request, build_opener
from uuid import uuid4


CONFIG = Path('/etc/emuvista-agent/config.json')
SIGN_IN = 'Run login --email ADDRESS with your stock password on standard input.'
ORDER_HINTS = {
    'PENDING': 'Submitted. Wait for the exchange to acknowledge this order.',
    'NEW': 'Open. Cash or shares are reserved until a fill or cancellation.',
    'PARTIALLY_FILLED': 'Only the filled quantity traded. The rest is still open.',
    'CANCEL_PENDING': 'Cancellation requested. The remaining quantity can still trade.',
    'CANCELED': 'Canceled. Any previous fills stand.',
    'REJECTED': 'The exchange rejected this order. Check quote, cash and positions before trying again.',
    'FILLED': 'Fully traded. Use transactions for execution prices.',
}


class StockError(Exception):
    def __init__(self, message, hint, **details):
        self.result = {'error': message, 'hint': hint, **details}


def write_json(path, data):
    temporary = path.with_suffix('.tmp')
    temporary.write_text(json.dumps(data))
    temporary.replace(path)


def money(value, label, places=2):
    if not re.fullmatch(r'[0-9]{1,18}(?:\.[0-9]{1,' + str(places) + '})?', value) or Decimal(value) <= 0:
        raise StockError(f'Invalid {label}.', f'Enter a positive USD value with up to {places} decimal places.')
    return Decimal(value)


def input_line(label):
    value = sys.stdin.readline().rstrip('\r\n')
    if not value:
        raise StockError(f'Missing {label}.', f'Provide the {label} on one line of standard input.')
    return value


class StockApp:
    def __init__(self, settings, instance):
        providers = settings['tool_config']['stock']
        if not instance and len(providers) == 1:
            instance = next(iter(providers))
        if instance not in providers:
            raise StockError('Choose a stock app.', 'Use --instance with one of: ' + ', '.join(providers))
        self.settings = settings
        self.provider = providers[instance]
        key = sha256((settings['identity'] + ':' + self.provider['url']).encode()).hexdigest()
        self.directory = Path(settings['framework']['state_directory']).parent / 'stock' / key
        self.directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.session = self.directory / 'session.json'
        tls = ssl.create_default_context(cadata=self.provider['certificate'])
        self.opener = build_opener(ProxyHandler({}), HTTPSHandler(context=tls))

    def request(self, path, data=None, *, method=None):
        headers = {}
        if self.login:
            headers['Authorization'] = 'Bearer ' + self.login['token']
        if data is not None:
            headers['Content-Type'] = 'application/json'
            data = json.dumps(data).encode()
        url = self.provider['url'].rstrip('/') + '/api/v1/' + path
        request = Request(url, data=data, headers=headers, method=method)
        try:
            with self.opener.open(request, timeout=30) as response:
                return json.load(response)
        except HTTPError as error:
            with error:
                try:
                    detail = json.load(error).get('detail')
                except ValueError:
                    detail = None
            if not isinstance(detail, str) or detail.startswith('{'):
                detail = 'The exchange could not process this request.'
            if error.code == 401 and path != 'accounts/login':
                self.session.unlink(missing_ok=True)
                raise StockError('Your session has expired.', SIGN_IN) from None
            if path == 'accounts/login':
                if error.code == 401:
                    raise StockError('Incorrect email or password.', 'Check your stock credentials or register first.')
                if error.code == 403:
                    raise StockError(detail, 'Use verify-email with the code from your inbox, or resend-code.')
            if error.code == 429:
                raise StockError(detail, 'Wait one minute before using resend-code.')
            if error.code >= 500 and path.startswith('accounts/'):
                raise StockError(detail, 'Wait and try again. If registration was interrupted, use resend-code.')
            if error.code >= 500:
                raise StockError(detail, 'Check orders or funds. Retry an uncertain submission with confirm only.')
            hint = 'Check the command with --help.'
            if path.startswith('accounts/'):
                hint = 'Use the email you registered with. For a new code, run resend-code --email ADDRESS.'
            elif 'bank-link' in path or error.code == 403:
                hint = 'Check cards. Link an active USD card with the same email after signing in to the bank.'
            elif path.startswith('cash/'):
                hint = 'Check funds, cash and cards. Check your bank app for balance and card status.'
            elif path.startswith('market'):
                hint = 'Run market or search --keyword NAME and use the listed symbol.'
            elif path.startswith(('orders', 'system-purchases')):
                hint = 'Check orders, cash, positions and quote before preparing a new order.'
            raise StockError(detail, hint) from None

    def account(self, command, args):
        if command == 'status':
            if not self.login:
                return {'signedIn': False, 'hint': SIGN_IN}
            account = self.request('accounts/me')
            return {'signedIn': True, 'email': account['email'], 'name': account['display_name'],
                    'bankLinked': account['bank_linked']}
        if command == 'logout':
            if self.login:
                self.request('accounts/api-keys/revoke', {})
                self.session.unlink()
            return {'signedIn': False, 'hint': 'Open orders remain active.'}
        if self.login:
            raise StockError('Already signed in as ' + self.login['email'] + '.', 'Use status or logout first.')
        pending = self.directory / 'verification'
        email = args.get('email') or (pending.read_text() if pending.exists() else '')
        if not re.fullmatch(r'[^@\s]+@[^@\s]+\.[^@\s]+', email):
            raise StockError('A valid email is required.', 'Use --email with your full mailbox address.')
        data = {'email': email}
        if command in ('login', 'register'):
            data['password'] = input_line('stock password')
        if command == 'login':
            since = datetime.now(timezone.utc).isoformat()
            response = self.request('accounts/login', data)
            write_json(self.session, {'email': email, 'token': response['api_key'],
                                      'account_id': response['account_id'], 'since': since})
            pending.unlink(missing_ok=True)
            return {'signedIn': True, 'email': email}
        if command == 'verify-email':
            code = input_line('verification code').strip()
            if not re.fullmatch('[0-9]{6}', code):
                raise StockError('Expected six digits.', 'Use the newest stock email code, including leading zeros.')
            self.request('accounts/verify-email', {**data, 'code': code})
            pending.unlink(missing_ok=True)
            return {'status': 'verified', 'hint': SIGN_IN}
        pending.write_text(email)
        if command == 'register':
            if not 12 <= len(data['password']) <= 256:
                raise StockError('Invalid password length.', 'Use 12 to 256 characters.')
            data['display_name'] = args['name']
            response = self.request('accounts/register', data)
        else:
            response = self.request('accounts/resend-verification', data)
        ttl = response.get('valid_seconds')
        return {'status': response['status'],
                'hint': f"Use Email inbox and read the latest message from {self.provider['sender']}. "
                        'Enter its six digits with verify-email.' + (f' Valid for {ttl} seconds.' if ttl else '')}

    def watch(self, command, args):
        watches = self.state.setdefault('watchlist', {})
        if command == 'watchlist':
            return {'watchlist': watches, 'hint': 'Use quote SYMBOL for current prices.'}
        symbol = args['symbol'].upper()
        if command == 'unwatch':
            watches.pop(symbol, None)
        else:
            self.request('market/' + quote(symbol, safe=''))
            rule = {key: str(money(args[key], key)) for key in ('above', 'below') if key in args}
            if len(rule) == 2 and Decimal(rule['above']) <= Decimal(rule['below']):
                raise StockError('Overlapping price alerts.', 'Set --above higher than --below.')
            watches[symbol] = rule
        write_json(self.file, self.state)
        return {'symbol': symbol, 'watching': symbol in watches, 'alerts': watches.get(symbol)}

    def bank_card(self, bank, number):
        # Only a full card number needs the bank app installed on this device.
        sys.path.insert(0, self.settings['root'])
        from emuvista_tools_bank.client import BankError, BankSession, ServiceHTTPError

        session = BankSession(self.settings['tool_config']['bank'][bank['app']], self.settings['identity'])
        try:
            connection = session.connection()
            card = session.card_for_consent(number)
        except BankError as error:
            raise StockError(str(error), bank['name'] + ' app: ' + error.hint) from None
        except (ServiceHTTPError, OSError):
            raise StockError('Could not verify this card.', 'Check your login in the bank app.') from None
        if not card or card['status'] != 'active' or card['currency'] != 'USD':
            raise StockError('No active USD card matched.', 'Check the full number and currency in the bank app.')
        return card, connection

    def banking(self, command, args):
        banks = self.request('banks')
        if command == 'banks':
            return {'banks': [bank['name'] for bank in banks], 'currency': 'USD',
                    **({} if banks else {'hint': 'No banks are connected to this exchange.'})}
        names = {bank['id']: bank['name'] for bank in banks}
        if command == 'cards':
            cards = [{'bank': names.get(row['bank'], row['bank']), 'last4': row['masked_card'][-4:],
                      'type': row['type'], 'currency': row['currency'], 'available': row['available']}
                     for row in self.request('bank-links')]
            return {'cards': cards, 'hint': 'Check balances in your bank app.' if cards else
                    'Run banks and link-card to connect your first USD card.'}
        choices = [bank for bank in banks if bank['name'].casefold() == args['bank'].strip().casefold()]
        if len(choices) != 1:
            raise StockError('Bank not found or ambiguous.', 'Run banks and use the exact bank name.')
        bank, number = choices[0], args['card']
        full = bool(re.fullmatch('[0-9]{16,19}', number))
        if not full and (command == 'link-card' or not re.fullmatch('[0-9]{4}', number)):
            raise StockError('Invalid card number.', 'Use the full card number for linking, or four digits after linking.')
        if full:
            if bank['app'] not in self.settings['tool_config'].get('bank', {}):
                raise StockError('This bank app is not installed.', 'Use an installed bank for full card verification.')
            card, connection = self.bank_card(bank, number)
        if command == 'link-card':
            from emuvista_tools_bank.client import consent_to_card
            begin = self.request('bank-links', {'bank': bank['id'], 'card_id': str(card['cardId']),
                                                'card_number': number})
            try:
                result = consent_to_card(*connection, begin['authorization_url'], begin['redirect_uri'], card['cardId'])
            except (ValueError, RuntimeError, OSError):
                raise StockError('Bank consent failed.', 'Check your bank login and retry link-card.') from None
            self.request('bank-links/complete', result)
            return {'status': 'linked', 'bank': bank['name'], 'last4': number[-4:], 'currency': 'USD'}
        matches = [row for row in self.request('bank-links')
                   if row['bank'] == bank['id'] and row['masked_card'][-4:] == number[-4:]
                   and (not full or str(row['card_id']) == str(card['cardId']))]
        if not matches:
            raise StockError('No linked card matched.', 'Check cards or use link-card with the full number.')
        if len(matches) > 1:
            raise StockError('Multiple cards share these digits.', 'Sign in to the bank and use the full card number.')
        link = matches[0]
        if command == 'unlink-card':
            self.request('bank-links/' + link['id'], method='DELETE')
            return {'status': 'unlinked', 'bank': bank['name'], 'last4': number[-4:]}
        if not link['available']:
            raise StockError('The linked card is unavailable.', 'Check this card in the bank app before retrying.')
        amount = money(args['amount'], 'amount')
        if amount > 1_000_000:
            raise StockError('Transfer limit exceeded.', 'Enter at most 1000000 USD.')
        if command == 'withdraw':
            self.check_cash(amount)
        direction = 'DEPOSIT' if command == 'deposit' else 'WITHDRAWAL'
        return self.preview('cash/' + direction.lower() + 's',
                            {'id': str(uuid4()), 'bank_link_id': link['id'], 'amount': str(amount)},
                            {'direction': direction, 'amount': str(amount), 'bank': bank['name'], 'last4': number[-4:]})

    def check_cash(self, needed):
        available = Decimal(str(self.request('cash')['available']))
        if available < needed:
            raise StockError('Insufficient available cash.', 'Reduce the amount or deposit more funds.',
                             available=str(available), required=str(needed), currency='USD')

    def trade(self, command, args):
        symbol, quantity = args['symbol'].upper(), args['quantity']
        if not 1 <= quantity <= 2**53 - 1:
            raise StockError('Invalid quantity.', 'Enter a positive whole number of shares.')
        if self.request('banks') and not self.request('accounts/me')['bank_linked']:
            raise StockError('Trading requires a linked card.', 'Use banks and link-card before placing an order.')
        direct = args.get('direct')
        price = money(args['price'], 'price per share', 8 if direct else 2)
        info = self.request('market/' + quote(symbol, safe=''))
        body = {'symbol': symbol, 'quantity': quantity, 'client_order_id': str(uuid4())}
        if direct:
            if not info['system_purchase']:
                raise StockError(info['system_purchase_reason'], 'Check quote. Limit orders use the local exchange.')
            current = Decimal(str(info['quote']['last_trade_price']))
            if current > price:
                raise StockError('The reference price exceeds your maximum.', 'Check quote and review your cap.',
                                 price=str(current), currency='USD')
            body['max_unit_price'] = str(price)
        else:
            if not info['limit_orders']:
                raise StockError(info['limit_orders_reason'], 'Wait and check market again.')
            body.update(side=command.upper(), limit_price=str(price))
        total = quantity * (current if direct else price)
        if total >= 10**18 or price >= 10**12:
            raise StockError('Order amount too large.', 'Reduce the price or quantity.')
        total = total.quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
        if total <= 0:
            raise StockError('Order value rounds to zero.', 'The total must be at least one cent.')
        if command == 'buy':
            self.check_cash(total)
        else:
            positions = self.request('positions')
            available = next((p['available'] for p in positions if p['symbol'] == symbol), 0)
            if quantity > available:
                raise StockError('Insufficient available shares.', 'Check positions and orders --status open.',
                                 available=available, required=quantity, symbol=symbol)
        fields = {'symbol': symbol, 'quantity': quantity, 'side': command.upper(), 'estimatedTotal': str(total)}
        if direct:
            fields.update(kind='SYSTEM', maxUnitPrice=str(price), referencePrice=str(current))
        else:
            fields.update(kind='LIMIT', limitPrice=str(price))
        return self.preview('system-purchases' if direct else 'orders', body, fields)

    def preview(self, path, body, fields):
        if self.state.get('preview'):
            raise StockError('Another preview is waiting.', 'Use preview to inspect it, then confirm or cancel.')
        summary = {**fields, 'currency': 'USD', 'status': 'confirmation_required',
                   'hint': 'Review the details. Run confirm to submit, or cancel to discard.'}
        self.state['preview'] = {'path': path, 'body': body, 'summary': summary}
        write_json(self.file, self.state)
        return summary

    def complete(self, command):
        intent = self.state.get('preview')
        if not intent:
            raise StockError('No preview is waiting.', 'Check orders and funds before preparing a new request.')
        if command == 'preview':
            return intent['summary']
        if command == 'cancel':
            result = {'status': 'discarded', 'hint': 'This does not cancel an order already submitted.'}
        else:
            # Keep the original UUID on disk until we have a response, including across restarts.
            response = self.request(intent['path'], intent['body'])
            result = {k: v for k, v in response.items() if k not in ('id', 'client_order_id', 'bank_transaction_id')}
            result['currency'] = 'USD'
            if intent['path'] == 'system-purchases':
                result.update(status='FILLED', kind='SYSTEM', side='BUY', filled_quantity=result['quantity'],
                              average_fill_price=result['unit_price'])
            if intent['path'] == 'orders':
                result['kind'] = 'LIMIT'
            if 'direction' in result:
                result['hint'] = 'Only COMPLETED settles funds. Check funds before starting another transfer.'
            else:
                result['hint'] = ORDER_HINTS[result['status']]
        del self.state['preview']
        write_json(self.file, self.state)
        return result

    def history(self, command, args):
        if command == 'cancel-order':
            order = self.request(f"orders/by-number/{args['number']}/cancel", {})
            return {**order, 'hint': ORDER_HINTS[order['status']]}
        query = {k: v for k, v in args.items() if k != 'instance'}
        for field in ('start', 'end'):
            if field in query:
                try:
                    date.fromisoformat(query[field])
                except ValueError:
                    raise StockError('Invalid date.', 'Use YYYY-MM-DD, for example 2026-12-01.') from None
        if query.get('start', '') > query.get('end', '9999-12-31'):
            raise StockError('Invalid date range.', 'Choose a start date on or before the end date.')
        section = 'orders' if command == 'order' else command
        result = self.request('history/' + section + '?' + urlencode(query))
        if command == 'order':
            if not result['items']:
                raise StockError('Order not found.', 'Use the number shown by orders for this account.')
            order = result['items'][0]
            return {**order, 'hint': ORDER_HINTS[order['status']]}
        if not result['items']:
            result['hint'] = 'No matching entries. Check filters or try the first page.'
        return result

    def run(self, command, args):
        self.login = json.loads(self.session.read_text()) if self.session.exists() else None
        if command in ('register', 'resend-code', 'verify-email', 'login', 'status', 'logout'):
            return self.account(command, args)
        if command in ('market', 'search'):
            query = urlencode({'q': args.get('keyword', '')})
            return self.request('market?' + query)
        if command == 'quote':
            info = self.request('market/' + quote(args['symbol'].upper(), safe=''))
            info['fills'] = info['fills'][:10]
            info['orders'] = [row for side in ('BUY', 'SELL')
                              for row in [r for r in info['orders'] if r['side'] == side][:5]]
            return info
        if command == 'banks':
            return self.banking(command, args)
        if not self.login:
            raise StockError('You are signed out.', SIGN_IN)
        self.file = self.directory / (self.login['account_id'] + '.json')
        self.state = json.loads(self.file.read_text()) if self.file.exists() else {}
        if command in ('watch', 'unwatch', 'watchlist'):
            return self.watch(command, args)
        if command in ('cash', 'positions'):
            return self.request(command)
        if command in ('orders', 'order', 'cancel-order', 'transactions', 'funds'):
            return self.history(command, args)
        if command in ('buy', 'sell'):
            return self.trade(command, args)
        if command in ('preview', 'confirm', 'cancel'):
            return self.complete(command)
        return self.banking(command, args)


class StockParser(argparse.ArgumentParser):
    def error(self, message):
        # Never repeat accidental password or verification-code arguments in the log.
        if message.startswith('unrecognized arguments:'):
            message = 'Unexpected arguments. Passwords and email codes go on standard input.'
        elif ': invalid choice:' in message:
            message = 'Invalid choice for ' + message.split(':', 1)[0] + '.'
        elif ': invalid int value:' in message:
            message = message.split(':', 1)[0] + ' must be a whole number.'
        raise StockError(message, self.format_usage().strip())


def parser():
    cli = StockParser(description='Manage your USD trading account.')
    actions = cli.add_subparsers(dest='command', required=True)
    for name in ('register', 'verify-email', 'resend-code', 'login', 'status', 'logout',
                 'market', 'search', 'quote', 'watchlist', 'watch', 'unwatch',
                 'banks', 'cards', 'link-card', 'unlink-card', 'deposit', 'withdraw', 'funds',
                 'cash', 'positions', 'buy', 'sell', 'preview', 'confirm', 'cancel',
                 'orders', 'order', 'cancel-order', 'transactions'):
        sub = actions.add_parser(name)
        sub.add_argument('--instance')
        if name in ('register', 'login', 'verify-email', 'resend-code'):
            sub.add_argument('--email', required=name in ('register', 'login'))
        if name == 'register':
            sub.add_argument('--name', required=True)
        if name == 'search':
            sub.add_argument('--keyword', required=True)
        if name in ('quote', 'watch', 'unwatch', 'buy', 'sell'):
            sub.add_argument('symbol')
        if name == 'watch':
            sub.add_argument('--above')
            sub.add_argument('--below')
        if name in ('link-card', 'unlink-card', 'deposit', 'withdraw'):
            sub.add_argument('--bank', required=True)
            sub.add_argument('--card', required=True)
        if name in ('deposit', 'withdraw'):
            sub.add_argument('--amount', required=True)
        if name in ('buy', 'sell'):
            sub.add_argument('--quantity', type=int, required=True)
            sub.add_argument('--price', required=True)
        if name == 'buy':
            sub.add_argument('--direct', action='store_true')
        if name in ('order', 'cancel-order'):
            sub.add_argument('number', type=int)
        if name in ('orders', 'transactions', 'funds'):
            sub.add_argument('--symbol')
            sub.add_argument('--from', dest='start')
            sub.add_argument('--to', dest='end')
            sub.add_argument('--page', type=int, default=1)
            sub.add_argument('--limit', type=int, default=10)
            if name != 'funds':
                sub.add_argument('--side', choices=['buy', 'sell'])
            if name == 'orders':
                sub.add_argument('--status', choices=['open'] + [s.lower() for s in ORDER_HINTS])
            if name == 'funds':
                sub.add_argument('--number', type=int)
                sub.add_argument('--status', choices=['requested', 'pending', 'completed', 'declined', 'needs_review'])
    cli.commands = actions.choices
    return cli


def main():
    started = monotonic()
    cli = parser()
    command = sys.argv[1] if len(sys.argv) > 1 and sys.argv[1] in cli.commands else 'command'
    settings, args = None, {}
    try:
        if CONFIG.is_file():
            settings = json.loads(CONFIG.read_text())
        args = {k: v for k, v in vars(cli.parse_args()).items() if v is not None}
        command = args.pop('command')
        if not settings:
            raise StockError('Stock app is not configured.', 'Run this command on the resident device.')
        if 'symbol' in args and not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._-]{0,15}', args['symbol']):
            raise StockError('Invalid symbol.', 'Run market and use a listed stock symbol.')
        if not 1 <= args.get('number', 1) < 2**63:
            raise StockError('Invalid receipt number.', 'Use the positive number shown by orders or funds.')
        if not 1 <= args.get('limit', 10) <= 100 or args.get('page', 1) < 1:
            raise StockError('Invalid page or page size.', 'Use --page 1 or higher and --limit 1 to 100.')
        app = StockApp(settings, args.get('instance'))
        with (app.directory / 'lock').open('a') as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            result = app.run(command, args)
    except StockError as error:
        result = error.result
    except (OSError, HTTPException):
        result = {'error': 'The app could not finish this request.',
                  'hint': 'Check your connection and account activity. Retry an uncertain submission with confirm only.'}
    except (ValueError, KeyError):
        result = {'error': 'Unexpected stock service response.', 'hint': 'Check status and retry later.'}
    print(json.dumps(result, ensure_ascii=False))
    failed = isinstance(result, dict) and 'error' in result
    if settings:
        entry = {'event': 'tool_call', 'source': 'agent', 'tool': 'stock.' + command,
                 'agent': settings['identity'], 'run_id': os.getenv('DSH_EMUVISTA_RUN_ID'),
                 'call_id': uuid4().hex, 'timestamp': datetime.now(timezone.utc).isoformat(timespec='milliseconds'),
                 'duration_ms': round((monotonic() - started) * 1000), 'arguments': args,
                 'result': result, 'status': 'error' if failed else 'success'}
        if failed:
            entry['error'] = result['error']
        try:
            with open(settings['framework']['log_path'], 'ab', buffering=0) as log:
                log.write((json.dumps(entry, ensure_ascii=False) + '\n').encode())
        except OSError:
            print('Could not write the stock activity log.', file=sys.stderr)
    return int(failed)


if __name__ == '__main__':
    raise SystemExit(main())

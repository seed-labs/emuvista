"""Payment login and live wallet selection for the resident's apps."""

from contextlib import closing
from decimal import Decimal
from hashlib import sha256
import json
from pathlib import Path
import re
import sqlite3
from tempfile import NamedTemporaryFile
from time import time
from urllib.parse import urlencode

from requests import HTTPError, Session


class PaymentError(RuntimeError):
    def __init__(self, message, hint, **details):
        super().__init__(message)
        self.result = {'error': message, 'hint': hint, **details}


def payment_request(url, *, method='GET', timeout=15, **options):
    with Session() as client:
        client.trust_env = False
        response = client.request(method, url, timeout=timeout, **options)
        response.raise_for_status()
        return response.json() if response.content else None


def provider_for(providers, name):
    if name is None and len(providers) == 1:
        return next(iter(providers.values()))
    if name not in providers:
        raise PaymentError('Choose a payment app.', 'Use --instance with one of: ' + ', '.join(providers))
    return providers[name]


def money(minor, scale):
    """Convert an integer ledger amount to the units displayed by the wallet."""
    return format(Decimal(minor).scaleb(-scale), f'.{scale}f')


def authenticate(provider, email, password):
    origin = provider['url'].rstrip('/')
    try:
        token = payment_request(origin + ':2026/token', method='POST',
                                data={'grant_type': 'password', 'client_id': 'komunitin-app', 'username': email,
                                      'password': password, 'scope': 'email social:read accounting:read accounting:write'})
    except HTTPError as error:
        if error.response.status_code in (400, 401, 403):
            raise PaymentError('Payment sign-in failed.', 'Check your payment email and password.') from None
        raise
    headers = {'Authorization': 'Bearer ' + token['access_token']}
    user = payment_request(origin + ':2028/users/me', headers=headers)['data']
    return {'user': user['id'], 'token': token['access_token'], 'expires': time() + token['expires_in']}


def social_pages(provider, headers, path, **filters):
    offset = 0
    while True:
        query = urlencode({**filters, 'page[size]': 200, 'page[after]': offset})
        page = payment_request(provider['url'].rstrip('/') + ':2028' + path + '?' + query, headers=headers)
        yield page
        if not page.get('links', {}).get('next') or not page['data']:
            return
        offset += len(page['data'])


def wallets(provider, session):
    """Read current memberships, then fetch each active account and its currency from the ledger."""
    origin = provider['url'].rstrip('/')
    headers = {'Authorization': 'Bearer ' + session['token']}
    path = '/users/' + session['user'] + '/members'
    result = []
    for page in social_pages(provider, headers, path, include='group,account'):
        groups = {item['id']: item['attributes'] for item in page.get('included', []) if item['type'] == 'groups'}
        for member in page['data']:
            if member['attributes']['status'] != 'active':
                continue
            links = member['relationships']
            account = links.get('account', {}).get('data')
            if not account:
                continue
            group = groups[links['group']['data']['id']]
            base = origin + ':2025/' + group['code']
            response = payment_request(base + '/accounts/' + account['id'] + '?include=currency', headers=headers)
            details = response['data']['attributes']
            currency = next(item['attributes'] for item in response['included'] if item['type'] == 'currencies')
            result.append({**provider, 'accountingURL': base, 'group': group['code'], 'name': group['name'],
                           'user': session['user'], 'rate': currency.get('rate'),
                           'account': account['id'], 'number': details['code'], 'currency': currency['symbol'],
                           'scale': currency['scale'], 'balance': money(details['balance'], currency['scale'])})
    return result, headers


def public_contacts(config, headers, group, email, account_id=None):
    filters = {'filter[status]': 'active'}
    if account_id:
        filters['filter[account]'] = account_id
    try:
        for page in social_pages(config, headers, '/' + group + '/members', **filters):
            for member in page['data']:
                info = member['attributes']
                account = member['relationships'].get('account', {}).get('data')
                if not account or info['status'] != 'active':
                    continue
                if any(contact['type'] == 'email' and contact['value'].strip().casefold() == email
                       for contact in info.get('contacts') or []):
                    yield info, account['id']
    except HTTPError as error:
        if error.response.status_code != 403:
            raise


def recipients(config, headers, email, selected=None):
    """Search visible profile emails. On confirmation, check just the selected wallet."""
    matches = []
    for page in social_pages(config, headers, '/groups'):
        for resource in page['data']:
            group = resource['attributes']
            code = group['code']
            if group['status'] != 'active' or (selected and selected['group'] != code):
                continue
            currency = {'currency': config['currency']} if code == config['group'] else None
            account_id = selected['account'] if selected else None
            for info, account in public_contacts(config, headers, code, email, account_id):
                if not currency:
                    base = config['url'].rstrip('/') + ':2025/' + code
                    details = payment_request(base + '/currency', headers=headers)['data']['attributes']
                    currency = {'currency': details['symbol'], 'scale': details['scale'],
                                'rate': details.get('rate') if details['status'] == 'active' else None}
                matches.append({'name': info['name'], 'email': email, 'number': info['code'],
                                'wallet': group['name'], 'group': code, 'account': account, **currency})
    return matches


def quote(config, target, amount_minor):
    """Estimate the credit from live currency rates. The ledger checks the exchange path on submission."""
    if target['group'] == config['group']:
        return {}
    source, destination = config.get('rate'), target.get('rate')
    if not all(rate and rate.get('n', 0) > 0 and rate.get('d', 0) > 0 for rate in (source, destination)):
        raise PaymentError('Exchange rate unavailable.', 'Choose another wallet or preview the transfer later.')

    # Like the accounting API, convert minor units and round the recipient's credit down.
    numerator = source['n'] * destination['d']
    denominator = source['d'] * destination['n']
    received = amount_minor * numerator // denominator
    if not received:
        raise PaymentError('The amount rounds down to zero in the receiving wallet.',
                           'Enter a larger amount or choose another currency.')
    rate = Decimal(numerator).scaleb(config['scale'] - target['scale']) / denominator
    return {'exchangeRate': f"1 {config['currency']} = {rate:.10g} {target['currency']}",
            'receiveAmount': money(received, target['scale']), 'receiveCurrency': target['currency']}


def select_wallet(items, currency=None, wallet=None, group=None):
    matches = [item for item in items
               if (not group or group == item['group'])
               and (not currency or currency.casefold() == item['currency'].casefold())
               and (not wallet or wallet.casefold() in (item['name'].casefold(), item['number'].casefold()))]
    if len(matches) == 1:
        return matches[0]
    if not items:
        raise PaymentError('No active wallet.', 'Join a payment community or check your membership in the app.')
    if not matches:
        raise PaymentError('No matching wallet.', 'Run balance to see your wallets and currencies.')
    if len({item['currency'].casefold() for item in matches}) == len(matches):
        raise PaymentError('Choose a currency.', 'Use --currency with one of: ' +
                           ', '.join(item['currency'] for item in matches))
    raise PaymentError('Several wallets match.', 'Use --wallet with a wallet name or number from balance.')


def payment_db(session, config):
    """Keep local receipt numbers and unsubmitted choices separate for each payment login."""
    user = sha256(config['user'].encode()).hexdigest()
    session.file.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    db = sqlite3.connect(session.file.with_suffix('.' + user + '.sqlite3'))
    db.execute('''CREATE TABLE IF NOT EXISTS receipts (
        number INTEGER PRIMARY KEY, account TEXT, identifier TEXT, UNIQUE(account, identifier))''')
    # Do not recycle confirmation numbers when a preview is replaced or cancelled.
    db.execute('''CREATE TABLE IF NOT EXISTS previews (
        choice INTEGER PRIMARY KEY AUTOINCREMENT, data TEXT NOT NULL)''')
    return db


class PaymentSession:
    """One signed-in payment user per device and provider."""

    def __init__(self, settings, instance=None):
        self.provider = provider_for(settings['tool_config']['payment'], instance)
        key = sha256((settings['persona']['id'] + ':' + self.provider['url']).encode()).hexdigest()
        self.file = Path.home() / '.cache' / 'emuvista-payment' / key

    @staticmethod
    def save(path, data):
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        with NamedTemporaryFile(mode='w', dir=path.parent, delete=False) as temp:
            json.dump(data, temp)
        Path(temp.name).replace(path)

    def login(self, email, password):
        self.file.unlink(missing_ok=True)
        session = authenticate(self.provider, email, password)
        with closing(payment_db(self, session)) as db, db:
            db.execute('DELETE FROM previews')
        self.save(self.file, session)
        return {'status': 'authenticated', 'email': email, 'hint': 'Run balance to see your wallets.'}

    def wallets(self):
        hint = 'Run scripts/payment.py login --email ADDRESS in the Payment Skill. Supply your password on stdin.'
        if not self.file.exists():
            raise PaymentError('You are not signed in to Payment.', hint)
        session = json.loads(self.file.read_text())
        if time() < session['expires']:
            try:
                return wallets(self.provider, session)
            except HTTPError as error:
                if error.response.status_code != 401:
                    raise
        raise PaymentError('Your payment session expired.', hint)

    def connection(self, currency=None, wallet=None, group=None):
        items, headers = self.wallets()
        return select_wallet(items, currency, wallet, group), headers


def configuration(context):
    return provider_for(context.tool_config['payment'], context.accounts['payment'].get('instance'))


def resident_wallets(context):
    account = context.accounts['payment']
    provider = configuration(context)
    email = account.get('email') or context.accounts['email']['email']
    return wallets(provider, authenticate(provider, email, account['password']))


def connection(context, group=None):
    items, headers = resident_wallets(context)
    return select_wallet(items, group=group or context.accounts['payment'].get('group')), headers


def banking(config, headers, path, body=None):
    return payment_request(config['accountingURL'] + '/bank' + path, timeout=120,
                           method='GET' if body is None else 'POST', json=body, headers=headers)


def named_bank(config, headers, name):
    if not isinstance(name, str) or not name.strip():
        raise PaymentError('Missing bank name.', 'Run banks and use the displayed bank name.')
    providers = banking(config, headers, '/providers')['banks']
    matches = [bank for bank in providers if bank['name'].casefold() == name.strip().casefold()]
    if not matches:
        raise PaymentError('This wallet does not support that bank.', 'Run banks and use the displayed bank name.')
    if len(matches) > 1:
        raise PaymentError('Several banks share this name.', 'Check the bank in the payment app before proceeding.')
    return matches[0]


def card_number(value, *, full=False):
    if isinstance(value, str):
        number = re.sub(r'[ -]', '', value)
        if re.fullmatch(r'[0-9]{16,19}', number) or (not full and re.fullmatch(r'[0-9]{4}', number)):
            return number
    hint = 'Enter the full card number from your bank app.' if full else (
        'Use the last four digits or the full number as text, including leading zeros.')
    raise PaymentError('Invalid card number.', hint)


def linked_card(config, headers, bank, card, *, require_available=True):
    """Resolve a resident's choice for direct payments, shop checkout and unlinking."""
    number = card_number(card)
    provider = named_bank(config, headers, bank)
    sources = banking(config, headers, '/sources')['sources']
    matches = [item for item in sources if item['bank'] == provider['id'] and item['maskedCard'] == number[-4:]]
    if matches and len(number) > 4:
        try:
            selected = banking(config, headers, '/sources/resolve', {'bank': provider['id'], 'cardNumber': number})
            matches = [item for item in matches if item['id'] == selected['id']]
        except HTTPError as error:
            if error.response.status_code != 404:
                raise
            matches = []
    if not matches:
        raise PaymentError('No linked card matches this bank and number.',
                           'Run cards to check the bank and last four digits, or link-card to add the card.')
    if len(matches) > 1:
        raise PaymentError('Several cards at this bank share those last four digits.',
                           'Check cards in your bank app and use the full card number.')
    if require_available and not matches[0]['available']:
        raise PaymentError('The linked card is unavailable.',
                           'Check the card in your bank app or choose another payment method.')
    return matches[0]

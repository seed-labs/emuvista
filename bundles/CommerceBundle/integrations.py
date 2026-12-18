"""Small clients for the existing, private H98 applications."""

from base64 import b64encode
from contextlib import contextmanager
from datetime import datetime
from http.cookiejar import CookieJar
import json
import re
import socket
import ssl
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, quote
from urllib.request import Request, urlopen, HTTPCookieProcessor, build_opener


class Unavailable(Exception):
    """The peer could not confirm an operation."""


def request(url, data=None, *, headers=None, form=False, method=None, client=urlopen):
    fields = {'Accept': 'application/json', **(headers or {})}
    payload = None
    if data is not None:
        fields['Content-Type'] = 'application/x-www-form-urlencoded' if form else 'application/json'
        payload = (urlencode(data) if form else json.dumps(data)).encode()
    req = Request(url, payload, fields, method=method)
    try:
        with client(req, timeout=20) as response:
            return json.loads(response.read() or b'{}')
    except HTTPError:
        raise
    except (URLError, OSError, ValueError) as error:
        raise Unavailable('服务未确认结果，请稍后重试') from error


def basic(user, password):
    return 'Basic ' + b64encode(f'{user}:{password}'.encode()).decode()


class Ledger:
    def __init__(self, config):
        self.origin = config['ledger']
        self.accounting = self.origin + ':2025/' + config['code']
        self.wallets = config['wallets']
        self.tokens = {}

    def authenticate(self, key, password):
        # Always ask the native token endpoint, even when the settlement
        # worker already has an access token for this simulated account.
        result = request(self.origin + ':2026/token', {
            'grant_type': 'password', 'client_id': 'komunitin-app',
            'username': self.wallets[key]['email'], 'password': password,
            'scope': 'email accounting:read accounting:write',
        }, form=True)
        self.tokens[key] = result['access_token']

    def call(self, key, path, data=None):
        for attempt in range(2):
            if key not in self.tokens:
                self.authenticate(key, self.wallets[key]['password'])
            try:
                return request(self.accounting + path, data,
                               headers={'Authorization': 'Bearer ' + self.tokens[key]})['data']
            except HTTPError as error:
                if error.code != 401 or attempt:
                    raise
                self.tokens.pop(key, None)

    def balance(self, key):
        return self.call(key, '/accounts/' + self.wallets[key]['id'])['attributes']['balance']

    def receipt(self, row):
        try:
            transfer = self.call(row['payer'], '/transfers/' + row['id'])
        except HTTPError as error:
            if error.code == 404:
                return 'missing'
            raise
        if (transfer['id'] != row['id'] or transfer['attributes']['amount'] != row['amount']
                or any(transfer['relationships'][side]['data']['id'] != self.wallets[row[side]]['id']
                       for side in ('payer', 'payee'))):
            return 'mismatch'
        return transfer['attributes']['state']

    def send(self, row):
        # Persist the ID before sending. On a lost response look up the original receipt.
        try:
            self.call(row['payer'], '/transfers', {'data': {
                'id': row['id'], 'type': 'transfers',
                'attributes': {'amount': row['amount'], 'state': 'committed',
                               'meta': {'description': row['description']}},
                'relationships': {role: {'data': {'type': 'accounts', 'id': self.wallets[row[role]]['id']}}
                                  for role in ('payer', 'payee')},
            }})
        except (HTTPError, Unavailable):
            if self.receipt(row) != 'committed':
                raise
        return self.receipt(row)


class Peers:
    def __init__(self, cfg):
        self.cfg = cfg

    @contextmanager
    def helpdesk(self):
        cfg = self.cfg['helpdesk']
        base = cfg['url'] + '/apirest.php'
        headers = {'App-Token': cfg['app_token']}
        session = request(base + '/initSession', headers={
            **headers, 'Authorization': basic(cfg['user'], cfg['password'])})
        headers['Session-Token'] = session['session_token']

        def call(path, data=None, method=None):
            return request(base + path, {'input': data} if data else None, headers=headers, method=method)
        try:
            yield call
        finally:
            try:
                call('/killSession')
            except (HTTPError, Unavailable):
                pass

    def ticket(self, title, content):
        with self.helpdesk() as call:
            return call('/Ticket', {'name': title, 'content': content, 'type': 2})['id']

    def resolve(self, ticket, reply):
        with self.helpdesk() as call:
            call('/ITILFollowup', {'itemtype': 'Ticket', 'items_id': ticket, 'content': reply, 'is_private': 0})
            call('/Ticket/' + str(ticket), {'id': ticket, 'status': 5}, 'PUT')
            if int(call('/Ticket/' + str(ticket))['status']) not in (5, 6):
                raise Unavailable('工单未完成，请在客服台核对')

    @contextmanager
    def frappe(self):
        cfg = self.cfg['erp']
        browser = build_opener(HTTPCookieProcessor(CookieJar()))
        request(cfg['url'] + '/api/method/login', {'usr': 'Administrator', 'pwd': cfg['password']},
                form=True, client=browser.open)
        token = None

        def resource(doctype, *, filters=None, fields=None, create=None):
            nonlocal token
            endpoint = cfg['url'] + '/api/resource/' + quote(doctype, safe='')
            if create is None:
                query = urlencode({'filters': json.dumps(filters or {}), 'fields': json.dumps(fields or ['name']),
                                   'limit_page_length': 100, 'order_by': 'creation desc'})
                return request(endpoint + '?' + query, client=browser.open)['data']
            if token is None:
                with browser.open(cfg['url'] + '/app', timeout=15) as response:
                    match = re.search(r'frappe\.csrf_token\s*=\s*["\']([^"\']+)', response.read().decode())
                    token = match[1] if match else ''
            return request(endpoint, create, headers={'X-Frappe-CSRF-Token': token},
                           client=browser.open)['data']
        try:
            yield resource
        finally:
            try:
                request(cfg['url'] + '/api/method/logout', client=browser.open)
            except (HTTPError, Unavailable):
                pass

    def customer(self, name):
        with self.frappe() as resource:
            found = resource('Customer', filters={'customer_name': name})
            if not found:
                # Existing ERP documents can still use the original customer name.
                found = resource('Customer', filters={'customer_name': name + '（模拟商户）'})
            if found:
                return found[0]['name']
            return resource('Customer', create={'customer_name': name, 'customer_type': 'Company',
                            'customer_group': 'Commercial', 'territory': 'Rest Of The World'})['name']

    def notify(self, channel, text):
        chat = self.cfg['chat']
        tls = ssl.create_default_context(cafile='/chat-certificates/ca.pem')
        result = request(chat['url'] + '/api/v1/messages', {
            'type': 'stream', 'to': channel, 'topic': '业务运营中心', 'content': text,
        }, headers={'Authorization': basic(chat['email'], chat['api_key'])}, form=True,
            client=lambda req, timeout: urlopen(req, timeout=timeout, context=tls))
        return result['id']

    def audit(self, actor, action, reference):
        stamp = datetime.now().strftime('%b %e %H:%M:%S')
        body = f'<14>{stamp} commerce operations: actor={actor} action={action} ref={quote(reference)}'
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.sendto(body.encode(), (self.cfg['audit'], 1515))

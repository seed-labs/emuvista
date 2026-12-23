"""Customer sessions and explicit card consent through the bank's existing APIs."""

from datetime import datetime
import fcntl
from hashlib import sha256
from http.cookiejar import LWPCookieJar
import json
from math import ceil
from pathlib import Path
import re
from time import time
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlencode, urlsplit, urlunsplit, unquote
from urllib.request import HTTPCookieProcessor, HTTPRedirectHandler, ProxyHandler, Request, build_opener
from uuid import uuid4


def bank_request(config, path, *, opener, headers, body=None):
    req = Request(config['url'].rstrip('/') + path, headers=headers)
    if body is not None:
        req.add_header('Content-Type', 'application/json')
        req.data = json.dumps(body).encode()
    with opener.open(req, timeout=config.get('timeout', 15)) as response:
        return json.load(response)


class BankError(ValueError):
    def __init__(self, message, hint):
        super().__init__(message)
        self.hint = hint
        self.result = {'error': message, 'hint': hint}


def expires_at(response):
    """The bank returns the challenge or session deadline in UTC."""
    try:
        return datetime.fromisoformat(response['expiresAt'].replace('Z', '+00:00')).timestamp()
    except (KeyError, TypeError, AttributeError, ValueError):
        raise BankError('The bank did not confirm sign-in.', 'Wait and start a new login.') from None


def configuration(context, bank=None):
    accounts = context.accounts['bank']
    bank = bank or next(iter(accounts))
    if bank not in accounts:
        raise ValueError('Bank is not configured for this agent')
    provider = context.tool_config['bank'][bank]
    identity = accounts[bank]
    email = identity.get('email') or context.accounts['email']['email']
    return {**provider, 'email': email, 'password': identity['password']}


class BankSession:
    """Keep one bank login per resident and bank across separate Skill commands."""

    def __init__(self, config, device_id):
        self.config = config
        self.headers = {'X-Device-Fingerprint': 'agent-' + device_id}
        key = sha256((device_id + ':' + config['url']).encode()).hexdigest()
        self.directory = Path.home() / '.cache' / 'emuvista-bank' / key
        self.directory.mkdir(parents=True, mode=0o700, exist_ok=True)
        self.pending = self.directory / 'pending'
        self.cookies = LWPCookieJar(str(self.directory / 'cookies'))
        self.opener = build_opener(ProxyHandler({}), HTTPCookieProcessor(self.cookies))

    def login(self, email, password):
        response = bank_request(self.config, '/api/v1/authentication/login',
                                headers=self.headers, opener=self.opener,
                                body={'email': email, 'password': password})
        deadline = expires_at(response)
        seconds = ceil(deadline - time())
        if not response.get('challengeToken') or seconds <= 0:
            raise BankError('No valid login request was received.', 'Wait and start a new login.')
        self.pending.write_text(json.dumps({'challengeToken': response['challengeToken'], 'deadline': deadline}))
        self.cookies.save(ignore_discard=True)
        duration = f'about {round(seconds / 60)} minutes' if seconds >= 120 else f'{seconds} seconds'
        return {'status': 'verification_sent',
                'hint': f"Read the latest [{self.config['name']}] verification email and enter the code "
                        f"with verify-email. The code expires in {duration}."}

    def pending_login(self):
        if not self.pending.exists():
            raise BankError('No login is awaiting verification.', 'Run login --email ADDRESS first.')
        pending = json.loads(self.pending.read_text())
        if pending['deadline'] <= time():
            self.pending.unlink()
            raise BankError('The verification code expired.', 'Run login --email ADDRESS to get a new code.')
        return pending['challengeToken']

    def signed_in(self):
        return any(cookie.name.endswith('_access_token') and cookie.value and not cookie.is_expired()
                   for cookie in self.cookies)

    def verify_email(self, otp):
        challenge = self.pending_login()
        if not re.fullmatch(r'[a-zA-Z0-9]{6}', otp):
            raise BankError('Invalid code format.',
                            'Enter the six letters or digits from the email, including any leading zeros.')
        self.cookies.load(ignore_discard=True)
        response = bank_request(self.config, '/api/v1/authentication/2fa', headers=self.headers,
                                opener=self.opener, body={'challengeToken': challenge, 'token': otp})
        self.pending.unlink()
        if expires_at(response) <= time() or not self.signed_in():
            raise BankError('No active bank session was established.', 'Start a new login before continuing.')
        self.cookies.save(ignore_discard=True)
        return {'status': 'authenticated'}

    def connection(self):
        if self.pending.exists():
            self.pending_login()
            raise BankError('Sign-in is awaiting verification.',
                            'Read the latest verification email from this bank and run verify-email.')
        if not Path(self.cookies.filename).exists():
            raise BankError('You are not signed in to this bank.', 'Run login --email ADDRESS first.')
        self.cookies.load(ignore_discard=True)
        if not self.signed_in():
            raise BankError('Your bank session expired.', 'Sign in again with login --email ADDRESS.')
        return self.config, self.opener, self.headers

    def get(self, path):
        return bank_request(self.config, '/api/v1/' + path, opener=self.opener, headers=self.headers)

    def card_for_consent(self, number):
        """Only pass the selected card's authorization details to the requesting app."""
        for card in self.get('cards'):
            if card['number'] == number:
                return {key: card[key] for key in ('cardId', 'type', 'currency', 'status')}
        return None

    def apply(self, path, field, target, *, additional=False):
        """Keep the request ID across script runs until the bank confirms the application."""
        pending = self.directory / f'{field}-{target}'
        with (self.directory / 'applications.lock').open('a') as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            if not pending.exists():
                # A retry may already have issued the card. Only check new applications.
                if path == 'cards' and not additional:
                    endings = [card['number'][-4:] for card in self.get('cards')
                               if card['accountId'] == target and card['status'] == 'active']
                    if endings:
                        return {'status': 'confirmation_required', 'existingCards': endings}
                pending.write_text(str(uuid4()))
            result = bank_request(self.config, '/api/v1/' + path,
                                  opener=self.opener, headers=self.headers,
                                  body={field: target, 'id': pending.read_text()})
            confirmation = 'accountNo' if path == 'customer-accounts' else 'cardId'
            if not isinstance(result, dict) or not result.get(confirmation):
                raise RuntimeError('The bank did not confirm the application.')
            pending.unlink()
            return result


def connection(context, bank=None):
    return BankSession(configuration(context, bank), context.identity).connection()


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, request, fp, code, message, headers, url):
        return None


def _location(opener, url, headers, body=None):
    try:
        with opener.open(Request(url, headers=headers, data=body), timeout=30):
            raise RuntimeError('Bank authorization did not return a redirect')
    except HTTPError as error:
        if error.code in (302, 303) and error.headers.get('Location'):
            location = error.headers['Location']
            error.close()
            return location
        error.close()
        raise RuntimeError('Bank authorization returned HTTP ' + str(error.code)) from None


def _origin(url):
    parsed = urlsplit(url)
    if parsed.scheme != 'http' or not parsed.hostname or parsed.username or parsed.password or parsed.fragment:
        raise ValueError('Invalid bank authorization address')
    return parsed.scheme, parsed.hostname, parsed.port or 80


def _one(query, name):
    values = query.get(name, [])
    if len(values) != 1 or not values[0]:
        raise ValueError('Invalid bank authorization response')
    return values[0]


def _bank_address(config, url):
    """Translate this configured bank's browser origin into its simulated address."""
    allowed = {_origin(config['url']), _origin(config.get('browserURL', config['url']))}
    if _origin(url) not in allowed:
        raise ValueError('Authorization address belongs to another bank')
    parsed, internal = urlsplit(url), urlsplit(config['url'])
    return urlunsplit((internal.scheme, internal.netloc, parsed.path, parsed.query, ''))


def authorize_card(context, bank, authorization_url, redirect_uri, card_id):
    return consent_to_card(*connection(context, bank), authorization_url, redirect_uri, card_id)


def consent_to_card(config, authenticated, headers, authorization_url, redirect_uri, card_id):
    """Return a private OAuth callback to the composing caller, never to the model."""
    authorization_url = _bank_address(config, authorization_url)
    authorization = urlsplit(authorization_url)
    query = parse_qs(authorization.query)
    scopes = {'openbanking:cards.read', 'openbanking:payments'}
    if (_origin(authorization_url) != _origin(config['url'])
            or authorization.path != '/api/v1/oauth2/authorize'
            or _one(query, 'redirect_uri') != redirect_uri
            or _one(query, 'response_type') != 'code'
            or _one(query, 'code_challenge_method') != 'S256'
            or set(_one(query, 'scope').split()) != scopes):
        raise ValueError('Bank authorization does not match the requested card-link flow')
    original_state = _one(query, 'state')
    client_id = _one(query, 'client_id')
    cookies = next(handler.cookiejar for handler in authenticated.handlers if isinstance(
        handler, HTTPCookieProcessor))
    opener = build_opener(ProxyHandler({}), HTTPCookieProcessor(cookies),
                          _NoRedirect())
    location = _location(opener, authorization_url, {**headers, 'Accept': 'text/html'})
    consent = urlsplit(location)
    if consent.path == '/consent':
        _bank_address(config, location)
        parameters = parse_qs(consent.query)
        if _one(parameters, 'client_id') != client_id or set(_one(parameters, 'scope').split()) != scopes:
            raise ValueError('Bank consent changed the requested permissions')
        consent_state = _one(parameters, 'state')
        preview = bank_request(config, '/api/v1/cards/authorization?' + urlencode({'state': consent_state}),
                               opener=opener, headers=headers)
        if preview['cardId'] != card_id:
            raise ValueError('Bank consent refers to another card')
        cookie_request = Request(config['url'].rstrip('/') + '/api/v1/oauth2/authorize')
        cookies.add_cookie_header(cookie_request)
        csrf = re.search(r'(?:^|;\s*)XSRF-TOKEN=([^;]+)', cookie_request.get_header('Cookie', ''))
        if not csrf:
            raise RuntimeError('Bank consent CSRF token was not received')
        fields = [('client_id', client_id), ('state', consent_state), ('_csrf', unquote(csrf[1]))]
        fields.extend(('scope', scope) for scope in sorted(scopes))
        location = _location(opener, config['url'].rstrip('/') + '/api/v1/oauth2/authorize',
                             {**headers, 'Content-Type': 'application/x-www-form-urlencoded'},
                             urlencode(fields).encode())
    callback = urlsplit(location)
    expected = urlsplit(redirect_uri)
    result = parse_qs(callback.query)
    if (_origin(location) != _origin(redirect_uri) or callback.path != expected.path
            or 'error' in result or _one(result, 'state') != original_state):
        raise ValueError('Bank callback did not match the card-link request')
    return {'state': original_state, 'code': _one(result, 'code')}

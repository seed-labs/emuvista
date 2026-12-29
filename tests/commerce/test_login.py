"""Local tests for simulated role boundaries and native payment login."""

from http.cookies import SimpleCookie
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch
from urllib.error import HTTPError

ROOT = Path(__file__).resolve().parents[2]
with patch.object(sys, 'path', [str(ROOT / 'emuvista/bundles/CommerceBundle'), *sys.path]):
    import server
    import integrations


class WalletConfigurationTests(unittest.TestCase):
    def test_initial_logins_are_private_and_stable_across_parallel_builds(self):
        from examples.H98_virtual_company.virtual_company import initial_logins

        with TemporaryDirectory() as temp:
            state = Path(temp)
            with ThreadPoolExecutor(max_workers=4) as pool:
                builds = list(pool.map(initial_logins, [state] * 8))
            self.assertTrue(all(snapshot == builds[0] for snapshot in builds))
            admins = builds[0]['administrators'].values()
            self.assertEqual(len(set(admins)), 6)
            self.assertEqual((state / 'initial-logins.json').stat().st_mode & 0o777, 0o600)

    def test_upgrade_preserves_existing_staff_and_service_logins(self):
        from examples.H98_virtual_company.virtual_company import initial_logins

        with TemporaryDirectory() as temp:
            state = Path(temp)
            (state / 'wallet-passwords.json').write_text('{}')
            logins = initial_logins(state)
            self.assertEqual(logins['employees']['EMP0001'], 'EmployeeDemo123!')
            self.assertEqual(logins['administrators']['erp'], 'ERPAdminDemo123!')
            self.assertEqual(initial_logins(state), logins)

    def test_new_builds_use_the_published_wallet_logins(self):
        from examples.H98_virtual_company.virtual_company import configure_wallet_accounts

        folder = ROOT / 'examples/H98_virtual_company'
        wallets = json.loads((folder / 'commerce.json').read_text())['wallets']
        published = json.loads((folder / 'wallet-logins.json').read_text())
        self.assertEqual(len(set(published.values())), len(published))
        for password in published.values():
            self.assertRegex(password, r'^[a-f0-9]{24}$')
        with TemporaryDirectory() as temp:
            for state in (None, Path(temp)):
                configured = configure_wallet_accounts(wallets, state)
                public = {w['key']: w['password'] for w in configured if w['type'] != 'internal'}
                self.assertEqual(public, published)
            self.assertEqual(configure_wallet_accounts(wallets, Path(temp)), configured)

        with TemporaryDirectory() as temp:
            state = Path(temp)
            with ThreadPoolExecutor(max_workers=4) as pool:
                builds = list(pool.map(lambda _: configure_wallet_accounts(wallets, state), range(8)))
            self.assertTrue(all(accounts == builds[0] for accounts in builds))
            self.assertEqual((state / 'wallet-passwords.json').stat().st_mode & 0o777, 0o600)

    def test_saved_wallet_logins_preserve_legacy_ledger_configuration(self):
        from examples.H98_virtual_company.virtual_company import configure_wallet_accounts

        folder = ROOT / 'examples/H98_virtual_company'
        wallets = json.loads((folder / 'commerce.json').read_text())['wallets']
        # This older ledger predates the clearing account and used per-build passwords.
        old = {w['key']: f'H98-{index:020x}' for index, w in enumerate(wallets) if w['type'] != 'internal'}
        with TemporaryDirectory() as temp:
            state = Path(temp)
            (state / 'wallet-passwords.json').write_text(json.dumps(old))
            configured = configure_wallet_accounts(wallets, state)
            self.assertEqual({w['key']: w['password'] for w in configured}, old)


class LoginTests(unittest.TestCase):
    def setUp(self):
        self.service = Mock()
        self.service.cfg = {
            'ledger': 'http://ledger.invalid', 'code': 'DEMO',
            'wallets': {
                'lin': {'type': 'personal', 'email': 'lin@wallet.test'},
                'tea': {'type': 'store', 'email': 'tea@wallet.test'},
            },
        }
        self.service.ledger = integrations.Ledger(self.service.cfg)
        self.sessions = {}
        state = patch.multiple(server, service=self.service, sessions=self.sessions, create=True)
        state.start()
        self.addCleanup(state.stop)
        self.handler = object.__new__(server.Handler)
        self.handler.headers = {'X-H98-Site': 'personal'}
        self.handler.server = Mock(staff=False)
        self.handler.reply = Mock()
        self.body = {'account': 'lin', 'password': 'a' * 24}

    def sign_in(self):
        self.handler.login(self.body)
        cookie = SimpleCookie(self.handler.reply.call_args.kwargs['cookie'])['h98_personal']
        self.assertTrue(cookie['httponly'])
        self.assertEqual(cookie['samesite'], 'Strict')
        self.handler.headers['Cookie'] = 'h98_personal=' + cookie.value
        self.assertEqual(self.handler.user(), 'lin')
        return cookie.value

    @patch.object(integrations, 'request', return_value={'access_token': 'local-test'})
    def test_saved_password_still_authenticates_with_the_native_ledger(self, request):
        self.body['password'] = 'H98-' + 'a' * 20
        self.sign_in()
        self.assertEqual(request.call_args.args[1]['password'], self.body['password'])

    @patch.object(integrations, 'request', return_value={'access_token': 'local-test'})
    def test_login_checks_live_credentials_even_with_cached_token(self, request):
        token = self.sign_in()
        self.assertEqual(request.call_args.args[1]['username'], 'lin@wallet.test')
        request.side_effect = HTTPError('http://ledger.invalid', 401, 'Denied', {}, None)
        with self.assertRaises(server.Problem) as problem:
            self.handler.login(dict(self.body, password='b' * 24))
        self.assertEqual(problem.exception.status, 401)
        self.assertEqual(request.call_count, 2)
        self.assertEqual(list(self.sessions), [token])

    @patch.object(integrations, 'request')
    def test_no_guest_or_cross_role_login(self, request):
        for body in ({'account': 'lin'}, dict(self.body, account='tea'),
                     dict(self.body, account='unknown'), dict(self.body, password='invalid')):
            with self.assertRaises(server.Problem):
                self.handler.login(body)
        request.assert_not_called()
        self.assertFalse(self.sessions)

    @patch.object(integrations, 'request', return_value={'access_token': 'local-test'})
    def test_session_rotation_expiry_and_role_binding(self, request):
        old = self.sign_in()
        current = self.sign_in()
        self.assertNotIn(old, self.sessions)
        self.handler.headers = {'X-H98-Site': 'store', 'Cookie': 'h98_store=' + current}
        with self.assertRaises(server.Problem):
            self.handler.user()
        self.handler.headers = {'X-H98-Site': 'personal', 'Cookie': 'h98_personal=' + current}
        self.sessions[current] = ('lin', 0)
        with self.assertRaises(server.Problem):
            self.handler.user()

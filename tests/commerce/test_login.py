"""Local tests for simulated role boundaries and native payment login."""

from http.cookies import SimpleCookie
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock, patch
from urllib.error import HTTPError

ROOT = Path(__file__).resolve().parents[2]
with patch.object(sys, 'path', [str(ROOT / 'emuvista/bundles/CommerceBundle'), *sys.path]):
    import server
    import integrations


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
        self.body = {'account': 'lin', 'password': 'H98-' + 'a' * 20}

    def sign_in(self):
        self.handler.login(self.body)
        cookie = SimpleCookie(self.handler.reply.call_args.kwargs['cookie'])['h98_personal']
        self.assertTrue(cookie['httponly'])
        self.assertEqual(cookie['samesite'], 'Strict')
        self.handler.headers['Cookie'] = 'h98_personal=' + cookie.value
        self.assertEqual(self.handler.user(), 'lin')
        return cookie.value

    @patch.object(integrations, 'request', return_value={'access_token': 'local-test'})
    def test_login_checks_live_credentials_even_with_cached_token(self, request):
        token = self.sign_in()
        self.assertEqual(request.call_args.args[1]['username'], 'lin@wallet.test')
        request.side_effect = HTTPError('http://ledger.invalid', 401, 'Denied', {}, None)
        with self.assertRaises(server.Problem) as problem:
            self.handler.login(dict(self.body, password='H98-' + 'b' * 20))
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

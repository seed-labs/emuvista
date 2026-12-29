"""H98's browser login policy and generated per-application configuration."""

import json
from pathlib import Path
import tempfile
import unittest

from emuvista.bundles.IdentityBundle.gateway import apache_configuration
from examples.H98_virtual_company.deployment.staff_access import site


class StaffAccessTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def config(self, name):
        return site(self.root, 'http://id.company.test', name, {
            'redirects': ['http://' + name + '.company.test/sso/callback'],
            'secret': 'test-provider', 'local_secret': 'test-' + name,
        }, 'http://backend.test')

    def test_scoped_issuers_and_cookies(self):
        for name in ('company-portal', 'company-commerce', 'company-projects', 'company-helpdesk'):
            config = self.config(name)
            self.assertIn('OIDCCookie ' + name + '_sso', config)
            self.assertIn('OIDCSessionMaxDuration 28800', config)
            self.assertIn('OIDCSessionInactivityTimeout 1800', config)
            folder = self.root / name
            providers = [json.loads(p.read_text()) for p in folder.glob('*.provider')]
            self.assertEqual({p['issuer'] for p in providers},
                             {'http://id.company.test/realms/' + realm for realm in ('company', name)})
            for provider in providers:
                self.assertNotIn('end_session_endpoint', provider)
            clients = list(folder.glob('*.client'))
            self.assertEqual({json.loads(p.read_text())['client_secret'] for p in clients},
                             {'test-provider', 'test-' + name})
            for path in clients:
                self.assertEqual(path.stat().st_mode & 0o077, 0)

    def test_native_api_paths_are_only_for_native_backends(self):
        self.assertNotIn('apirest.php', self.config('company-portal'))
        self.assertNotIn('apirest.php', self.config('company-commerce'))
        for name in ('company-projects', 'company-helpdesk'):
            config = self.config(name)
            self.assertIn('apirest.php', config)
            self.assertIn("action='/staff/switch'", config)
            self.assertIn("action='/staff/logout'", config)

    def test_other_examples_keep_the_original_provider(self):
        config = apache_configuration({'client_id': 'standalone', 'client_secret': 'test-client',
                                       'discovery_url': 'http://id.company.test/discovery'},
                                      'http://upstream.test', 'http://example.test', 'example')
        self.assertIn('OIDCProviderMetadataURL http://id.company.test/discovery', config)
        self.assertNotIn('/staff/', config)

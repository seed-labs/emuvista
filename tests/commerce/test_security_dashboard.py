"""Verify the files that the audit containers receive, without starting Docker."""

import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
import warnings

import yaml

from emuvista.bundles.AuditBundle import AuditBundle


class SecurityDashboardTest(unittest.TestCase):
    def build(self, **kwargs):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        root = Path(directory.name)
        bundle = AuditBundle(None, state=root / 'state', **kwargs)
        bundle._addresses = {'loki': '10.164.40.21'}
        previous = Path.cwd()
        try:
            os.chdir(root)
            with warnings.catch_warnings():
                # The external compiler opens its generated files in print(...).
                warnings.filterwarnings('ignore', category=ResourceWarning, module='seedemu.containerBundle')
                services, _ = bundle.install()
        finally:
            os.chdir(previous)

        files = {}
        for name, service in yaml.safe_load(services).items():
            self.assertFalse(service.get('ports'))
            folder = root / service['build']
            files[name] = {}
            for line in (folder / 'Dockerfile').read_text().splitlines():
                if line.startswith('COPY ') and not line.startswith('COPY --from='):
                    _, src, target = line.split()
                    files[name][target] = (folder / src).read_text()
        return files['company-audit-alloy']['/etc/alloy/company.alloy'], files['company-audit-grafana']

    def test_existing_audit_streams_without_security(self):
        alloy, grafana = self.build()
        self.assertIn('company_portal', alloy)
        self.assertIn('company_operations', alloy)
        self.assertNotIn('1516', alloy)
        self.assertFalse(any('/dashboards/' in path for path in grafana))

    def test_security_listener_and_dashboard_use_the_existing_loki(self):
        alloy, grafana = self.build(security=True)
        self.assertEqual(alloy.count('protocol = "udp"'), 3)
        self.assertEqual(alloy.count('syslog_format = "rfc3164"'), 3)
        self.assertIn('0.0.0.0:1516', alloy)
        self.assertIn('job = "company_security"', alloy)
        source, = yaml.safe_load(grafana['/etc/grafana/provisioning/datasources/company.yaml'])['datasources']
        self.assertIn(source['url'] + '/loki/api/v1/push', alloy)

        provider, = yaml.safe_load(grafana['/etc/grafana/provisioning/dashboards/company.yaml'])['providers']
        path = provider['options']['path'] + '/security.json'
        self.assertNotIn('/var/lib/grafana', path)
        self.assertIn(path, grafana['/application-start.sh'])
        dashboard = json.loads(grafana[path])
        self.assertEqual(dashboard['uid'], 'company-security')
        self.assertEqual(dashboard['title'], '网络安全概览')
        queries = []
        for panel in dashboard['panels']:
            self.assertEqual(panel['datasource']['uid'], source['uid'])
            for target in panel['targets']:
                self.assertIn('{job="company_security"}', target['expr'])
                queries.append(target['expr'])
        self.assertTrue(any('sum_over_time' in q and 'event="firewall"' in q and 'unwrap packets' in q for q in queries))
        self.assertTrue(any('last_over_time' in q and 'event="vpn"' in q and 'unwrap active' in q for q in queries))
        for event in ('http', 'alert', 'heartbeat'):
            self.assertTrue(any(f'event="{event}"' in q for q in queries), event)

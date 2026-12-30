"""Check the generated public-site policy without a running network."""

import json
import re
import unittest
from unittest.mock import Mock

from examples.H01_mini_internet_with_company.sites import install_sites


def sites(sensor=None):
    nodes = Mock(), Mock()
    install_sites(*nodes, None, '10.164.20.120', security_sensor=sensor)
    for node in nodes:
        files = dict(call.args for call in node.setFile.call_args_list)
        yield files['/etc/nginx/sites-enabled/default']


class WebProtectionTest(unittest.TestCase):
    def test_network_example_can_run_without_security_services(self):
        for config in sites():
            self.assertNotIn('syslog:', config)
            self.assertNotIn('limit_req', config)
            self.assertNotIn('return 405', config)

    def test_both_sites_protect_their_existing_business_routes(self):
        for config in sites('10.164.40.23'):
            self.assertIn('proxy_pass http://10.164.20.120:8090/', config)
            self.assertIn('if ($request_method !~ ^(GET|HEAD|POST)$) { return 405; }', config)
            self.assertIn('client_max_body_size 16k;', config.split('server {')[0])
            self.assertIn('limit_req_zone $binary_remote_addr', config)
            self.assertIn('limit_req_status 429;', config)
            self.assertIn('add_header X-Content-Type-Options nosniff always;', config)

    def test_log_has_only_the_four_sensor_fields_even_on_the_default_host(self):
        for config in sites('10.164.40.23'):
            _, default, app = config.split('server {')
            for server in (default, app):
                self.assertIn('access_log syslog:server=10.164.40.23:1516,tag=company_web company_web;', server)
            self.assertNotIn('forwarded_for', config.lower())
            template = re.search(r"log_format company_web escape=json\s+'([^']+)';", config)[1]
            self.assertEqual(json.loads(template.replace('$status', '429')), {
                'method': '$request_method', 'status': 429, 'client': '$remote_addr', 'rule': '$company_rule',
            })

    def test_policy_distinguishes_upstream_status_from_local_rejection(self):
        for config in sites('10.164.40.23'):
            self.assertIn('map "$server_name:$status:$upstream_status" $company_rule', config)
            rules = re.findall(r'^\s*~(\S+) (\w+);', config, re.M)
            for entry, expected in (('_:404:', 'host'), ('www:405:', 'method'), ('wallet:413:', 'body_size'),
                                    ('www:429:', 'rate'), ('www:429:429', 'pass'), ('www:200:', 'pass')):
                match = next((label for pattern, label in rules if re.search(pattern, entry)), 'pass')
                self.assertEqual(match, expected, entry)

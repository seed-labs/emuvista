"""Test normalization, bounded correlation and the management-only collection path."""

import json
import unittest
from unittest.mock import patch

from examples.H01_mini_internet_with_company import COMPANY_ASN, build_emulator
from examples.H98_virtual_company.security import SENSOR_IP, install_security, sensor
from examples.H98_virtual_company.security.sensor import Sensor, syslog


SOURCES = {'10.164.10.10': 'website', '10.164.10.11': 'wallet', '10.164.2.2': 'edge',
           '10.164.40.254': 'core', '10.164.11.10': 'vpn'}


class SensorTest(unittest.TestCase):
    def setUp(self):
        self.sensor = Sensor(SOURCES, 0)

    def test_probe_paths_do_not_publish_the_management_lan(self):
        emu = build_emulator(wallet='10.164.20.120', multisite=True, security_sensor=SENSOR_IP)
        install_security(emu, '10.164.40.22')
        company = emu.getLayer('Base').getAutonomousSystem(COMPANY_ASN)
        node = company.getHost('security_sensor')
        config = json.loads(node.getFile('/etc/company-sensor.json').get()[1])
        self.assertEqual(config['sources'], SOURCES)
        self.assertEqual(config['listen'], SENSOR_IP)
        for name, expected in [('router0', 2), ('core', 3)]:
            rules = company.getRouter(name).getFile('/etc/company-forwarding.rules').get()[1]
            reporting = [r for r in rules.splitlines() if SENSOR_IP in r or '1516' in r]
            self.assertEqual(len(reporting), expected)
            for rule in reporting:
                self.assertNotIn('ix104', rule)
                self.assertTrue(rule.endswith(f'-d {SENSOR_IP} -p udp --dport 1516 -j ACCEPT'))
        vpn = company.getHost('vpn').getFile('/etc/openvpn/company.conf').get()[1]
        self.assertIn('status /run/company-vpn.status 10\nstatus-version 2', vpn)

    def web(self, now, status=401, rule='pass', client='10.163.0.30', site='10.164.10.10'):
        payload = dict(client=client, status=status, rule=rule, method='GET', cookie='session-value')
        return self.sensor.receive(site, b'<190>Jan  5 01:02:03 web company_web: ' +
                                   json.dumps(payload).encode(), now)

    def test_only_known_sources_and_well_formed_events(self):
        for data in (b'{}', b'not json', b'{"active":-2}', b'{"active":true}', b'{"active":2.5}',
                     b'{"active":1}' + b' ' * 1024):
            self.assertEqual([], self.sensor.receive('10.164.11.10', data, 25))
        self.assertEqual([], self.sensor.receive('10.164.50.10', b'{"active":3}', 0))
        self.assertEqual([], self.web(0, client='invalid'))
        self.assertEqual([], self.web(0, rule='unexpected'))
        self.assertEqual([], self.web(0, status='200'))
        self.assertEqual([], self.web(0, site='10.164.40.254'))

    def test_privacy_and_temporary_peer_id(self):
        row, = self.web(0, 200)
        self.assertEqual(row['source'], 'website')
        self.assertEqual(row['action'], 'allow')
        self.assertEqual(row['client'], self.web(1, 200)[0]['client'])
        packet = syslog(row)
        self.assertNotIn(b'session-value', packet)
        self.assertNotIn(b'10.163.0.30', packet)
        self.assertEqual(row, json.loads(packet.split(b'security: ', 1)[1]))
        self.sensor = Sensor(SOURCES, 0)
        self.assertNotEqual(row['client'], self.web(0, 200)[0]['client'])

    def test_denials_are_scoped_and_alerts_have_a_cooldown(self):
        for second in range(4):
            self.assertEqual(1, len(self.web(second)))
        self.assertEqual(1, len(self.web(4, site='10.164.10.11')))
        self.assertEqual(1, len(self.web(5, client='10.163.0.31')))
        log, alarm = self.web(6, 403)
        self.assertEqual(log['action'], 'allow')
        self.assertEqual(alarm['rule'], 'repeated_access_denials')
        self.assertEqual(1, len(self.web(7)))
        self.assertEqual(1, len(self.web(90)))
        for second in range(91, 96):
            result = self.web(second, 429, 'rate')
        self.assertEqual(result[0]['action'], 'limit')
        self.assertEqual(result[1]['rule'], 'repeated_policy_denials')

    def test_upstream_errors_aggregate_across_clients_and_memory_is_bounded(self):
        for index in range(5):
            events = self.web(index, 502, client=f'10.163.0.{index + 1}')
        self.assertEqual(events[-1]['rule'], 'upstream_errors')
        self.assertNotIn('client', events[-1])
        with patch.object(sensor, 'MAX_CLIENTS', 3):
            for index in range(10):
                self.web(index + 5, client=f'10.163.0.{index + 1}')
            self.assertEqual(len(self.sensor.samples), 3)
        self.sensor.tick(100)
        self.assertFalse(self.sensor.samples)

    def test_firewall_vpn_and_missing_telemetry(self):
        normal, = self.sensor.receive('10.164.2.2', b'{"dropped":0}', 20)
        self.assertEqual(normal['count'], 0)
        log, alarm = self.sensor.receive('10.164.40.254', b'{"dropped":100}', 30)
        self.assertEqual((log['source'], alarm['rule'], alarm['severity']), ('core', 'drop_spike', 'high'))
        heartbeat, missing = self.sensor.tick(90)
        self.assertEqual(heartbeat['event'], 'heartbeat')
        self.assertEqual((missing['source'], missing['rule']), ('vpn', 'telemetry_missing'))
        vpn, = self.sensor.receive('10.164.11.10', b'{"active":2,"name":"private"}', 92)
        self.assertEqual((vpn['count'], vpn['event']), (2, 'vpn'))
        self.assertNotIn('private', str(vpn))
        self.assertEqual([heartbeat], self.sensor.tick(95))

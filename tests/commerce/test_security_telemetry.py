"""Offline checks for the company firewall and VPN probes."""

from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from examples.H98_virtual_company.security import telemetry


class SecurityTelemetryTest(unittest.TestCase):
    def test_read_only_chain_counters(self):
        with patch.object(telemetry.subprocess, 'run') as run:
            run.return_value.stdout = """Chain FORWARD (policy DROP 10037 packets, 632333 bytes)
    pkts      bytes target  prot opt in     out   source       destination
       3      12345 DROP    all  --  office *     !10.0.0.0/8  0.0.0.0/0
     104      45321 ACCEPT  all  --  *      *     0.0.0.0/0    0.0.0.0/0
      12       1301 DROP    all  --  *      *     0.0.0.0/0    0.0.0.0/0  ctstate INVALID
"""
            self.assertEqual(telemetry.drop_counters(), [10037, 3, 12])
            self.assertEqual(run.call_args.args[0], ['iptables', '-w', '2', '-nvx', '-L', 'FORWARD'])
            run.return_value.stdout = 'Chain FORWARD (policy ACCEPT 0 packets, 0 bytes)'
            with self.assertRaises(ValueError):
                telemetry.drop_counters()

    def test_counter_reset_and_initial_baseline(self):
        self.assertEqual(telemetry.dropped_since(None, [21, 5]), 0)
        self.assertEqual(telemetry.dropped_since([21, 5], [21, 5]), 0)
        self.assertEqual(telemetry.dropped_since([21, 5], [24, 2]), 5)
        self.assertEqual(telemetry.dropped_since([21, 5], [0, 0]), 0)
        self.assertEqual(telemetry.dropped_since([21, 5], [21, 4, 1]), 0)

    def test_only_complete_vpn_snapshots_are_counted(self):
        with TemporaryDirectory() as folder:
            status = Path(folder) / 'status'
            with self.assertRaises(FileNotFoundError):
                telemetry.active_sessions(status)
            header = 'TITLE,OpenVPN\nHEADER,CLIENT_LIST,Common Name,Real Address\n'
            clients = 'CLIENT_LIST,one,192.0.2.1\nCLIENT_LIST,two,192.0.2.2\n'
            status.write_text(header + clients)
            with self.assertRaises(ValueError):
                telemetry.active_sessions(status)
            status.write_text(header + clients + 'ROUTING_TABLE,192.0.2.1,one\nEND\n')
            self.assertEqual(telemetry.active_sessions(status), 2)
            with patch.object(telemetry.time, 'time', return_value=status.stat().st_mtime + 60):
                with self.assertRaises(ValueError):
                    telemetry.active_sessions(status)
            status.write_text(header + 'END\n')
            self.assertEqual(telemetry.active_sessions(status), 0)

    def samples(self, role, readings, sends=None):
        probe = 'active_sessions' if role == 'vpn' else 'drop_counters'
        delays = [None] * (len(readings) - 1) + [StopIteration]
        with patch.object(telemetry, probe, side_effect=readings), \
                patch.object(telemetry.socket, 'socket') as udp, \
                patch.object(telemetry.time, 'monotonic', return_value=0), \
                patch.object(telemetry.time, 'sleep', side_effect=delays) as sleep, \
                redirect_stdout(StringIO()) as logs:
            send = udp.return_value.__enter__.return_value.sendto
            send.side_effect = sends
            with self.assertRaises(StopIteration):
                telemetry.run(role, '10.164.40.23')
            self.assertEqual([c.args[0] for c in sleep.call_args_list], [15] * len(readings))
            self.assertNotIn('sensitive', logs.getvalue())
            for call in send.call_args_list:
                self.assertEqual(call.args[1], ('10.164.40.23', 1516))
            return [json.loads(c.args[0]) for c in send.call_args_list]

    def test_transient_errors_keep_last_sent_baseline_and_omit_sensitive_fields(self):
        for role in ('edge', 'core'):
            samples = self.samples(role, [[5], [5], [8], TimeoutError('sensitive'), [9]],
                                   [None, None, OSError('sensitive'), None])
            self.assertEqual(samples, [{'dropped': n} for n in [0, 0, 3, 4]])
        samples = self.samples('vpn', [FileNotFoundError('sensitive'), 2, ValueError('sensitive'), 0])
        self.assertEqual(samples, [{'active': 2}, {'active': 0}])

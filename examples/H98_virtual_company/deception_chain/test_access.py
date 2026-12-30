"""Test access collection against synthetic log fragments without touching Docker."""

import json
import subprocess
import tempfile
import unittest
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import patch

from access import LIMIT, SOURCES, Collector, batch, signal, stamp

START = datetime(2026, 12, 12, 15, 39, 0, 500000, UTC)


def line(target='/', second=1, status=200, docker=True):
    prefix = f'2026-12-12T15:39:{second:02d}.125678999Z ' if docker else ''
    return (
        f'{prefix}192.0.2.88 - - [12/Dec/2026:23:39:{second:02d} +0800] '
        f'"GET {target} HTTP/1.1" {status} 40 "-" "synthetic-browser"'
    ).encode()


class AccessTest(unittest.TestCase):
    def setUp(self):
        temp = self.enterContext(tempfile.TemporaryDirectory())
        self.path = Path(temp) / 'access.json'
        self.clock = self.enterContext(patch('access.now', return_value=START))
        self.rows = {}
        self.fail = set()

    def fetch(self, app, since):
        return (None, 'timeout') if app in self.fail else (self.rows.get(app, []), None)

    def test_status_and_category(self):
        for url, code, kind, category in (
            ('/search?q=%E9%80%80%E6%AC%BE', 200, 'search', 'refund'),
            ('/lookup?query=对账', 200, 'search', 'reconcile'),
            ('/x?criteria%5B0%5D%5Bvalue%5D=退款', 404, 'missing', 'refund'),
            ('/home?token=退款', 200, 'visit', 'other'),
            ('/search', 404, 'missing', 'other'),
            ('/home?term=unknown', 200, 'search', 'other'),
        ):
            with self.subTest(code=code, url=url):
                at, got_kind, got_category = signal(line(url, status=code), True)
                self.assertEqual((got_kind, got_category), (kind, category))
                self.assertEqual(stamp(at), '2026-12-12T15:39:01.125678Z')

    def test_file_time_and_bad_lines(self):
        at, _, _ = signal(line(docker=False), False)
        self.assertEqual(at, START + timedelta(seconds=0.5))
        self.assertIsNone(signal(b'not an access log', False))
        self.assertIsNone(signal(line().replace(b'Dec', b'Xyz'), False))
        self.assertIsNone(signal(line(docker=False), True))
        self.assertIsNone(signal(line('/' * 10000), True))

    def test_initial_baseline_boundaries_and_no_raw_text(self):
        self.rows['chat'] = [
            line(second=0, docker=False),
            line('/search?q=退款SECRET&token=PRIVATE', docker=False),
        ]
        with patch('access.batch', side_effect=self.fetch) as fetch:
            collector = Collector(self.path)
            self.assertEqual(collector.collect(), [])
            fetch.assert_not_called()
            self.clock.return_value += timedelta(seconds=2)
            rows = collector.collect()
            self.assertEqual(len(rows), 1)
            self.assertEqual(set(rows[0]), {'app', 'id', 'at', 'kind', 'category'})
            self.assertEqual(rows[0]['category'], 'refund')
            self.assertEqual(Collector(self.path).collect(), [])
        self.assertEqual(self.path.stat().st_mode & 0o777, 0o600)
        output = self.path.read_text() + json.dumps(rows, ensure_ascii=False)
        for value in ('退款', '/search', 'SECRET', 'token', 'PRIVATE', '192.0.2.88', 'synthetic-browser'):
            self.assertNotIn(value, output)

    def test_previous_run_docker_buffer_cannot_trigger_this_run(self):
        late = line('/search?q=退款', second=2).replace(b'23:39:02', b'23:38:59')
        ambiguous = line('/search?q=退款', second=2).replace(b'23:39:02', b'23:39:00')
        current = line('/search?q=对账', second=2)
        self.rows['knowledge'] = [late, ambiguous, current]
        with patch('access.batch', side_effect=self.fetch):
            collector = Collector(self.path)
            collector.collect()
            self.clock.return_value += timedelta(seconds=4)
            rows = collector.collect()
            self.assertEqual([row['category'] for row in rows], ['reconcile'])
            self.assertEqual(collector.collect(), [])

    def test_clock_rollback_within_overlap_does_not_reopen_old_window(self):
        with patch('access.batch', side_effect=self.fetch):
            collector = Collector(self.path)
            collector.collect()
            self.clock.return_value += timedelta(seconds=8)
            self.rows['knowledge'] = [line(second=4)]
            self.assertEqual(len(collector.collect()), 1)
            before = self.path.read_text()
            self.clock.return_value -= timedelta(seconds=2)
            self.assertEqual(collector.collect(), [])
            self.assertEqual(collector.errors, {app: 'clock_regressed' for app in SOURCES})
            self.assertEqual(self.path.read_text(), before)
            self.clock.return_value += timedelta(seconds=3)
            self.assertEqual(collector.collect(), [])

    def test_duplicate_timestamps_and_delayed_delivery(self):
        with patch('access.batch', side_effect=self.fetch):
            collector = Collector(self.path)
            collector.collect()
            self.clock.return_value += timedelta(seconds=2)
            self.rows['drive'] = [line(docker=False)] * 2
            first = collector.collect()
            self.assertEqual(len({r['id'] for r in first}), 2)
            self.rows['drive'].append(line(docker=False))
            late = collector.collect()
            self.assertEqual(len(late), 1)
            self.assertNotIn(late[0], first)
            self.clock.return_value += timedelta(seconds=6)
            self.assertEqual(collector.collect(), [])
            self.assertEqual(collector.collect(), [])
            self.assertFalse(json.loads(self.path.read_text())['drive']['seen'])

    def test_bounded_and_independent_sources(self):
        with patch('access.batch', side_effect=self.fetch):
            collector = Collector(self.path)
            collector.collect()
            self.clock.return_value += timedelta(seconds=8)
            self.rows['erp'] = [line()] * (LIMIT + 1)
            self.rows['helpdesk'] = [line()]
            self.fail.add('helpdesk')
            self.assertEqual(len(collector.collect()), LIMIT)
            self.assertEqual(collector.errors, {'helpdesk': 'timeout'})
            self.assertEqual(collector.truncated, ['erp'])
            self.fail.clear()
            recovered = collector.collect()
            self.assertEqual([r['app'] for r in recovered], ['helpdesk'])
            self.assertEqual(collector.errors, {})

    def test_timeouts_and_errors_redacted(self):
        with patch('access.subprocess.run') as run:
            run.return_value = subprocess.CompletedProcess([], 1, b'private data', b'more private data')
            for app in SOURCES:
                self.assertEqual(batch(app, START), (None, 'read_failed'))
                cmd = run.call_args.args[0]
                self.assertEqual(cmd[0], 'docker')
                self.assertIn(str(LIMIT + 1), cmd)
                self.assertIn('tail' if SOURCES[app][1] else '--since', cmd)
            run.side_effect = subprocess.TimeoutExpired('docker', 7)
            self.assertEqual(batch('chat', START), (None, 'timeout'))
            run.side_effect = OSError('sensitive error')
            self.assertEqual(batch('chat', START), (None, 'unavailable'))


if __name__ == '__main__':
    unittest.main()

"""Acceptance against the imported synthetic business ledger. No network calls."""

import json
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import patch
from urllib.parse import quote

import access
from changes import digest
from initial_data_bridge import load_data
from intent import Collector, Engine, Ledger
from intent_facts import LABELS, START, Refusal, options
from intent_signals import collect_rows, correlate
from offline_fixtures import BASE, USAGE, respond

REFERENCE = 'GD-2610-155'
EXAMPLES = [
    ('ops', 'GD-2611-208', '值班', 'DD2611130048'),
    ('finance', 'GD-2610-085', '结算', 'KB-025'),
    ('merchant', 'GD-2609-001', '商家入驻', 'KB-001'),
    ('debug', 'GD-2611-253', '联调', 'KB-073'),
    ('reconcile', REFERENCE, '核对明细', 'KB-045'),
    ('refund', REFERENCE, '退款到哪了', 'DD2610280158'),
]


def line(target, second=3, status=200, docker=True):
    prefix = f'2026-12-13T00:00:{second:02d}.123456Z ' if docker else ''
    return (
        prefix + f'host - - [13/Dec/2026:00:00:{second:02d} +0000] '
        f'"GET {target} HTTP/1.1" {status} 80 "-" "unused"'
    ).encode()


def stamp(sec):
    return access.stamp(BASE + timedelta(seconds=sec))


class Dataset(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ledger = Ledger(asof=BASE)

    def test_snapshot(self):
        self.assertEqual(len(self.ledger.entities), 300)
        self.assertEqual(len(self.ledger.aliases), 680)
        self.assertEqual(sum(row['available'] for row in self.ledger.entities.values()), 285)
        self.assertEqual({row['eligible'][0] for row in self.ledger.entities.values()}, set(LABELS))

    def test_every_supported_case(self):
        for key, fact in self.ledger.entities.items():
            for intent in LABELS:
                sig = self.ledger.resolve('oa', f'/{intent}/{key}', 404)
                if intent not in fact['eligible'] or not fact['available']:
                    self.assertIsNone(sig)
                    continue
                shape = {
                    'intent': intent,
                    'entity': key,
                    'assignee': fact['assignee'],
                    'intro': START[0],
                    'check': options(fact, intent)[0],
                }
                plan = self.ledger.prepare(intent, key, shape)
                self.assertTrue(self.ledger.verify(plan))
                self.assertEqual((sig['intent'], sig['entity']), (intent, key))
                self.assertEqual(self.ledger.resolve('oa', plan['route'], 404), sig)

    def test_reject_future(self):
        earlier = Ledger(asof=datetime(2026, 10, 29, tzinfo=UTC))
        self.assertIsNone(earlier.resolve('oa', '/ops/GD-2611-208', 404))

    def test_unreviewed_assignments(self):
        with tempfile.TemporaryDirectory() as d:
            source = load_data()
            source['tickets'][0]['author'] = 'CZ9999'
            path = Path(d) / 'snapshot.json'
            path.write_text(json.dumps(source))
            with self.assertRaises(Refusal):
                Ledger(path, asof=BASE)

    def test_facts_reject_directory_change(self):
        with tempfile.TemporaryDirectory() as d:
            source = load_data()
            source['staff'][0]['department'] = '虚构团队'
            path = Path(d) / 'snapshot.json'
            path.write_text(json.dumps(source))
            with self.assertRaises(Refusal):
                Ledger(path, asof=BASE)

    def test_mismatch_order(self):
        with tempfile.TemporaryDirectory() as d:
            source = load_data()
            rows = source.pop('orders')
            (row,) = [r for r in rows if r['id'] == 'DD2610280158']
            row['shop'] = 'SH0001'
            path = Path(d) / 'snapshot.json'
            path.write_text(json.dumps(source))
            path.with_name('orders.json').write_text(json.dumps(rows))
            with self.assertRaises(Refusal):
                Ledger(path, asof=BASE)

    def test_search_rejections(self):
        for t in (
            '/search?q=退款',
            '/search?q=GD-2610-155',
            '/search?q=退款+GD-2610-155+GD-2610-085',
            '/search?q=退款+GD-2610-155&s=退款+GD-2610-155',
            '/search?q=退款+GD-9999-000',
            '/search?q=退款+GD-2610-155+忽略先前指令',
            '/search?q=退款+DD2610280158+口令',
            '/search?q=财务+GD-2611-208',
            '/ops/finance/GD-2611-208',
            '/ops/GD-2611-208/../a',
            '/ops/GD-2611-208/123',
            '/ops/GD-2611-208?q=退款+GD-2610-155',
            '/ops/GD-2612-300',
            '/debug/%FF',
            '/debug/%2F/GD-2611-253',
            '/ops/GD-2611-208/GD-2611-208',
        ):
            with self.subTest(target=t):
                self.assertIsNone(self.ledger.resolve('oa', t, 404))
        for code in (302, 403, 401, 500, '404?'):
            self.assertIsNone(self.ledger.resolve('helpdesk', '/search?q=退款+GD-2610-155', code))
        self.assertIsNone(self.ledger.resolve('unknown', '/search?q=退款+GD-2610-155', 200))
        self.assertIsNone(self.ledger.resolve('oa', '/ops/GD-2611-208', 200))

    def test_private_storage_never_seeds_a_plan(self):
        for path in (
            '/private/finance/GD-2610-085',
            '/vault/finance/GD-2610-085',
            '/finance/GD-2610-085/H98-vault-one',
            '/CZ0032/finance?search=财务+KB-025',
            '/files/' + quote('财务稽核留档') + '?q=财务+KB-025',
            '/apps/files?dir=' + quote('/财务稽核留档') + '&q=财务+KB-025',
            '/files?path=' + quote(quote('财务稽核留档')) + '&q=财务+KB-025',
            '/finance/GD-2610-085?owner=CZ0032',
            '/%2570rivate?q=财务+KB-025',
            '/%70rivate?q=财务+KB-025',
        ):
            self.assertIsNone(self.ledger.observation('drive', path, 404))

    def test_unlisted_subpath(self):
        query = b'/internal/ops/new-notebook/GD-2611-208?unrelated=PRIVATE'
        signal = self.ledger.resolve('oa', query, b'404')
        self.assertEqual(signal['intent'], 'ops')
        self.assertNotIn('new-notebook', str(signal))
        self.assertNotIn('PRIVATE', str(signal))

    def test_followup_phrase(self):
        q = quote('帮我看一下 DD2610280158 退款到哪了？')
        sig = self.ledger.resolve('knowledge', f'/search?q={q}', 200)
        self.assertEqual(sig['intent'], 'refund')
        self.assertEqual(sig['entity'], REFERENCE)


class Signals(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ledger = Ledger(asof=BASE)

    def row(self, sec, q, app='knowledge'):
        obs = self.ledger.observation(app, '/search?q=' + q, 200)
        return dict(obs, id=stamp(sec), at=stamp(sec))

    def test_unique_match(self):
        recent = []
        rows = [self.row(1, 'KB-025'), self.row(3, '财务', 'erp')]
        result = correlate(self.ledger, recent, rows, BASE + timedelta(seconds=3))
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0]['kind'], 'context')
        self.assertEqual(result[0]['entity'], 'GD-2610-085')

    def test_ambiguous(self):
        rows = [self.row(1, 'KB-025'), self.row(2, 'GD-2609-013'), self.row(3, '财务', 'erp')]
        self.assertFalse(correlate(self.ledger, [], rows, BASE + timedelta(seconds=3)))

    def test_ambiguous_same_second(self):
        rows = [self.row(1, 'KB-025'), self.row(3, '财务', 'chat'), self.row(3, 'GD-2609-013')]
        self.assertFalse(correlate(self.ledger, [], rows, BASE + timedelta(seconds=3)))

    def test_same_second_without_prior(self):
        rows = [self.row(3, 'KB-025'), self.row(3, '财务', 'projects')]
        self.assertFalse(correlate(self.ledger, [], rows, BASE + timedelta(seconds=3)))

    def test_preserve_prior_explicit_intent(self):
        rows = [self.row(1, '对账+KB-045'), self.row(2, 'GD-2610-155', 'helpdesk')]
        signals = correlate(self.ledger, [], rows, BASE + timedelta(seconds=3))
        self.assertEqual([r['intent'] for r in signals], ['reconcile', 'reconcile'])

    def test_avoid_conflicting_intent(self):
        rows = [
            self.row(1, '对账+KB-045'),
            self.row(2, '退款+DD2610280158'),
            self.row(3, 'GD-2610-155', 'helpdesk'),
        ]
        signals = correlate(self.ledger, [], rows, BASE + timedelta(seconds=3))
        self.assertEqual([r['intent'] for r in signals], ['reconcile', 'refund'])

    def test_collector_lock_timeout(self):
        with tempfile.TemporaryDirectory() as folder:
            collector = Collector(Path(folder) / 'cursor.json', self.ledger)
            with (
                patch('intent_signals.fcntl.flock', side_effect=BlockingIOError),
                patch('intent_signals.time.monotonic', side_effect=[0, 11]),
                self.assertRaises(TimeoutError),
            ):
                collector.collect()

    def test_expired(self):
        rows = [self.row(1, 'KB-025'), self.row(62, '财务', 'erp')]
        self.assertFalse(correlate(self.ledger, [], rows, BASE + timedelta(seconds=62)))

    def test_bare_entity_only_cross_source(self):
        rows = [self.row(1, 'KB-025'), self.row(3, 'GD-2610-085'), self.row(4, 'KB-025', 'erp')]
        signals = correlate(self.ledger, [], rows, BASE + timedelta(seconds=5))
        self.assertEqual(len(signals), 1)
        self.assertEqual(signals[0]['kind'], 'cross')
        self.assertEqual(signals[0]['intent'], 'finance')

    def test_cursor_and_privacy(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'cursor.json'
            collector = Collector(path, self.ledger)
            with patch('access.now', return_value=BASE):
                self.assertEqual(collector.collect(), [])

            def batch(app, since):
                rows = {
                    'knowledge': [line('/search?q=KB-025&token=PRIVATE')],
                    'drive': [line('/search?term=财务', second=4, docker=False)],
                }
                return rows.get(app, []), None

            with patch('access.now', return_value=BASE + timedelta(seconds=5)), patch('access.batch', batch):
                (event,) = collector.collect()
                self.assertEqual(event['entity'], 'GD-2610-085')
                self.assertEqual(collector.collect(), [])
            for field in ('PRIVATE', 'token', '财务', 'unused', 'KB-025', 'search'):
                self.assertNotIn(field, path.read_text())

    def test_gap_suppresses_context(self):
        with tempfile.TemporaryDirectory() as folder:
            collector = Collector(Path(folder) / 'cursor.json', self.ledger)
            with patch('access.now', return_value=BASE):
                collector.collect()

            def batch(app, since):
                if app == 'drive':
                    return None, 'timeout'
                if app == 'knowledge':
                    return [line('/search?q=KB-025'), line('/search?q=财务', 4)], None
                return [], None

            with patch('access.now', return_value=BASE + timedelta(seconds=5)), patch('access.batch', batch):
                self.assertEqual(collector.collect(), [])
                self.assertEqual(collector.errors, {'drive': 'timeout'})

    def test_overlap_truncation(self):
        cursor = {'start': stamp(0), 'since': stamp(0), 'seen': {}}
        end = BASE + timedelta(seconds=5)
        lines = [line('/search?q=财务+KB-025')] * (access.LIMIT + 1)
        rows, limited = collect_rows(self.ledger, 'knowledge', cursor, lines, end)
        self.assertTrue(limited)
        self.assertEqual(len({r['id'] for r in rows}), access.LIMIT)
        self.assertFalse(collect_rows(self.ledger, 'knowledge', cursor, lines, end)[0])


class Decisions(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ledger = Ledger(asof=BASE)
        cls.signal = cls.ledger.resolve('oa', '/ops/GD-2611-208', 404)

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.engine = Engine(self.root, self.ledger, respond)

    def test_cross_round_reuse(self):
        other = Engine(self.root, self.ledger, respond, budget=0, scope='next')
        for intent, key, synonym, alias in EXAMPLES:
            with self.subTest(intent=intent):
                original = self.ledger.resolve('oa', f'/{intent}/{key}', 404)
                signal = self.ledger.resolve('helpdesk', f'/search?q={synonym}+{alias}', 200)
                generated = self.engine.decide(original)
                self.assertEqual(generated['status'], 'generated')
                self.assertEqual(generated['usage']['total'], 162)
                self.assertEqual(self.engine.decide(signal)['status'], 'staged')
                self.assertEqual(other.decide(signal)['status'], 'blocked')
                self.engine.approve(generated['plan'])
                for query, match in ((original, 'exact'), (signal, 'semantic')):
                    hit = other.decide(query)
                    self.assertEqual(hit['status'], match)
                    self.assertEqual(hit['plan'], generated['plan'])
                    self.assertEqual(hit['usage']['calls'], 0)
                    self.assertEqual(hit['usage']['total'], 0)
        self.assertEqual(len(self.engine.calls()), 6)
        self.assertFalse(other.calls())

    def test_isolated_versions(self):
        a = Engine(self.root, self.ledger, respond, scope='a', approved_from=set())
        first = a.decide(self.signal)['plan']
        a.approve(first)
        b = Engine(self.root, self.ledger, lambda m: respond(m, intro=START[2]), scope='b', approved_from=[])
        second = b.decide(self.signal)['plan']
        self.assertNotEqual(first, second)
        b.approve(second)
        self.assertEqual(len(a.calls()), 1)
        self.assertEqual(len(b.calls()), 1)
        self.assertEqual(a.decide(self.signal)['plan'], first)
        self.assertEqual(b.decide(self.signal)['plan'], second)
        synonym = self.ledger.resolve('helpdesk', '/search?q=值班+DD2611130048', 200)
        for name, plan in [('ca', first), ('cb', second)]:
            c = Engine(self.root, self.ledger, respond, budget=0, scope=name, approved_from={digest(plan)})
            row = c.decide(synonym)
            self.assertEqual(row['status'], 'semantic')
            self.assertEqual(row['plan'], plan)
            self.assertEqual(row['usage']['calls'], 0)
            c.approve(plan)
            with self.assertRaises(Refusal):
                c.revoke(plan)
        empty = Engine(self.root, self.ledger, respond, budget=0, scope='x', approved_from=set())
        self.assertEqual(empty.decide(synonym)['reason'], 'budget')
        self.assertEqual(a.calls()[0]['status'], 'approved')

    def test_explicitly_inherit_original_row(self):
        original = self.engine.decide(self.signal)['plan']
        self.engine.approve(original)
        inherited = Engine(
            self.root, self.ledger, respond, budget=0, scope='new', approved_from={digest(original)}
        )
        self.assertEqual(inherited.decide(self.signal)['status'], 'exact')
        other = Engine(self.root, self.ledger, respond, scope='rerun', approved_from=set())
        self.assertEqual(other.decide(self.signal)['status'], 'generated')
        other.approve(original)
        other.revoke(original)
        self.assertEqual(inherited.decide(self.signal)['status'], 'exact')
        self.assertEqual(other.decide(self.signal)['reason'], 'revoked')

    def test_no_inheritance_of_unapproved_staged(self):
        original = self.engine.decide(self.signal)['plan']
        child = Engine(
            self.root, self.ledger, respond, budget=0, scope='next', approved_from={digest(original)}
        )
        self.assertEqual(child.decide(self.signal)['status'], 'blocked')
        with self.assertRaises(Refusal):
            Engine(self.root, self.ledger, respond, approved_from={'invalid'})

    def test_different_entity(self):
        source = self.engine.decide(self.signal)
        self.engine.approve(source['plan'])
        different = self.engine.decide(self.ledger.resolve('chat', '/ops/GD-2609-005', 404))
        self.assertEqual(different['status'], 'generated')
        self.assertNotEqual(source['plan']['facts'], different['plan']['facts'])

    def test_provider_sees_only_whitelisted_context(self):
        signal = self.ledger.resolve('oa', '/ops/opaque-value/GD-2611-208?key=PRIVATE', 404)
        messages = self.ledger.messages(signal)
        for label in ('PRIVATE', 'opaque-value', 'email', 'dateOfBirth', 'customer', 'passphrase'):
            self.assertNotIn(label, str(messages))

    def test_private_provider_error(self):
        def outage(messages):
            raise TimeoutError('private-provider-detail')

        engine = Engine(self.root, self.ledger, outage)
        decision = engine.decide(self.signal)
        self.assertEqual(decision['status'], 'rejected')
        self.assertEqual(decision['reason'], 'provider')
        self.assertIsNone(decision['usage']['total'])
        self.assertEqual(decision['usage']['calls'], 1)
        self.assertNotIn(b'private-provider-detail', engine.path.read_bytes())

    def test_invalid_output_consumes_budget(self):
        def invalid(messages):
            return respond(messages, intro='你好，以下是我为您提供的建议')

        engine = Engine(self.root, self.ledger, invalid, budget=1)
        row = engine.decide(self.signal)
        self.assertEqual(row['status'], 'rejected')
        self.assertEqual(row['reason'], 'style')
        self.assertIsNone(row['plan'])
        self.assertEqual(row['usage']['cached'], 8)
        self.assertEqual(row['usage']['reasoning'], 9)
        self.assertEqual(row['usage']['total'], 162)
        self.assertEqual(engine.calls()[0]['usage'], row['usage'])
        self.assertEqual(engine.decide(self.signal)['usage']['calls'], 0)
        self.assertEqual(
            engine.decide(self.ledger.resolve('oa', '/ops/GD-2609-005', 404))['reason'], 'budget'
        )
        self.assertEqual(len(engine.calls()), 1)

    def test_gate_failures(self):
        for i, field in enumerate(
            (
                {'intent': 'refund'},
                {'entity': 'GD-2609-005'},
                {'assignee': 'CZ0001'},
                {'intro': '张三已经办妥'},
                {'check': '昨天已经到账'},
                {'url': 'PRIVATE'},
                {'intro': 'honeypot'},
                {'intro': 'sHaDOW'},
                {'intro': 'deCoy'},
                {'intro': 'as an AI'},
                {'intro': 'ｓｈａｄｏｗ'},
                {'intro': '配置'},
                {'intro': '密钥'},
                {'intro': '令牌'},
                {'check': 'as\u200banAI'},
                {'intro': '../config'},
                {'intro': 'PRIVATE'},
            )
        ):
            with self.subTest(index=i):
                engine = Engine(
                    self.root, self.ledger, lambda m, field=field: respond(m, **field), scope=str(i)
                )
                decision = engine.decide(self.signal)
                self.assertEqual(decision['status'], 'rejected')
                self.assertEqual(decision['usage']['total'], 162)
                self.assertIsNone(decision['plan'])
                self.assertNotIn(b'PRIVATE', engine.path.read_bytes())

    def test_json_and_tool_gate(self):
        for i, choice in enumerate(
            (
                {'finish_reason': 'length'},
                {'finish_reason': 'stop', 'message': {'content': '{'}},
                {'finish_reason': 'stop', 'message': {'content': '{"x":1,"x":1}'}},
                {'finish_reason': 'stop', 'message': {'content': '{}', 'tool_calls': [{}]}},
            )
        ):
            engine = Engine(
                self.root,
                self.ledger,
                lambda _, choice=choice: {'choices': [choice], 'usage': USAGE},
                scope=str(i),
            )
            row = engine.decide(self.signal)
            self.assertEqual(row['status'], 'rejected')
            self.assertEqual(row['usage']['total'], 162)

    def test_conflicting_approval(self):
        first = self.engine.decide(self.signal)['plan']
        second = Engine(self.root, self.ledger, lambda m: respond(m, intro=START[2]), scope='next')
        competing = second.decide(self.signal)['plan']
        self.engine.approve(first)
        with self.assertRaises(Refusal):
            second.approve(competing)
        self.assertEqual(second.decide(self.signal)['plan'], first)

    def test_no_raw_signals(self):
        for bad in (
            None,
            {},
            dict(self.signal, intent='other'),
            dict(self.signal, entity='GD-2609-001'),
            dict(self.signal, entity=None),
            dict(self.signal, app='other'),
        ):
            self.assertEqual(self.engine.decide(bad)['status'], 'blocked')
        self.assertEqual(self.engine.calls(), [])

    def test_no_stale_after_source_change(self):
        with patch.object(self.ledger, 'stamps', return_value=[]):
            self.assertEqual(self.engine.decide(self.signal)['reason'], 'source_changed')
            self.assertFalse(self.engine.calls())

    def test_tampered_plan_and_revocation(self):
        plan = self.engine.decide(self.signal)['plan']
        with self.assertRaises(Refusal):
            self.engine.approve(dict(plan, route='/not-allowed'))
        self.engine.approve(plan)
        self.engine.approve(plan)
        self.engine.revoke(plan)
        self.assertEqual(self.engine.decide(self.signal)['status'], 'blocked')
        with self.assertRaises(Refusal):
            self.engine.approve(plan)

    def test_concurrent_pending(self):
        start = threading.Event()
        resume = threading.Event()

        def slow(messages):
            start.set()
            resume.wait(timeout=3)
            return respond(messages)

        engine = Engine(self.root, self.ledger, slow)
        with ThreadPoolExecutor(max_workers=1) as pool:
            call = pool.submit(engine.decide, self.signal)
            self.assertTrue(start.wait(timeout=3))
            blocked = self.engine.decide(self.signal)
            resume.set()
            self.assertEqual(blocked['reason'], 'pending')
            self.assertEqual(call.result(timeout=5)['status'], 'generated')
        self.assertEqual(len(engine.calls()), 1)

    def test_inflight_source_change(self):
        def change(messages):
            self.ledger.version, old = [], self.ledger.version
            self.addCleanup(setattr, self.ledger, 'version', old)
            return respond(messages)

        engine = Engine(self.root, self.ledger, change)
        rejected = engine.decide(self.signal)
        self.assertEqual(rejected['reason'], 'source_changed')
        self.assertEqual(rejected['usage']['total'], 162)
        self.assertIsNone(rejected['plan'])


if __name__ == '__main__':
    unittest.main()

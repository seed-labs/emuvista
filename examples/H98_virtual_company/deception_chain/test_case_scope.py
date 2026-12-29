"""Scope checks for the collector and the listener. No live reads or publications."""

import json
import unittest
from datetime import timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from urllib.parse import quote

import experiment
from access import advance, stamp
from test_access import START, line


class ScopeTest(unittest.TestCase):
    def collect(self, query, code=200):
        cursor = {'start': stamp(START), 'since': stamp(START), 'seen': {}}
        (event,) = advance(
            'knowledge',
            cursor,
            [line('/search?' + query, status=code)],
            START + timedelta(seconds=3),
            case_required=True,
        )[0]
        frozen = json.dumps([event, cursor])
        for private in ['DD2610', 'GD-', '%E', '/search', '192.0.2.']:
            self.assertNotIn(private, frozen)
        return event

    def test_exact_both_directions(self):
        for q in ['退款 DD2610280158', 'GD-2610-155 退款']:
            self.assertEqual(self.collect('term=' + quote(q))['category'], 'refund')
        self.assertEqual(self.collect('q=' + quote('对账 GD-2610-155'), 404)['category'], 'reconcile')

    def test_private_directory_cannot_seed_legacy_reuse(self):
        query = 'dir=' + quote('/财务稽核留档') + '&q=' + quote('退款 GD-2610-155')
        self.assertEqual(self.collect(query, 404)['category'], 'unbound')

    def test_ambiguous_and_redirect_do_not_expand(self):
        good = 'q=' + quote('退款 DD2610280158')
        for q in ['退款', 'DD2610280157 退款', '退款 GD-2610-155 和其他', '退款 GD-2610-155 对账']:
            self.assertEqual(self.collect('q=' + quote(q))['category'], 'unbound')
        for q, code in [(good, 302), (good, 401), (good + '&' + good, 200), (good + '&term=', 200)]:
            self.assertEqual(self.collect(q, code)['category'], 'unbound')

    def test_worker_only_receives_scoped_event(self):
        with (
            TemporaryDirectory() as folder,
            patch.object(experiment, 'Collector') as source,
            patch.object(experiment, 'RUNS', Path(folder)),
            patch.object(experiment, 'save'),
            patch.object(experiment, 'available', return_value=True),
            patch.object(experiment, 'events', return_value=[]),
            patch.object(experiment, 'expand') as expand,
        ):
            run = {
                'run': 'scope',
                'ready': True,
                'created': START.isoformat(),
                'seen': [],
                'errors': {},
                'new': [],
                'calls': [],
            }
            source.return_value.errors = {}
            source.return_value.truncated = []
            rows = [
                self.collect('term=' + quote('退款')),
                self.collect('q=' + quote('对账 GD-2610-155')),
            ]
            source.return_value.collect.return_value = rows
            result = experiment.tick(run)
            self.assertTrue(source.call_args.kwargs['case_required'])
            self.assertEqual(result['totals']['knowledge/unbound'], 1)
            self.assertEqual(result['categories'], ['reconcile'])
            self.assertEqual(set(expand.call_args.args[2]), {'app', 'kind', 'at', 'id'})

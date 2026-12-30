"""Snapshot integrity, legacy compatibility and drift rejection without live services."""

import json
import os
import unittest
from copy import deepcopy
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from initial_data_bridge import INITIAL_DATA, TABLES, inputs, load_data
from intent import Ledger
from intent_facts import Refusal
from intent_source import catalog
from scenario import SOURCE, context


class Snapshot(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = load_data(INITIAL_DATA)

    def setUp(self):
        self.temp = Path(self.enterContext(TemporaryDirectory()))
        self.legacy = self.temp / 'history.json'
        self.enterContext(patch.dict(os.environ, {'H98_LEGACY_DATA': str(self.legacy)}))

    def test_legacy_environment_uses_verified_orders_when_absent(self):
        subset = {k: v for k, v in self.data.items() if k != 'orders'}
        self.legacy.write_text(json.dumps(subset, ensure_ascii=False))
        self.assertEqual(load_data(), self.data)
        ledger = Ledger()
        self.assertEqual(ledger.aliases['DD2610280158'], SOURCE)
        self.assertEqual(catalog()[SOURCE]['key'], 'KB-045')
        ticket = next(row for row in subset['tickets'] if row['key'] == SOURCE)
        note = next(row for row in subset['pages'] if row['key'] == 'KB-045')
        live = {
            'id': 1,
            'key': SOURCE,
            'body': ticket['body'],
            'article': {'key': 'KB-045', 'body': note['body'].replace('\n\n', '\n')},
        }
        self.assertEqual(context(live)['order'], 'DD2610280158')
        self.legacy.write_text('{}')
        with self.assertRaisesRegex(Refusal, 'source_changed'):
            ledger.current()

    def test_legacy_inline_or_separate_orders(self):
        rows = self.data['orders'][:1]
        self.legacy.write_text(json.dumps({'orders': rows}))
        self.assertEqual(load_data(), {'orders': rows})
        self.legacy.write_text('{}')
        self.legacy.with_name('orders.json').write_text(json.dumps(rows))
        self.assertEqual(load_data()['orders'], rows)
        with self.assertRaises(ValueError):
            load_data(INITIAL_DATA, self.legacy)

    def test_invalid_override_does_not_fall_back(self):
        with self.assertRaises(FileNotFoundError):
            load_data()
        self.legacy.symlink_to(INITIAL_DATA / 'manifest.json')
        with self.assertRaises(ValueError):
            load_data()

    def test_manifest_drift(self):
        original = Path.read_bytes
        manifest = json.loads((INITIAL_DATA / 'manifest.json').read_bytes())
        table = 'collaboration/knowledge.json'
        shared = 'collaboration/files/2026-10 订单流水.csv'
        changes = (
            lambda m: m.update(version=2),
            lambda m: m.update(version=True),
            lambda m: m['files'].pop(table),
            lambda m: m['files'][table].update(records=81),
            lambda m: m['files'][shared].update(sha256='0' * 64),
            lambda m: m['files'][shared].update(records=0),
        )
        for change in changes:
            altered = deepcopy(manifest)
            change(altered)

            def read(path, altered=altered):
                return json.dumps(altered).encode() if path.name == 'manifest.json' else original(path)

            with (
                self.subTest(change=change),
                patch.object(Path, 'read_bytes', read),
                self.assertRaises(ValueError),
            ):
                load_data(INITIAL_DATA)

    def test_missing_shared_file_even_if_removed_from_manifest(self):
        manifest = json.loads((INITIAL_DATA / 'manifest.json').read_bytes())
        missing = 'collaboration/files/00 对账总览.md'
        del manifest['files'][missing]
        files = tuple(p for p in inputs(INITIAL_DATA) if p != INITIAL_DATA / missing)
        with (
            patch('initial_data_bridge.inputs', return_value=files),
            patch.object(Path, 'read_bytes', return_value=json.dumps(manifest).encode()),
            self.assertRaisesRegex(ValueError, 'file set'),
        ):
            load_data(INITIAL_DATA)

    def test_split_links_cannot_be_discarded_unchecked(self):
        original = Path.read_bytes
        for name, field in [
            ('collaboration/tickets.json', 'order'),
            ('collaboration/knowledge.json', 'ticket'),
        ]:
            manifest = json.loads((INITIAL_DATA / 'manifest.json').read_bytes())
            rows = json.loads((INITIAL_DATA / name).read_bytes())
            rows[0][field] = rows[1][field]
            altered = json.dumps(rows).encode()
            manifest['files'][name]['sha256'] = sha256(altered).hexdigest()

            def read(path, name=name, manifest=manifest, altered=altered):
                if path.name == 'manifest.json':
                    return json.dumps(manifest).encode()
                return altered if path == INITIAL_DATA / name else original(path)

            with (
                self.subTest(table=name),
                patch.object(Path, 'read_bytes', read),
                self.assertRaises(ValueError),
            ):
                load_data(INITIAL_DATA)

    def test_ten_tables_and_reviewed_row_shapes(self):
        self.assertEqual(len(TABLES), 10)
        self.assertTrue(all(isinstance(self.data[name], list) for name in TABLES.values()))
        self.assertTrue(all('order' not in row for row in self.data['tickets']))
        self.assertTrue(all('ticket' not in row for row in self.data['pages']))

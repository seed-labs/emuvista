"""Test read-only evidence binding without starting or modifying BookStack."""

import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from applications import PREFIX
from initial_data_bridge import load_data
from intent_source import Source, catalog, verify_page

REF = 'GD-2610-085'


class Binding(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pages = catalog()
        cls.article = cls.pages[REF]

    def test_coverage(self):
        self.assertEqual(len(self.pages), 300)
        self.assertEqual(len({p['key'] for p in self.pages.values() if p}), 80)
        self.assertEqual(sum(p is None for p in self.pages.values()), 220)

    def test_reference(self):
        source = Mock()
        source.invoke.return_value = self.article
        self.assertEqual(verify_page(REF, source), 'KB-025')
        source.invoke.assert_called_once_with(
            'page', {'op': 'historical', 'key': 'KB-025', 'author': 'CZ0034'}
        )

    def test_no_original_page(self):
        source = Mock()
        self.assertIsNone(verify_page('GD-2611-208', source))
        source.invoke.assert_not_called()

    def test_missing_original_page(self):
        source = Mock()
        source.invoke.return_value = None
        with self.assertRaises(RuntimeError):
            verify_page(REF, source)

    def test_tamper(self):
        source = Mock()
        for field in ('author', 'key', 'book', 'body', 'tags', 'title', 'at'):
            with self.subTest(field=field):
                source.invoke.return_value = {**self.article, field: 'changed'}
                with self.assertRaises(RuntimeError):
                    verify_page(REF, source)

    def test_unknown_entity(self):
        source = Mock()
        for entity in ('GD-9999-999', 'KB-025', None, '../GD-2610-085', 'gd-2610-085'):
            with self.assertRaises(RuntimeError):
                verify_page(entity, source)
        source.invoke.assert_not_called()

    def test_snapshot_change_cannot_remove_required_check(self):
        data = load_data()
        data['pages'] = [p for p in data['pages'] if p['key'] != 'KB-025']
        with tempfile.TemporaryDirectory() as folder:
            file = Path(folder) / 'data.json'
            file.write_text(json.dumps(data))
            with self.assertRaises(RuntimeError):
                verify_page(REF, Mock(), path=file)


class Handler(unittest.TestCase):
    def setUp(self):
        self.request = {'op': 'historical', 'key': 'KB-025', 'author': 'CZ0034'}

    @patch('applications.subprocess.run')
    def test_bounded_query(self, run):
        run.return_value = subprocess.CompletedProcess([], 0, PREFIX + '{"ok":true}\n')
        self.assertEqual(Source().invoke('page', self.request), {'ok': True})
        args, kwargs = run.call_args
        self.assertEqual(kwargs['timeout'], 20)
        self.assertEqual(json.loads(kwargs['input']), self.request)
        self.assertNotIn('KB-025', ' '.join(args[0]))
        self.assertEqual(
            args[0][:8], ['docker', 'exec', '-i', '-u', 'www-data', 'company-knowledge-web', 'php', '-r']
        )

    @patch('applications.subprocess.run', side_effect=subprocess.TimeoutExpired([], 20))
    def test_timeout(self, run):
        with self.assertRaisesRegex(RuntimeError, 'timed out'):
            Source().invoke('page', self.request)
        self.assertEqual(run.call_count, 1)

    @patch('applications.subprocess.run')
    def test_ambiguous_or_malformed_reply_redacted(self, run):
        for output in ('private-value', PREFIX + 'private-value', (PREFIX + '{}\n') * 2):
            run.return_value = subprocess.CompletedProcess([], 0, output, 'private-value')
            with self.assertRaises(RuntimeError) as error:
                Source().invoke('page', self.request)
            self.assertNotIn('private-value', str(error.exception))

    @patch('applications.subprocess.run')
    def test_forbid_write(self, run):
        for service, op in [('ticket', 'historical'), ('page', 'put')]:
            with self.assertRaises(RuntimeError):
                Source().invoke(service, {'op': op})
        run.assert_not_called()


if __name__ == '__main__':
    unittest.main()

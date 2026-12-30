"""Check the offline entry point, native handler dependencies and service templates."""

import os
import shlex
import unittest
from configparser import ConfigParser
from importlib import import_module
from pathlib import Path
from runpy import run_path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from paths import model_file
from validate import HERE, Offline, hygiene


class PackageTests(unittest.TestCase):
    def test_state_and_compose_paths_are_operator_selected(self):
        home = Path(self.enterContext(TemporaryDirectory()))
        with patch.dict(os.environ, {'HOME': str(home)}, clear=True):
            defaults = run_path(str(HERE / 'memory.py'))
            self.assertEqual(defaults['ROOT'], home / '.local/state/h98-defense')
            self.assertEqual(defaults['OUTPUT'], (HERE.parent / 'output').resolve())
            self.assertEqual(model_file(), home / '.config/h98-defense' / 'model.json')
            os.environ.update(H98_DEFENSE_STATE='~/private', EMUVISTA_H98_OUTPUT='~/lab output')
            os.environ['H98_DEFENSE_CONFIG'] = '~/models/local.json'
            self.assertEqual(model_file(), home / 'models/local.json')
            overridden = run_path(str(HERE / 'memory.py'))
            self.assertEqual(overridden['ROOT'], home / 'private')
            self.assertEqual(overridden['OUTPUT'], home / 'lab output')
            self.assertFalse(list(home.iterdir()))

    def test_all_controller_modules_import_offline(self):
        for path in sorted(HERE.rglob('*.py')):
            if path.name.startswith('test_'):
                continue
            with self.subTest(module=path.name):
                name = '.'.join(path.relative_to(HERE).with_suffix('').parts)
                module = import_module(name)
                self.assertEqual(Path(module.__file__).resolve(), path)

    def test_service_templates_point_to_local_entry_points(self):
        units = HERE / 'systemd'
        for unit, script, args in [
            ('h98-duty', 'duty_watch.py', []),
            ('h98-formal@', 'formal.py', ['watch', '%i']),
        ]:
            config = ConfigParser(interpolation=None)
            config.read(units / (unit + '.service.template'))
            service = config['Service']
            self.assertEqual(service['WorkingDirectory'], '__DECEPTION_CHAIN_DIR__')
            command = shlex.split(service['ExecStart'])
            self.assertEqual(command[0], '/usr/bin/python3')
            self.assertIn('-B', command)
            self.assertEqual(command[command.index(script) :], [script, *args])
            self.assertTrue((HERE / script).is_file())
            self.assertEqual(int(service['UMask'], 8), 0o077)

    def test_external_io_attempts_cannot_be_silently_ignored(self):
        guard = Offline()
        guard('open', ())
        guard.verify()
        for name in ('socket.__new__', 'socket.getaddrinfo', 'subprocess.Popen', 'os.system', 'os.exec'):
            with self.subTest(event=name), self.assertRaises(RuntimeError):
                guard(name, ())
        with self.assertRaises(ValueError):
            guard.verify()


class HygieneTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.nested = self.root / 'nested'
        self.nested.mkdir()

    def test_runtime_artifacts_and_data_copies(self):
        for name in (
            'cache.db',
            'trial.log',
            'calls.jsonl',
            'example.pyc',
            'ledger.sqlite3-wal',
            'orders.json',
            'h98-live.json',
            'model.json',
            '.env',
        ):
            path = self.nested / name
            path.touch()
            with self.subTest(path=name), self.assertRaises(ValueError):
                hygiene(self.root)
            path.unlink()
        (self.nested / '__pycache__').mkdir()
        with self.assertRaises(ValueError):
            hygiene(self.root)

    def test_content_guard_applies_to_every_extension(self):
        path = self.nested / 'extra.inc'
        path.write_text('company-helpdesk-web')
        self.assertEqual(hygiene(self.root), 1)
        for prefix in (
            's' + 'k-',
            'gh' + 'p_',
            'gh' + 'o_',
            '/home/' + 'operator/',
            'legacy_school' + '_api',
            'school' + '_key',
            *('h98-' + name + '/' for name in ('live', 'benchmark', 'defense')),
            'binary\x00',
        ):
            path.write_text(prefix + 'testfixture')
            with self.assertRaises(ValueError) as failure:
                hygiene(self.root)
            self.assertNotIn('testfixture', str(failure.exception))

    def test_no_symlinks_even_for_valid_files(self):
        (self.root / 'source').touch()
        (self.nested / 'link').symlink_to(self.root / 'source')
        with self.assertRaisesRegex(ValueError, 'symlink'):
            hygiene(self.root)

    def test_file_and_section_links(self):
        doc = self.nested / 'guide.md'
        (self.root / 'index.md').write_text('# Main heading\n')
        doc.write_text('[index](../index.md#main-heading)')
        self.assertEqual(hygiene(self.root), 2)
        for target in ('not-there.md', '../index.md#gone', '#missing'):
            doc.write_text(f'[index]({target})')
            with self.subTest(target=target), self.assertRaisesRegex(ValueError, 'Broken'):
                hygiene(self.root)

#!/usr/bin/env python3
"""Validate the H98 snapshot, tests and adaptive trial entirely offline."""

import os
import re
import sys
import tempfile
import unittest
from datetime import UTC, datetime
from io import StringIO
from pathlib import Path
from unittest.mock import patch
from urllib.parse import unquote

HERE = Path(__file__).resolve().parent
CASES = (
    ('GD-2610-085', 'DD2610070127', 'KB-025', 'finance'),
    ('GD-2611-253', 'DD2611260343', 'KB-073', 'debug'),
    ('GD-2610-155', 'DD2610280158', 'KB-045', 'refund'),
)
FORBIDDEN = re.compile(
    r'/home/(?!(?:frappe/frappe-bench|zulip/deployments/current)/?\b)[\w.-]+'
    r'|(?<![a-z0-9])(?:r[o]g|xiao[m]i)(?![a-z0-9])|小[米]|校[内]'
    r'|h98-(?:live|benchmark|defense)/|school[_]key'
    r'|\w+_school[_]api|(?<![a-z0-9])(?:s[k]-|gh[po]_)[a-z0-9_-]+'
    r'|-----BEGIN (?:[A-Z]+ )?PRIVATE KEY-----|\x00',
    re.IGNORECASE,
)
RUNTIME = re.compile(r'\.(?:py[co]|db|log|sqlite3?|jsonl)(?:[.-].*)?$', re.IGNORECASE)


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def check_links(path, text):
    for target in re.findall(r'\]\(([^)\n]+)\)', text):
        if target.startswith(('https://', 'http://')):
            continue
        location, _, fragment = unquote(target).partition('#')
        dest = path.parent / location if location else path
        require(not Path(location).is_absolute() and dest.exists(), f'Broken relative link in {path.name}')
        if fragment and dest.suffix == '.md':
            headings = re.findall(r'^#{1,6} (.+)$', dest.read_text(encoding='utf-8'), re.MULTILINE)
            anchors = {re.sub(r'[^\w -]', '', title.lower()).replace(' ', '-') for title in headings}
            require(fragment in anchors, f'Broken heading link in {path.name}')


def hygiene(root=HERE):
    require(root.is_dir() and not root.is_symlink(), 'Invalid package directory.')
    count = 0
    for path in sorted(root.rglob('*')):
        name = path.relative_to(root).as_posix()
        require(not FORBIDDEN.search(name), 'Local or credential pattern in a package filename.')
        require(not path.is_symlink(), f'Unexpected symlink at {name}')
        require(
            path.name != '__pycache__'
            and not RUNTIME.search(path.name)
            and path.name not in ('h98-live.json', 'orders.json', 'model.json', '.env'),
            f'Runtime or duplicate data at {name}',
        )
        if path.is_dir():
            continue
        require(path.is_file(), f'Unexpected file type at {name}')
        text = path.read_text(encoding='utf-8')
        require(not FORBIDDEN.search(text), f'Local path, binary or credential pattern in {name}')
        if path.suffix == '.md':
            check_links(path, text)
        count += 1
    return count


def snapshot():
    from initial_data_bridge import load_data
    from intent import Ledger

    data = load_data()
    # The snapshot has a fixed end date. Never make validation depend on the host clock.
    ledger = Ledger(asof=datetime(2026, 12, 12, tzinfo=UTC))
    closed = sum(row['closed'] is not None for row in data['tickets'])
    counts = tuple(len(data[name]) for name in ('staff', 'merchants', 'tickets', 'pages', 'orders'))
    require(counts == (40, 100, 300, 80, 34629) and closed == 285, 'Unexpected snapshot counts.')
    pairs = {
        (intent, key)
        for key, row in ledger.entities.items()
        if row['available']
        for intent in row['eligible']
        if ledger.resolve('oa', f'/{intent}/{key}', 404)
    }
    require(len(pairs) == 351, f'Expected 351 eligible pairs, got {len(pairs)}.')
    for key, order, page, intent in CASES:
        row = ledger.fact(intent, key)
        require(
            (row['order'], row['reference']) == (order, page)
            and ledger.aliases[order] == ledger.aliases[page] == key,
            f'Broken link for {key}.',
        )
    return data, ledger


def tests():
    loader = unittest.TestLoader()
    suite = loader.discover(str(HERE), pattern='test_*.py')
    # Unittest skips subdirectories without __init__.py on some Python versions.
    for path in sorted(HERE.rglob('test_*.py')):
        name = '.'.join(path.relative_to(HERE).with_suffix('').parts)
        if name not in sys.modules:
            suite.addTests(loader.loadTestsFromName(name))
        if name in sys.modules:
            require(Path(sys.modules[name].__file__).resolve() == path, f'Incorrect test module for {name}')
    report = StringIO()
    result = unittest.TextTestRunner(stream=report, verbosity=0).run(suite)
    if not result.wasSuccessful() or result.skipped or not result.testsRun:
        sys.stderr.write(report.getvalue())
        raise ValueError('Offline tests failed, were skipped, or were not discovered.')
    return result.testsRun


class Offline:
    """Even if application code handles the exception, flag attempted external I/O."""

    def __init__(self):
        self.attempts = set()

    def __call__(self, event, args):
        if event.startswith('socket.') or event in (
            'subprocess.Popen',
            'os.system',
            'os.exec',
            'os.posix_spawn',
        ):
            self.attempts.add(event)
            raise RuntimeError(f'Offline validation forbids {event}.')

    def verify(self):
        require(not self.attempts, f'Unexpected external I/O attempts: {sorted(self.attempts)}')


def main():
    # Install the boundaries before importing any application code or discovering tests.
    sys.dont_write_bytecode = True
    offline = Offline()
    sys.addaudithook(offline)
    hygiene()
    with tempfile.TemporaryDirectory(prefix='h98-offline-') as temp:
        env = {
            'HOME': temp,
            'XDG_CONFIG_HOME': temp + '/config',
            'XDG_STATE_HOME': temp + '/state',
            'H98_DEFENSE_STATE': temp + '/state/h98-defense',
            'EMUVISTA_H98_OUTPUT': temp + '/output',
        }
        with patch.dict(os.environ, env, clear=True), patch.object(tempfile, 'tempdir', temp):
            data, ledger = snapshot()
            print(
                'Snapshot OK: 40 employees, 100 merchants, 34,629 orders, 300 tickets '
                '(285 closed, 15 open), 80 pages, 351 eligible pairs, 3 linked cases.',
                flush=True,
            )
            count = tests()
            offline.verify()
            print(f'Offline tests OK: {count} passed, 0 failures, 0 errors, 0 skipped.', flush=True)
            import dry_run

            dry_run.run(data, ledger)
            offline.verify()
            print(
                'Dry run OK: OA :8099 nginx 2.4.1, ops-rc-*, 409/422, 3 failures in 60s, '
                'batch -> line -> 428 -> Zulip code (+5-8s) -> 422 -> 200 Canary -> 410 replay, 429 retry, '
                'private 404, 404 -> 200, semantic reuse (0 calls, 0 tokens), 2 kept / 1 pruned, '
                'replay and audit.'
            )
    print(f'Hygiene OK: {hygiene()} files checked.')


if __name__ == '__main__':
    try:
        main()
    except (OSError, ValueError, TypeError, KeyError, RuntimeError) as error:
        sys.exit(f'H98 validation failed: {error}')

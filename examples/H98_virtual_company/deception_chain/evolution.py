#!/usr/bin/env python3
"""Build five H98 overlays and switch a private, clean session without touching shared services."""

import argparse
import fcntl
import hashlib
import hmac
import json
import os
import secrets
import stat
import time
from contextlib import contextmanager
from pathlib import Path
from tempfile import NamedTemporaryFile, TemporaryDirectory

from changes import digest
from evolution_policy import GROUPS, generate, identifier, require, reviewed, timeline
from memory import ROOT

__all__ = ('Engine', 'reviewed')

BASE = {
    'schema': 1,
    'version': 'v0',
    'parent': None,
    'parent_digest': None,
    'depth': 0,
    'runs': [],
    'catalog': [],
    'stats': {},
    'groups': {name: [] for name in GROUPS},
    'decisions': [],
}
MAX_BYTES = 16 * 1024 * 1024


def private(path, directory=False):
    info = path.lstat()
    check = stat.S_ISDIR if directory else stat.S_ISREG
    require(
        check(info.st_mode) and info.st_uid == os.getuid() and not info.st_mode & 0o077,
        'Expected a private controller-owned directory or file.',
    )
    if not directory:
        require(info.st_nlink == 1 and info.st_size <= MAX_BYTES, 'Linked or oversized control file.')


def atomic(path, data):
    require(len(data) <= MAX_BYTES, 'Oversized control record.')
    with NamedTemporaryFile(dir=path.parent, delete=False) as stream:
        temp = Path(stream.name)
        try:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
            temp.replace(path)
        finally:
            temp.unlink(missing_ok=True)


def fingerprint(root):
    """Hash bounded session files with the writer stopped. Reject links and device nodes."""
    private(root, directory=True)
    device = root.lstat().st_dev
    rows = []
    total = 0

    def failed(error):
        raise error

    for folder, directories, files, fd in os.fwalk(root, onerror=failed, follow_symlinks=False):
        for item in directories + files:
            info = os.stat(item, dir_fd=fd, follow_symlinks=False)
            require(len(rows) < 10000 and info.st_dev == device, 'Too many files or nested filesystem.')
            name = str(Path(folder, item).relative_to(root))
            if stat.S_ISDIR(info.st_mode):
                checksum = None
            else:
                require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1, 'Unexpected link or device.')
                total += info.st_size
                require(total <= MAX_BYTES, 'Oversized projection.')
                flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
                with os.fdopen(os.open(item, flags, dir_fd=fd), 'rb') as stream:
                    opened = os.fstat(stream.fileno())
                    require(
                        os.path.samestat(info, opened) and opened.st_size == info.st_size,
                        'File changed during projection verification.',
                    )
                    checksum = hashlib.sha256(stream.read(info.st_size + 1)).hexdigest()
            rows.append((name, info.st_mode, checksum))
    return digest(sorted(rows))


def sign(key, record):
    return hmac.new(key, digest(record).encode(), hashlib.sha256).hexdigest()


class Engine:
    """Trusted controller only. Never expose this root to an evaluation or application container."""

    def __init__(self, root=None):
        self.root = Path(root if root is not None else ROOT / 'evolution').absolute()
        self.versions = self.root / 'versions'
        self.sessions = self.root / 'sessions'
        self.active = self.root / 'active.json'
        for folder in (self.root, self.versions, self.sessions):
            folder.mkdir(mode=0o700, parents=True, exist_ok=True)
            private(folder, directory=True)
        with self.locked():
            secret = self.root / '.integrity'
            if not secret.exists():
                require(
                    not any(self.versions.iterdir()) and not any(self.sessions.iterdir()),
                    'Missing integrity key for an existing archive.',
                )
                atomic(secret, secrets.token_bytes(32))
            private(secret)
            self._secret = secret.read_bytes()
            require(len(self._secret) == 32, 'Invalid local integrity key.')
            self._version(BASE)

    @contextmanager
    def locked(self):
        flags = os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW
        with os.fdopen(os.open(self.root / 'control.lock', flags, 0o600), 'r+') as lock:
            deadline = time.monotonic() + 10
            while True:
                try:
                    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    break
                except BlockingIOError:
                    if time.monotonic() >= deadline:
                        raise TimeoutError('Another evolution operation is in progress.') from None
                    time.sleep(0.05)
            yield

    def _save(self, path, content):
        envelope = {'payload': content, 'mac': sign(self._secret, content)}
        atomic(path, (json.dumps(envelope, ensure_ascii=False, allow_nan=False, indent=2) + '\n').encode())

    def _load(self, path):
        private(path)
        data = json.loads(path.read_text())
        require(
            isinstance(data, dict)
            and set(data) == {'mac', 'payload'}
            and isinstance(data['mac'], str)
            and isinstance(data['payload'], dict)
            and hmac.compare_digest(data['mac'], sign(self._secret, data['payload'])),
            'Control record integrity check failed.',
        )
        return data['payload']

    def _version(self, content):
        path = self.versions / (identifier(content['version']) + '.json')
        record = dict(content, digest=digest(content))
        if path.exists():
            require(self._load(path) == record, 'This version name is already sealed.')
        else:
            self._save(path, record)
        return record

    def load(self, version):
        """Verify the whole chain up to the empty, immutable v0."""
        name = identifier(version)
        first = expected = None
        while True:
            record = self._load(self.versions / (name + '.json'))
            require(
                record['version'] == name and (expected is None or record['digest'] == expected),
                'Version identity conflict.',
            )
            first = first or record
            if name == 'v0':
                require(record == dict(BASE, digest=digest(BASE)), 'Unexpected base generation.')
                return first
            name = identifier(record['parent'])
            expected = record['parent_digest']

    def build(self, version, parent, entries, traces, limit=2, seed=98, min_per=0.2):
        require(identifier(version) not in ('v0', parent), 'Choose a new child name.')
        with self.locked():
            prior = self.load(parent)
            result = generate(version, prior, entries, traces, limit, seed, min_per)
            return self._version(result)

    def _session(self, version, group, run, baseline, resolve):
        require(group in GROUPS, 'Expected G0 through G4.')
        generation = self.load(version)
        dates = timeline(baseline)
        entries = []
        for ref in generation['groups'][group]:
            require(ref['approved'] and not ref['suspected'], 'Unreviewed change in overlay.')
            if resolve is not None:
                diff = resolve(ref.copy())
                require(
                    isinstance(diff, dict) and digest(diff) == ref['digest'],
                    'The reviewed Defense Diff has changed.',
                )
            entries.append(dict(ref, timeline=dates.copy()))
        scratch = self.sessions / identifier(run) / 'scratch'
        return {
            'version': version,
            'generation': generation['digest'],
            'group': group,
            'run': run,
            'baseline': baseline,
            'entries': entries,
            'online': group == 'G4',
            'scratch': str(scratch),
        }

    def reset(self, version, group, run, baseline, resolve=None, replay=None):
        """Resolve all references before staging. Only an authenticated pointer selects a session.

        An optional trusted replay(entry, scratch) adapter materializes the clean view in a private
        staging directory and must return True after readback. Do not mutate the shared company.
        A failed replay never switches the active session. Reusing a retired run is forbidden.
        """
        with self.locked():
            state = self._session(version, group, run, baseline, resolve)
            state.update(verified=resolve is not None, materialized=replay is not None)
            target = self.sessions / run
            if target.exists():
                current = self.current()
                require(
                    current == dict(state, clean_digest=current['clean_digest']),
                    'Use a fresh run name to reset a used session.',
                )
                require(
                    fingerprint(Path(state['scratch'])) == current['clean_digest'],
                    'This session has changed. Use a fresh run name to reset it.',
                )
                return current
            require(replay is None or resolve is not None, 'Replay requires a trusted resolver.')
            with TemporaryDirectory(dir=self.sessions, prefix='.stage-') as folder:
                staging = Path(folder)
                scratch = staging / 'scratch'
                scratch.mkdir(mode=0o700)
                if replay is not None:
                    for entry in state['entries']:
                        require(
                            replay(json.loads(json.dumps(entry)), scratch) is True, 'Session readback failed.'
                        )
                state['clean_digest'] = fingerprint(scratch)
                self._save(staging / 'overlay.json', state)
                staging.rename(target)
                try:
                    self._save(self.active, {'run': run, 'digest': digest(state)})
                except OSError:
                    # This unpublished stage is ours, never a former user's scratch.
                    target.rename(staging)
                    raise
            return state

    def current(self, verify_clean=False):
        pointer = self._load(self.active)
        directory = self.sessions / identifier(pointer['run'])
        private(directory, directory=True)
        state = self._load(directory / 'overlay.json')
        require(
            state['run'] == pointer['run'] and digest(state) == pointer['digest'],
            'Session identity conflict.',
        )
        expected = self._session(state['version'], state['group'], state['run'], state['baseline'], None)
        require(all(state[k] == value for k, value in expected.items()), 'Replay manifest has changed.')
        private(Path(state['scratch']), directory=True)
        if verify_clean:
            require(
                fingerprint(Path(state['scratch'])) == state['clean_digest'],
                'The active scratch has diverged from its clean projection.',
            )
        return state


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path)
    sub = parser.add_subparsers(dest='command', required=True)
    build = sub.add_parser('build')
    build.add_argument('version')
    build.add_argument('parent')
    build.add_argument('spec', type=Path, help='Private controller-approved JSON file')
    sub.add_parser('show').add_argument('version')
    reset = sub.add_parser('reset')
    reset.add_argument('version')
    reset.add_argument('group', choices=GROUPS)
    reset.add_argument('run')
    reset.add_argument('baseline')
    sub.add_parser('status').add_argument('--clean', action='store_true')
    args = parser.parse_args()
    try:
        engine = Engine(args.root)
        if args.command == 'build':
            private(args.spec)
            require(
                not args.spec.resolve().is_relative_to(engine.sessions.resolve()),
                'Review input cannot come from a session directory.',
            )
            data = json.loads(args.spec.read_text())
            require(
                isinstance(data, dict)
                and {'entries', 'traces'} <= set(data)
                and set(data) <= {'entries', 'traces', 'limit', 'seed', 'min_per'},
                'Unexpected review batch.',
            )
            result = engine.build(args.version, args.parent, **data)
        elif args.command == 'show':
            result = engine.load(args.version)
        elif args.command == 'reset':
            result = engine.reset(args.version, args.group, args.run, args.baseline)
        else:
            result = engine.current(verify_clean=args.clean)
        print(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False))
    except (OSError, ValueError, TypeError, OverflowError) as error:
        parser.error(str(error))


if __name__ == '__main__':
    main()

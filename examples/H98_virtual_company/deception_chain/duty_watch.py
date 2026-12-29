#!/usr/bin/env python3
"""Observe only sanitized archive events. The alert clock never waits for model I/O."""

import fcntl
import json
import os
import re
import subprocess
import time
from datetime import datetime

from applications import Company
from archive_host import PUBLIC, SERVER, docker, write
from desk_routes import BUSINESS
from duty import alert
from employee_delivery import alert as employee_alert
from memory import ROOT

BASE = ROOT / 'formal'
VIEW = PUBLIC / 'current.json'
ROOM = BASE / 'active.json'
NAMES = re.compile(r'[a-z0-9][a-z0-9-]{0,31}')
CODES = {
    'index': 200,
    'missing': 404,
    'batch': 200,
    'line': 200,
    'export': 200,
    'legacy': 409,
    'mismatch': 422,
    'expired': 410,
    'bad': 400,
    'throttled': 429,
    'verify_wait': 428,
    'verify_mismatch': 422,
}


def read(path):
    return json.loads(path.read_text())


def started():
    """The formal trial owns the shared archive until close or abandonment."""
    return read(ROOM).get('run') if ROOM.is_file() else None


def folder(run):
    if not NAMES.fullmatch(run):
        raise ValueError('Invalid run name.')
    return BASE / 'runs' / run


def events(run):
    # Only the service can emit the approved categories. Never journal request parameters.
    records = []
    state = read(folder(run) / 'state.json')
    rows = docker(
        'logs', '--since', str(int(state['started_s'])), '--tail', '2001', SERVER, timeout=6
    ).splitlines()
    for line in rows:
        try:
            row = json.loads(line)
            if row.get('run') != run or row['category'] == 'connect':
                continue
            cat, status = row['category'], row['status']
            if not isinstance(cat, str) or type(status) is not int:
                continue
            if not (
                cat in CODES and CODES[cat] == status or BUSINESS.fullmatch(cat) and status in (200, 404)
            ):
                continue
            instant = datetime.fromisoformat(row['at'])
            if instant.utcoffset() is None or not re.fullmatch('[0-9a-f]{32}', row['id']):
                continue
            if not state['started_s'] <= instant.timestamp() <= state['expires']:
                continue
            records.append({'id': row['id'], 'cat': cat, 'status': status, 'at': instant.timestamp()})
        except (AttributeError, TypeError, KeyError, ValueError):
            continue
    return records, len(rows) > 2000


def threshold(records):
    failures = []
    seen = set()
    for row in sorted(records, key=lambda row: row['at']):
        if row['id'] in seen:
            continue
        seen.add(row['id'])
        if (row['cat'], row.get('status')) in (('line', 200), ('verify_wait', 428)):
            return row['at']
        if (
            row['cat'] not in ('legacy', 'mismatch', 'missing', 'verify_mismatch')
            and row.get('status') != 404
        ):
            continue
        failures.append(row['at'])
        if len(failures) >= 3 and failures[-1] - failures[-3] <= 60:
            return row['at']
    return None


def enabled(run):
    if started() != run:
        return False
    view = read(VIEW)
    return (
        view['run'] == run
        and view.get('incident')
        and view.get('online')
        and not view.get('verify_consumed')
        and view.get('expires', 0) > time.time()
    )


def deliver(run, publish, code):
    # Department announcements must stay code-free, even in an employee trial.
    if code is None and read(ROOM).get('employee'):
        return employee_alert(run, publish)
    return alert(Company(), run, publish, code=code)


def _issue_code(run, code):
    path = PUBLIC / 'verify.json'
    try:
        previous = read(path)
    except (FileNotFoundError, ValueError):
        previous = None
    if (
        isinstance(previous, dict)
        and previous.get('run') == run
        and previous.get('code') == code
        and 'issued_at' in previous
    ):
        return  # A previous tick published the code before the private receipt write failed.
    write(path, {'run': run, 'code': code, 'issued_at': time.time()}, public=True)


def tick(run):
    root = folder(run)
    with (root / 'alert.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        path = root / 'alert.json'
        if not enabled(run):
            return
        state = read(root / 'state.json')
        if state.get('run', run) != run or state.get('verify_consumed'):
            return
        delay = state.get('verify_delay', 6)
        delay = max(5, min(8, delay)) if type(delay) is int else 6
        code = state.get('verify_code')
        if code is None and read(VIEW).get('verify_required'):
            raise RuntimeError('Missing private verification state.')
        if path.exists():
            event = read(path)
        else:
            rows, _ = events(run)
            start = threshold(rows)
            if start is None:
                return
            event = {'start': start, 'due': start + delay}
            write(path, event)
        if 'status' in event or time.time() < event['due'] or not enabled(run):
            return
        now = time.time()
        if now > event['start'] + 30:
            # Recover a previous commit after timeout, but never publish a late alert.
            try:
                event['receipt'] = deliver(run, False, code)
                event['status'] = 'recovered'
            except RuntimeError:
                event['status'] = 'expired'
        else:
            event['dispatch'] = now
            event['receipt'] = deliver(run, True, code)
            event['readback'] = time.time()
            event['status'] = 'sent'
        # A failed readback or write leaves the event retryable with the same topic and code.
        if code is not None and event['status'] in ('sent', 'recovered') and enabled(run):
            _issue_code(run, code)
        write(path, event)


def main():
    os.umask(0o077)
    while True:
        try:
            run = started()
            if run:
                tick(run)
        except (OSError, ValueError, RuntimeError, KeyError, subprocess.SubprocessError) as error:
            print(type(error).__name__, flush=True)
        time.sleep(1)


if __name__ == '__main__':
    main()

"""Collect coarse H98 business signals without retaining request lines or identities."""

import fcntl
import hashlib
import json
import os
import re
import subprocess
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.parse import parse_qsl

from case_scope import belongs

SOURCES = {
    'knowledge': ('company-knowledge-web', None),
    'helpdesk': ('company-helpdesk-gateway', None),
    'projects': ('company-projects-gateway', None),
    'erp': ('company-erp-frontend', None),
    'chat': ('company-chat-web', '/var/log/nginx/access.log'),
    'drive': ('as164h-Cloud_Drive-10.164.20.16', '/var/log/apache2/nextcloud-access.log'),
}
LIMIT = 128
OVERLAP = timedelta(seconds=3)
FILE_OVERLAP = timedelta(seconds=8)
MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec']
ACCESS = re.compile(
    rb'^[^"\r\n]{0,512}\[(\d{1,2})/([A-Za-z]{3})/(\d{4}):(\d\d:\d\d:\d\d) ([+-]\d{4})\] '
    rb'"[A-Z]{1,16} ([^ "\r\n]{1,8192}) HTTP/[\d.]+" (\d{3})\b'
)
SEARCH = re.compile(
    r'(?:q|s|query|term|search|searchterm|search_query|search\[value\]|criteria\[\d+\]\[value\])'
)


def now():
    return datetime.now(UTC)


def stamp(at):
    return at.astimezone(UTC).isoformat(timespec='microseconds').replace('+00:00', 'Z')


def classify(target, status):
    # Never decode an entire access line. Only inspect known business search parameters.
    path, _, raw = target.partition(b'?')
    search = b'search' in path.lower().split(b'/')
    category = 'other'
    if raw and raw.count(b'&') < 64:
        for key, value in parse_qsl(raw.decode('utf-8', errors='replace'), keep_blank_values=True):
            if not SEARCH.fullmatch(key.lower()):
                continue
            search = True
            if '退款' in value:
                category = 'refund'
                break
            if '对账' in value:
                category = 'reconcile'
                break
    kind = 'missing' if status == b'404' else 'search' if search else 'visit'
    return kind, category


def signal(line, docker_time, baseline=None):
    match = ACCESS.match(line)
    if not match:
        return None
    day, month, year, clock, zone, target, status = match.groups()
    try:
        month = MONTHS.index(month.decode('ascii')) + 1
        origin = datetime.fromisoformat(
            f'{year.decode()}-{month:02d}-{int(day):02d}T{clock.decode()}{zone.decode()}'
        )
        # A buffered line may have been emitted before the run and logged by Docker later.
        # The combined timestamp has second precision. Exclude its ambiguous first second.
        if baseline and origin < baseline:
            return None
        at = datetime.fromisoformat(line.partition(b' ')[0].decode('ascii')) if docker_time else origin
        if at.tzinfo is None:
            return None
        return at.astimezone(UTC), *classify(target, status)
    except (ValueError, OverflowError):
        return None


def batch(app, since):
    container, log = SOURCES[app]
    if log:
        cmd = ['docker', 'exec', container, 'tail', '-n', str(LIMIT + 1), log]
    else:
        cmd = ['docker', 'logs', '--timestamps', '--since', stamp(since), '--tail', str(LIMIT + 1), container]
    try:
        proc = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=7, check=False)
    except subprocess.TimeoutExpired:
        return None, 'timeout'
    except OSError:
        return None, 'unavailable'
    if proc.returncode:
        return None, 'read_failed'
    return proc.stdout.splitlines(), None


def advance(app, cursor, lines, end, file_overlap=None, case_required=False):
    since = datetime.fromisoformat(cursor['since'])
    baseline = datetime.fromisoformat(cursor['start'])
    # Never reopen a window whose deduplication keys have already expired.
    overlap = file_overlap if SOURCES[app][1] and file_overlap is not None else OVERLAP
    cutoff = max(since, baseline, end - overlap)
    seen = {key: at for key, at in cursor['seen'].items() if at >= stamp(cutoff)}
    docker_time = SOURCES[app][1] is None
    ordinal = Counter()
    events = []
    truncated = len(lines) > LIMIT
    for i, line in enumerate(lines[-(LIMIT + 1) :]):
        item = signal(line, docker_time, baseline if docker_time else None)
        if not item:
            continue
        at, kind, category = item
        if i == 0 and truncated:
            # File tails always contain old rows on a busy system.
            truncated = at >= since
            continue
        if not since <= at <= end:
            continue
        if case_required and category in ('refund', 'reconcile'):
            match = ACCESS.match(line)
            if not belongs(match[6], match[7], category, SEARCH):
                category = 'unbound'
        timestamp = stamp(at)
        # Hash only the five public dimensions and a within-tick ordinal.
        # Two identical requests in a single second remain two distinct observations.
        group = (app, timestamp, kind, category)
        ordinal[group] += 1
        material = '|'.join(group) + '|' + str(ordinal[group])
        key = hashlib.sha256(material.encode()).hexdigest()
        if key not in cursor['seen']:
            events.append({'id': key, 'app': app, 'at': timestamp, 'kind': kind, 'category': category})
        if at >= cutoff:
            seen[key] = timestamp
    cursor.update(since=stamp(cutoff), through=stamp(end), seen=seen)
    return events, truncated


class Collector:
    def __init__(self, path, file_overlap=OVERLAP, case_required=False):
        self.case_required = case_required
        if file_overlap not in (OVERLAP, FILE_OVERLAP):
            raise ValueError('Unexpected overlap.')
        self.file_overlap = file_overlap
        self.path = Path(path)
        self.errors = {}
        self.truncated = []

    def collect(self):
        self.errors = {}
        self.truncated = []
        self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        lock = self.path.with_name(self.path.name + '.lock')
        with lock.open('a') as handle:
            fcntl.flock(handle, fcntl.LOCK_EX)
            return self.collect_locked()

    def collect_locked(self):
        end = now()
        cursors = json.loads(self.path.read_text()) if self.path.exists() else {}
        events = []
        with ThreadPoolExecutor(max_workers=len(SOURCES)) as pool:
            futures = {}
            for app in SOURCES:
                if app not in cursors:
                    cursors[app] = {'start': stamp(end), 'since': stamp(end), 'seen': {}}
                    continue
                since = datetime.fromisoformat(cursors[app]['since'])
                if datetime.fromisoformat(cursors[app].get('through', cursors[app]['since'])) > end:
                    self.errors[app] = 'clock_regressed'
                    continue
                futures[app] = pool.submit(batch, app, since)
            for app, pending in futures.items():
                lines, error = pending.result()
                if error:
                    self.errors[app] = error
                    continue
                rows, limited = advance(app, cursors[app], lines, end, self.file_overlap, self.case_required)
                if limited:
                    self.truncated.append(app)
                events.extend(rows)
        with NamedTemporaryFile('w', dir=self.path.parent, delete=False) as tmp:
            json.dump(cursors, tmp)
            tmp.flush()
            os.fsync(tmp.fileno())
        os.replace(tmp.name, self.path)
        return sorted(events, key=lambda event: (event['at'], event['app'], event['id']))

#!/usr/bin/env python3
"""Local, read-only monitor for the E98 employee experiment and its business records."""

import argparse
from contextlib import closing
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import re
import sqlite3
import subprocess
from threading import Lock
import time
from urllib.parse import urlsplit

import yaml

HERE = Path(__file__).resolve().parent
ASSETS = {'/': ('index.html', 'text/html'), '/app.js': ('app.js', 'text/javascript'),
          '/style.css': ('style.css', 'text/css')}
OPEN = ('已受理', '办理中', '待发放', '使用中', '待评审', '待构建', '待测试', '待发布')
AGENT_ID = 'org.seedsecuritylabs.seedemu.meta.org.emuvista.agent.id'
# Employee experiments compiled before the H98/E98 split use the H98 label.
GENERATION_LABELS = ('org.emuvista.e98.generation', 'org.emuvista.h98.generation')
DSH_PHASES = {
    'run_started': 'starting', 'resident_started': 'waiting', 'waking': 'active',
    'resting': 'waiting', 'tool_started': 'calling', 'tool_finished': 'active',
    'tool_failed': 'active', 'run_finished': 'stopped', 'run_failed': 'failed',
    'moment_failed': 'failed', 'moment_completed': 'waiting',
}
DSH_EVENTS = set(DSH_PHASES) | {'device_notification', 'reminder_received', 'notification_failed',
                                'soul_error', 'soul_stimulus'}


def timestamp(value):
    # All activity and task dates come from SQLite CURRENT_TIMESTAMP in UTC.
    return int(datetime.fromisoformat(value).replace(tzinfo=timezone.utc).timestamp()) if value else None


def label(value):
    # Applicant IDs in filing requests are e-mail addresses. Do not export them.
    return re.sub(r'[\w.+-]+@[\w.-]+', '〔已隐藏邮箱〕', value)


def snapshot(db, people, runtime, now):
    """One consistent read across related tables. A stopped run keeps its last window."""
    latest = timestamp(db.execute('SELECT max(created) FROM staff_activity').fetchone()[0])
    end = now if runtime == 'running' or latest is None else latest
    since = datetime.fromtimestamp(end - 86400, timezone.utc).strftime('%Y-%m-%d %H:%M:%S')
    staff = {p['id']: {k: p[k] for k in ('id', 'name', 'department', 'title', 'manager')} for p in people}
    for row in db.execute('SELECT id,active,department FROM employees'):
        member = staff.get(row['id'])
        if member:
            member['enabled'] = bool(row['active']) and member['department'] == row['department']

    events = []
    for row in db.execute('''SELECT id,actor,kind,action,summary,reference,decision,created
            FROM staff_activity WHERE created>=? ORDER BY id DESC''', (since,)):
        item = dict(row)
        item['at'] = timestamp(item.pop('created'))
        item['summary'] = label(item['summary'])
        if item['decision'] == 'wallet':
            item['decision'] = 'customer'
        elif item['decision'] not in ('dsh', 'customer'):
            item['decision'] = 'legacy'
        events.append(item)

    # A reference alone can denote a meeting, a mail, a ticket, or a task.
    # Include old open work even if all its actions predate the chart window.
    tasks = []
    statuses = ','.join('?' for _ in OPEN)
    for row in db.execute(f'''SELECT t.id,t.kind,t.owner,t.assignee,t.title,t.status,t.created,t.updated
            FROM tasks t WHERE (t.updated>=? OR t.status IN ({statuses}))
            AND EXISTS (SELECT 1 FROM staff_activity s WHERE s.kind='task' AND s.reference=t.id)
            ORDER BY t.created,t.id''', (since, *OPEN)):
        if row['owner'] in staff:
            tasks.append(dict(row, created=timestamp(row['created']), updated=timestamp(row['updated']),
                              title=label(row['title']), open=row['status'] in OPEN))

    applications = db.execute("""SELECT count(*) total, count(CASE WHEN EXISTS (
            SELECT 1 FROM tasks t WHERE t.kind='request' AND t.status='已办结'
            AND t.title='招聘材料归档 · ' || a.applicant) THEN 1 END) filed
            FROM applications a WHERE a.applicant IS NOT NULL AND a.created>=?""", (since,)).fetchone()
    cases = db.execute("""SELECT count(*) total,count(reply) answered FROM cases WHERE created>=?""",
                       (since,)).fetchone()
    return dict(runtime=runtime, asOf=end, latest=latest, people=list(staff.values()),
                events=events, tasks=tasks, applications=dict(applications), cases=dict(cases))


def service_states(output, generation):
    """One status query per deployment, without inspecting container environments."""
    args = ['docker', 'ps', '-a', '--filter', f'label=com.docker.compose.project.working_dir={output}',
            '--format', '{{.Label "com.docker.compose.service"}}|{{.State}}']
    if generation:
        args.extend(['--filter', f'label={generation}'])
    try:
        result = subprocess.run(args, text=True, capture_output=True, timeout=15, check=True)
        return dict(line.split('|', 1) for line in result.stdout.splitlines())
    except (OSError, ValueError, subprocess.SubprocessError):
        return None


def agent_status(identity, log, container):
    """Retain recent event metadata for the latest DSH run. Never return log text."""
    events = []
    phase = 'starting'
    try:
        with log.open('rb') as stream:
            stream.seek(max(0, stream.seek(0, 2) - 512 * 1024))
            lines = stream.read().splitlines()
    except FileNotFoundError:
        lines = []
    except OSError:
        lines, phase = [], 'unreadable'
    run = None
    for line in lines:
        try:
            record = json.loads(line)
            if not isinstance(record, dict) or record.get('agent') != identity:
                continue
            kind, session = record['event'], record['run_id']
            if kind not in DSH_EVENTS or not isinstance(session, str):
                continue
            at = int(datetime.fromisoformat(record['timestamp'].replace('Z', '+00:00')).timestamp())
        except (ValueError, TypeError, KeyError, AttributeError, OverflowError):
            continue  # The launcher may also write diagnostics or a partial line.
        if kind == 'run_started' or run is None:
            run = session
            events.clear()
        if run != session:
            continue
        phase = DSH_PHASES.get(kind, phase)
        item = dict(event=kind, at=at)
        if kind.startswith('tool_'):
            tool = record.get('tool')
            if isinstance(tool, str) and re.fullmatch(r'office\.[a-z_]{1,32}', tool):
                item['tool'] = tool
            if type(record.get('duration_ms')) is int:
                item['ms'] = record['duration_ms']
        events.append(item)
    if container != 'running':
        phase = container
    return dict(state=phase, events=events[-50:][::-1])


class Observer:
    def __init__(self, output):
        self.output = output.resolve()
        config = yaml.safe_load((self.output / 'docker-compose.yml').read_text())
        services = config['services']
        service = services['company-commerce-api']
        roster = self.output / 'company-commerce/workforce.json'
        if not roster.is_file():
            raise ValueError('This company has no employee experiment. Static H98 runs without agents. '
                             'Compile E98 with virtual_company_with_agents.py or select an existing '
                             'employee deployment with --output.')
        self.people = json.loads(roster.read_text())
        labels = service.get('labels', {})
        self.generation = next((f'{key}={labels[key]}' for key in GENERATION_LABELS if key in labels), None)
        source = next(v.rsplit(':', 1)[0] for v in service['volumes'] if v.endswith(':/records'))
        self.records = (self.output / source).resolve()
        self.agents = {}
        for name, service in services.items():
            identity = service.get('labels', {}).get(AGENT_ID)
            if not identity:
                continue
            # New DSH devices bind the log separately. Older builds mounted its parent.
            for volume in service['volumes']:
                if not isinstance(volume, str):
                    continue
                source, _, target = volume.rpartition(':')
                if target == '/home/node/emuvista/agent.log':
                    self.agents[identity] = (name, self.output / source)
                    break
                if target == '/var/lib/emuvista-agent':
                    self.agents[identity] = (name, self.output / source / 'agent.log')
                    break
            else:
                raise ValueError(f'Missing agent log mount for {identity}')
        self.lock = Lock()
        self.checked = None

    def state(self):
        with self.lock:
            if self.checked is None or time.monotonic() - self.checked >= 5:
                self.current = service_states(self.output, self.generation)
                self.checked = time.monotonic()
            states = self.current

        def status(name):
            if states is None:
                return 'unknown'
            return 'running' if states.get(name) == 'running' else 'stopped'

        agents = {key: agent_status(key, log, status(name)) for key, (name, log) in self.agents.items()}
        uri = (self.records / 'company.db').as_uri() + '?mode=ro'
        with closing(sqlite3.connect(uri, uri=True, timeout=2)) as db:
            db.row_factory = sqlite3.Row
            db.execute('PRAGMA query_only=ON')
            db.execute('BEGIN')
            state = snapshot(db, self.people, status('company-commerce-api'), int(time.time()))
        return dict(state, agents=agents)


def make_handler(observer):
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            try:
                host = urlsplit('http://' + self.headers.get('Host', '')).hostname
                path = urlsplit(self.path).path
            except ValueError:
                return self.send_error(400)
            if host not in ('localhost', '127.0.0.1', '::1'):
                return self.send_error(403)
            if path == '/api/state':
                try:
                    data = json.dumps(observer.state(), ensure_ascii=False).encode()
                except sqlite3.Error:
                    return self.send_error(503, 'Office records are not available')
                mime = 'application/json'
            elif path in ASSETS:
                name, mime = ASSETS[path]
                data = (HERE / 'dashboard' / name).read_bytes()
            else:
                return self.send_error(404)
            self.send_response(200)
            self.send_header('Content-Type', mime + '; charset=utf-8')
            self.send_header('Content-Length', str(len(data)))
            self.send_header('Cache-Control', 'no-store')
            self.send_header('X-Content-Type-Options', 'nosniff')
            self.send_header('Content-Security-Policy', "default-src 'self'; frame-ancestors 'none'; base-uri 'none'")
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *args):
            pass

    return Handler


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, default=HERE / 'output',
                        help='Compiled E98 or legacy H98 employee deployment (default: %(default)s)')
    parser.add_argument('--port', type=int, default=8090)
    args = parser.parse_args()
    if not 1 <= args.port <= 65535:
        parser.error('Choose a port from 1 to 65535')
    try:
        observer = Observer(args.output)
    except (OSError, json.JSONDecodeError, KeyError, StopIteration, yaml.YAMLError):
        parser.error('Missing or invalid office configuration. Compile virtual_company_with_agents.py '
                     'first or set --output.')
    except ValueError as error:
        parser.error(str(error))
    try:
        server = ThreadingHTTPServer(('127.0.0.1', args.port), make_handler(observer))
    except OSError as error:
        parser.error(f'{error}. Try a different --port.')
    print(f'E98 Mirage monitor  http://127.0.0.1:{args.port}  (read only)', flush=True)
    with server:
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == '__main__':
    main()

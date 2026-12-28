#!/usr/bin/env python3
"""Read-only, host-side observer for the E99 Compose project."""

import argparse
from collections import deque
import errno
from concurrent.futures import Future, wait
from datetime import datetime, timezone
from http.client import HTTPConnection, HTTPException
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import io
import math
import os
from pathlib import Path
import re
import socket
import subprocess
import threading
from time import monotonic
from urllib.parse import urlencode, urlsplit

import zstandard

from skill_calls import display_calls

HERE = Path(__file__).resolve().parent
PROJECT_DIR_LABEL = 'com.docker.compose.project.working_dir'
SERVICE_LABEL = 'com.docker.compose.service'
AGENT_LABEL = 'org.seedsecuritylabs.seedemu.meta.org.emuvista.agent.'
AGENT_ID_LABEL = AGENT_LABEL + 'id'
CGROUP_ROOT = Path('/sys/fs/cgroup')
DOCKER_CGROUP = re.compile(r'docker-([a-f0-9]{64})\.scope|([a-f0-9]{64})')
SOUL_FIELDS = {'event', 'timestamp', 'run_id', 'agent', 'observation_id', 'simulation_time',
               'sources', 'feedback_count', 'records', 'turn', 'step', 'needs', 'retried',
               'decision', 'objective', 'error', 'elapsed_ms'}
REQUEST_FIELDS = {'event', 'timestamp', 'run_id', 'request_id', 'stage', 'background', 'status',
                  'input_chars', 'elapsed_ms', 'completed_at', 'http_status', 'finish_reason', 'error'}


def scrub(value):
    """Keep complete business observations while removing authentication material."""
    if isinstance(value, dict):
        return {key: '[redacted]' if re.search(r'password|secret|token|api.?key|otp|^authorization$|authorization.?code', key, re.I)
                else scrub(item) for key, item in value.items()}
    if isinstance(value, list):
        return [scrub(item) for item in value]
    if isinstance(value, str):
        value = re.sub(r'\bsk-[A-Za-z0-9_-]+', '[redacted]', value)
        value = re.sub(r'(?i)\b(Bearer|Basic)\s+\S+', r'\1 [redacted]', value)
        return re.sub(r'(?i)((?:\b(?:verification|security|login|one[- ]time)\s+code|\botp|\bpasscode|验证码|动态码)'
                      r'\s*(?:is\s*|为\s*)?[:：]?\s*)([a-z0-9]{4,12})(?![a-z0-9])',
                      r'\1[redacted]', value)
    if isinstance(value, float) and not math.isfinite(value):
        return None
    return value


def paid_orders(calls, shop):
    """Observe buyer-confirmed purchases without asking sellers to query sales."""
    orders = {}
    buyer_tools = {'shop.order', 'shop.order_details', 'shop.checkout', 'shop.pay', 'shop.cancel', 'shop.orders'}
    for event in calls:
        if event['status'] != 'success' or event['tool'] not in buyer_tools:
            continue
        result = event.get('result')
        if not isinstance(result, dict):
            continue
        instance = (event.get('arguments') or {}).get('instance') or shop
        rows = result.get('orders', []) if event['tool'] == 'shop.orders' else [result]
        for order in rows:
            if not isinstance(order, dict) or order.get('paid') is not True or not order.get('order'):
                continue
            key = (instance, order['order'])
            previous = orders.get(key, {})
            items = order.get('items', [])
            sellers = list(dict.fromkeys(item['store'] for item in items if item.get('store')))
            orders[key] = {
                'id': order['order'], 'shop': instance,
                'buyer': order.get('buyer'), 'paid': True,
                'title': ', '.join(item['title'] for item in items),
                'amount': order.get('amount'), 'currency': order.get('currency'),
                'sellers': sellers or previous.get('sellers', []),
                'observed_at': previous.get('observed_at') or event.get('timestamp'),
            }
    return sorted(orders.values(), key=lambda row: (row['observed_at'], row['id']), reverse=True)[:30]


def public_profile(configuration, skills):
    """Expose identities and provider names, leaving connection secrets local."""
    persona = configuration['persona']
    framework = configuration['framework']['name']
    return {'name': persona['id'],
            'display_name': persona.get('name', persona['id']),
            'tools': sorted(skills) if framework == 'dsh' else configuration['allowed_tools'],
            'description': persona.get('background', ''),
            'framework': framework,
            'providers': [{'namespace': namespace, 'id': identity,
                           'name': settings.get('name', identity)}
                          for namespace, providers in configuration['tool_config'].items()
                          for identity, settings in providers.items()]}


def session_calls(data, resident):
    """Parse the latest complete DSH frames on the Monitor host."""
    start = data.find(zstandard.FRAME_HEADER)
    if start < 0:
        return []

    pending = {}
    calls = deque(maxlen=150)
    with zstandard.ZstdDecompressor().stream_reader(data[start:], read_across_frames=True) as reader:
        for line in io.BufferedReader(reader):
            if not line.endswith(b'\n') or not line.startswith(b'{"type":"tool/'):
                continue
            event = json.loads(line)
            item = event['data']
            if event['type'] == 'tool/call':
                pending[item['callId']] = event
            elif event['type'] == 'tool/result' and event.get('surfaceOp') == 'append':
                message = item['message']
                previous = pending.pop(message['toolCallId'], None)
                if not previous:
                    continue
                call = previous['data']
                output = ''.join(part['text'] for part in message['content'] if part['type'] == 'text')
                calls.append({
                    'agent': resident, 'call_id': call['callId'], 'tool': call['name'],
                    'arguments': call['arguments'], 'result': output,
                    'status': 'error' if message.get('isError') else 'success',
                    'timestamp': datetime.fromtimestamp(event['time'] / 1000, timezone.utc).isoformat(),
                    'duration_ms': event['time'] - previous['time'],
                    'turn': call['turn'], 'step': call['step'],
                })
    return list(calls)


COLLECT = r'''
import glob, json, pathlib, sys
root = pathlib.Path(sys.argv[1]).parent
p = root / 'agent.log'
text = ''
if p.is_file():
    with p.open('rb') as f:
        offset = max(0, p.stat().st_size - 2097152)
        f.seek(offset)
        if offset:
            f.readline()
        text = f.read(2097152).decode(errors='replace')
config = json.loads((root / 'config.json').read_text())
framework = config['framework']
entrypoint = framework['entrypoint'].encode()
running = False
for path in glob.glob('/proc/[0-9]*/cmdline'):
    try:
        parts = pathlib.Path(path).read_bytes().split(b'\0')
        if entrypoint in parts:
            running = True
            break
    except OSError:
        pass
# Keep memory, appraisal text and the rest of the checkpoint inside the resident.
needs = None
needs_version = ''
try:
    checkpoint = pathlib.Path(config['soul']['checkpoint'])
    info = checkpoint.stat()
    version = f'{info.st_ino}-{info.st_size}-{info.st_mtime_ns}'
    if version != sys.argv[3]:
        with checkpoint.open(encoding='utf-8') as stream:
            saved = json.load(stream)
        if saved['resident'] != config['persona']['id']:
            raise ValueError('Different resident')
        soul = saved['soul']
        scores = {key: soul['needs'][key]['score'] for key in ('hunger', 'fatigue', 'insecurity', 'social')}
        if (isinstance(soul['time'], str) and isinstance(soul['sleeping'], bool)
                and all(type(value) in (int, float) and 0 <= value <= 5 for value in scores.values())):
            needs = {'time': soul['time'], 'sleeping': soul['sleeping'], 'scores': scores}
    needs_version = version
except (OSError, ValueError, KeyError, TypeError):
    pass

# Send the session tail only when the file changed since the last poll.
session = b''
version = ''
if framework['name'] == 'dsh':
    directory = pathlib.Path(framework['state_directory']) / 'sessions'
    files = directory.glob('*/' + framework['session_id'] + '/session.v*.jsonl.zstd')
    path = max(files, key=lambda p: int(p.name.split('.')[1][1:]), default=None)
    if path:
        info = path.stat()
        version = f'{info.st_ino}-{info.st_size}-{info.st_mtime_ns}'
        if version != sys.argv[2]:
            with path.open('rb') as stream:
                stream.seek(max(0, info.st_size - 2**21))
                session = stream.read(2**21)
print(json.dumps({'log': text, 'process_running': running, 'version': version,
                  'needs': needs, 'needs_version': needs_version}), flush=True)
sys.stdout.buffer.write(session)
'''


def find_secrets(value):
    if isinstance(value, dict):
        for key, item in value.items():
            if re.search(r'password|secret|token|api.?key', key, re.I) and isinstance(item, str) and item:
                yield item
            else:
                yield from find_secrets(item)
    elif isinstance(value, list):
        for item in value:
            yield from find_secrets(item)


def read_observation(raw, resident, secrets, previous):
    header, _, session = raw.partition(b'\n')
    observation = json.loads(header)
    if observation.get('needs_version') and observation['needs_version'] == previous.get('needs_version'):
        observation['needs'] = previous['needs']
    if observation['version'] and observation['version'] == previous.get('version'):
        observation['calls'] = previous['calls']
    else:
        observation['calls'] = session_calls(session, resident)
        for call in observation['calls']:
            for secret in secrets:
                for field in ('arguments', 'result'):
                    call[field] = call[field].replace(secret, '[redacted]')
        copies = {}
        observation['calls'] = [scrub(item) for call in observation['calls']
                                for item in display_calls(call, copies)][-150:]
    for secret in secrets:
        observation['log'] = observation['log'].replace(secret, '[redacted]')
    return observation


def discover(output):
    """Keep credentials for log filtering separate from the public profiles."""
    agents, secrets = [], {}
    for folder in sorted(output.glob('hnode_*_agent_*')):
        dockerfile = folder / 'Dockerfile'
        if not dockerfile.is_file():
            continue
        contents = dockerfile.read_text()
        match = re.search(r'^COPY ([a-f0-9]{32}) /home/node/emuvista/config\.json$', contents, re.M)
        if not match:
            continue
        configuration = json.loads((folder / match[1]).read_text())
        skills = re.findall(r'^COPY \S+ /home/node/\.agents/skills/([^/]+)/SKILL\.md$', contents, re.M)
        secrets[folder.name] = sorted(set(find_secrets(configuration)), key=len, reverse=True)
        account = configuration['persona'].get('accounts', {}).get('shop', {})
        shop = account.get('instance') or next(iter(configuration['tool_config'].get('shop', {})), 'shop')
        agents.append({**public_profile(configuration, skills), 'service': folder.name, 'shop': shop})
    return agents, secrets


def parse_events(log):
    events = []
    for line in log.splitlines()[-1200:]:
        try:
            event = json.loads(line)
        except (ValueError, TypeError):
            continue
        if isinstance(event, dict) and event.get('event') and event.get('timestamp'):
            # Keep model prompts, private memory and intermediate reasoning out of the API.
            if event['event'] == 'soul_request':
                request = scrub({k: v for k, v in event.items() if k in REQUEST_FIELDS})
                for key in ('input_tokens', 'output_tokens'):
                    if isinstance(event.get(key), int):
                        request[key] = event[key]
                events.append(request)
                continue
            if str(event['event']).startswith('soul_'):
                event = {key: value for key, value in event.items() if key in SOUL_FIELDS}
            events.append(scrub(event))
    # Retain only the current process run when a log contains multiple runs.
    run = next((event['run_id'] for event in reversed(events) if event.get('run_id')), None)
    if run:
        events = [event for event in events if event.get('run_id') == run]
    return events


def summarize(metadata, container, observation=None, error=None):
    observation = observation or {}
    calls = observation.get('calls', []).copy()
    events = []
    phase, terminal, last_error = 'starting', None, None
    cycle, reply, rest_reason, wake_at = None, '', '', None
    latest = {}
    requests = {}
    step = {}
    for event in parse_events(observation.get('log', '')):
        kind = event['event']
        if kind == 'soul_request':
            key = event['request_id']
            if key not in requests:
                requests[key] = {} if event.get('background') else step.copy()
            requests[key].update(event)
            continue
        latest = event
        if kind == 'tool_call':
            calls.append(event)
            continue

        events.append(event)
        cycle = event.get('cycle', cycle)
        if kind == 'soul_observing':
            step = {k: event.get(k) for k in ('observation_id', 'turn', 'step')}
            phase, wake_at, rest_reason, last_error = 'deciding', None, '', None
        elif kind == 'soul_updated':
            phase, last_error = 'running', None
        elif kind == 'soul_decision':
            # An action is only underway once the framework opens a turn.
            phase = 'ready' if event['decision'] == 'act' else 'resting'
            rest_reason = 'Waiting for the next observation' if phase == 'resting' else ''
            wake_at, last_error = None, None
        elif kind == 'soul_error':
            phase, last_error = 'decision_failed', event['error']
        elif kind in ('waking', 'moment_completed'):
            phase, wake_at, rest_reason = 'running', None, ''
            if kind == 'moment_completed':
                last_error = None
                reply = event.get('message', '')
        elif kind in ('resting', 'recovering'):
            phase = kind
            rest_reason, wake_at = event.get('reason', ''), event.get('wake_at')
        elif kind == 'moment_failed':
            last_error = event['error']
        elif kind == 'run_failed':
            terminal, last_error = 'failed', event['error']
        elif kind == 'run_finished':
            terminal = 'completed'

    container_state = container.get('State', 'not_created')
    if error:
        status = 'unavailable'
    elif container_state != 'running':
        status = {'not_created': 'not_started', 'created': 'not_started',
                  'restarting': 'starting', 'paused': 'container_paused'}.get(container_state, 'stopped')
    elif observation.get('process_running'):
        status = phase
    elif terminal:
        status = terminal
    elif observation.get('log'):
        status = 'failed'
        last_error = last_error or 'Process ended before emitting a completion event. Inspect the local startup log.'
    else:
        status = 'starting'
    networks = container.get('NetworkSettings', {}).get('Networks', {})
    address = next((net['IPAddress'] for net in networks.values() if net.get('IPAddress')), None)
    if not address:
        name = next(iter(container.get('Names', [])), '')
        match = re.search(r'\b(?:[0-9]{1,3}\.){3}[0-9]{1,3}\b', name)
        address = match[0] if match else None
    return {**metadata, 'status': status, 'container_state': container_state, 'address': address,
            'needs': observation.get('needs'),
            'model_requests': list(requests.values())[-100:],
            'sales': paid_orders(calls, metadata.get('shop', 'shop')),
            'run_id': latest.get('run_id'), 'last_update': latest.get('timestamp'),
            'cycle': cycle, 'rest_reason': rest_reason, 'wake_at': wake_at,
            'events': events[-150:], 'reply': reply, 'error': error or last_error,
            'calls': calls[-150:], 'tool_count': len(calls),
            'failure_count': sum(call['status'] in ('denied', 'error') for call in calls)}


class DockerConnection(HTTPConnection):
    def __init__(self, socket_path, timeout):
        super().__init__('localhost', timeout=timeout)
        self.socket_path = socket_path

    def connect(self):
        self.sock = socket.socket(socket.AF_UNIX)
        self.sock.settimeout(self.timeout)
        self.sock.connect(self.socket_path)


def docker_cgroups():
    """Find Docker's systemd and cgroupfs container directories."""
    if not (CGROUP_ROOT / 'cgroup.controllers').is_file():
        raise RuntimeError('Resource sampling requires Linux cgroup v2 on the Docker host.')

    groups = {}
    for parent, directories, _ in os.walk(CGROUP_ROOT):
        for name in directories[:]:
            match = DOCKER_CGROUP.fullmatch(name)
            if match:
                groups[match[1] or match[2]] = Path(parent) / name
                directories.remove(name)
    return groups


def cgroup_usage(path):
    """Read cumulative CPU time and memory using Docker's Linux CLI convention."""
    inode = path.stat().st_ino
    cpu = dict(line.split() for line in (path / 'cpu.stat').read_text().splitlines())
    memory = int((path / 'memory.current').read_text())
    stats = dict(line.split() for line in (path / 'memory.stat').read_text().splitlines())
    inactive = int(stats.get('inactive_file', 0))
    return inode, int(cpu['usage_usec']), memory - inactive if inactive < memory else memory


class Observer:
    def __init__(self, output):
        self.output = Path(output).resolve()
        self.agents, self.secrets = discover(self.output)
        if not self.agents:
            raise ValueError(
                'No compiled agents found. Run python3 virtual_world_with_agents.py first, or specify --output.')
        endpoint = self.docker('context', 'inspect', '--format', '{{.Endpoints.docker.Host}}').decode().strip()
        scheme, _, self.socket_path = endpoint.partition('://')
        if scheme != 'unix' or not self.socket_path:
            raise ValueError('E99 Monitor requires a local Docker Unix socket.')
        self.lock = threading.Lock()
        self.observations = {}
        self.collectors = {}
        self.stop = threading.Event()
        self.resources = None
        self.resource_inventory = {}
        self.inventory_updated = None
        self.host_cgroups = set()
        self.cpu_samples = {}
        self.snapshot = {'updated': None, 'error': None,
                         'agents': [summarize(a, {}) for a in self.agents]}

    def docker(self, *args, timeout=10):
        command = ['docker', *args]
        result = subprocess.run(command, cwd=self.output, capture_output=True, timeout=timeout)
        if result.returncode:
            raise RuntimeError(
                scrub(result.stderr.decode(errors='replace').strip()[-350:]) or 'Docker observation command failed')
        return result.stdout

    def list_containers(self, *, agents=False):
        labels = [f'{PROJECT_DIR_LABEL}={self.output}']
        if agents:
            labels.append(AGENT_ID_LABEL)
        filters = {'label': labels} if agents else {'label': labels, 'status': ['running']}
        query = urlencode({'all': int(agents), 'filters': json.dumps(filters)})
        connection = DockerConnection(self.socket_path, timeout=10 if agents else 20)
        try:
            connection.request('GET', '/containers/json?' + query)
            with connection.getresponse() as response:
                if response.status != 200:
                    raise RuntimeError(f'Docker container lookup returned HTTP {response.status}.')
                return json.load(response)
        finally:
            connection.close()

    def collect(self, agent, container, previous):
        directory = container['Labels'][AGENT_LABEL + 'state-directory']
        user = ['--user', 'node'] if agent['framework'] == 'dsh' else []
        # Killing the Docker CLI on timeout leaves its in-container process running.
        raw = self.docker('exec', *user, container['Id'], 'python3', '-I', '-S', '-c',
                          COLLECT, directory, previous.get('version', ''), previous.get('needs_version', ''), timeout=None)
        return read_observation(raw, agent['name'], self.secrets[agent['service']], previous)

    def start_collection(self, agent, container):
        key = container['Id']
        if key in self.collectors:
            return
        future = self.collectors[key] = Future()
        previous = self.observations.get(agent['service'], {})

        def read():
            try:
                future.set_result(self.collect(agent, container, previous))
            except Exception as error:
                future.set_exception(error)

        threading.Thread(target=read, daemon=True).start()

    def refresh(self):
        try:
            current, secrets = discover(self.output)
            if current:
                self.agents, self.secrets = current, secrets
            containers = {item['Labels'][SERVICE_LABEL]: item for item in self.list_containers(agents=True)}
            running = {c['Id'] for c in containers.values() if c['State'] == 'running'}
            self.collectors = {k: v for k, v in self.collectors.items() if k in running}
            for agent in self.agents:
                container = containers.get(agent['service'])
                if container and container['Id'] in running:
                    self.start_collection(agent, container)

            # Poll existing work instead of starting another exec for a blocked resident.
            wait(self.collectors.values(), timeout=2)
            agents = []
            for agent in self.agents:
                service = agent['service']
                container = containers.get(service, {})
                future = self.collectors.get(container.get('Id'))
                problem = None
                if future and not future.done():
                    problem = 'Still reading this resident. Showing the last available data.'
                elif future:
                    del self.collectors[container['Id']]
                    try:
                        self.observations[service] = future.result()
                    except (OSError, ValueError, RuntimeError, zstandard.ZstdError) as error:
                        problem = str(error)
                agents.append(summarize(agent, container, self.observations.get(service), error=problem))
            error = None
        except (OSError, ValueError, KeyError, RuntimeError, HTTPException) as exception:
            error = 'Docker status lookup timed out. Observation will retry.' if isinstance(
                exception, TimeoutError) else str(exception)
            agents = [summarize(agent, {}, self.observations.get(agent['service']),
                                error='Docker status unavailable') for agent in self.agents]
        with self.lock:
            self.snapshot = {'updated': datetime.now(timezone.utc).isoformat(),
                             'error': error, 'agents': agents}

    def watch(self):
        while not self.stop.is_set():
            self.refresh()
            self.stop.wait(2)

    def sample_resources(self):
        groups = docker_cgroups()
        group_ids = set(groups)
        if (self.inventory_updated is None or group_ids != self.host_cgroups
                or monotonic() - self.inventory_updated >= 60):
            self.resource_inventory = {
                item['Id']: item['Labels'][SERVICE_LABEL] for item in self.list_containers()
            }
            self.host_cgroups = group_ids
            self.inventory_updated = monotonic()

        running = self.resource_inventory
        containers = []
        samples = {}
        sampled_at = monotonic()
        for container_id, service in running.items():
            if container_id not in groups:
                continue
            try:
                inode, usage, memory = cgroup_usage(groups[container_id])
            except (OSError, ValueError, KeyError):
                continue
            previous = self.cpu_samples.get(container_id)
            cpu = None
            if previous:
                previous_inode, previous_usage, previous_time = previous
                if inode == previous_inode and usage >= previous_usage and sampled_at > previous_time:
                    cpu = round((usage - previous_usage) / (sampled_at - previous_time) / 10000, 2)
            samples[container_id] = (inode, usage, sampled_at)
            containers.append({'service': service, 'cpu_percent': cpu, 'memory_bytes': memory})
        self.cpu_samples = samples
        cpu_values = [item['cpu_percent'] for item in containers if item['cpu_percent'] is not None]
        return {
            'running': len(running),
            'cpu_percent': round(sum(cpu_values), 2) if cpu_values or not running else None,
            'memory_bytes': sum(item['memory_bytes'] for item in containers),
            'containers': containers,
            'error': 'No container cgroup counters are accessible on this host.' if running and not containers else None,
        }

    def watch_resources(self):
        while not self.stop.is_set():
            try:
                resources = self.sample_resources()
            except (OSError, ValueError, KeyError, RuntimeError, HTTPException) as error:
                resources = {'error': scrub(str(error)) if isinstance(error, RuntimeError)
                             else 'Container resource usage is unavailable. Sampling will retry.'}
            resources['updated'] = datetime.now(timezone.utc).isoformat()
            with self.lock:
                self.resources = resources
            self.stop.wait(10)

    def state(self):
        with self.lock:
            return {**self.snapshot, 'resources': self.resources}


def make_handler(observer):
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            try:
                host = urlsplit('http://' + self.headers.get('Host', '')).hostname
            except ValueError:
                host = None
            if host not in ('127.0.0.1', 'localhost', '::1'):
                self.send_error(403)
                return
            path = urlsplit(self.path).path
            if path == '/api/state':
                data = json.dumps(observer.state(), allow_nan=False).encode()
                content_type = 'application/json'
            elif path in ('/', '/app.js', '/style.css'):
                name = {'/': 'index.html', '/app.js': 'app.js', '/style.css': 'style.css'}[path]
                data = (HERE / 'dashboard' / name).read_bytes()
                content_type = {'/': 'text/html', '/app.js': 'text/javascript',
                                '/style.css': 'text/css'}[path]
            else:
                self.send_error(404)
                return
            self.send_response(200)
            self.send_header('Content-Type', content_type + '; charset=utf-8')
            self.send_header('Content-Length', str(len(data)))
            self.send_header('Cache-Control', 'no-store')
            self.send_header('X-Content-Type-Options', 'nosniff')
            self.send_header('Content-Security-Policy',
                             "default-src 'self'; connect-src 'self'; style-src 'self'; script-src 'self'; frame-ancestors 'none'")
            self.end_headers()
            try:
                self.wfile.write(data)
            except (BrokenPipeError, ConnectionResetError):
                pass  # The dashboard was closed or refreshed during a response.

        def log_message(self, *args):
            pass
    return Handler


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, default=HERE / 'output')
    parser.add_argument('--port', type=int, default=8090)
    args = parser.parse_args()
    if not 1 <= args.port <= 65535:
        parser.error('port must be between 1 and 65535')
    try:
        observer = Observer(args.output)
    except (OSError, ValueError, RuntimeError, subprocess.TimeoutExpired) as error:
        parser.error(str(error))
    try:
        server = ThreadingHTTPServer(('127.0.0.1', args.port), make_handler(observer))
    except OSError as error:
        if error.errno == errno.EADDRINUSE:
            parser.error(
                f'Port {args.port} is already in use. Stop the existing listener or choose another port with --port, for example --port 8091.')
        parser.error(str(error))
    worker = threading.Thread(target=observer.watch, daemon=True)
    resource_worker = threading.Thread(target=observer.watch_resources, daemon=True)
    worker.start()
    resource_worker.start()
    print(f'Agent dashboard: http://localhost:{args.port}', flush=True)
    print('Read-only observation. Press Ctrl+C to close the dashboard; agents keep running.', flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        observer.stop.set()
        server.server_close()
        worker.join(timeout=12)
        resource_worker.join(timeout=12)


if __name__ == '__main__':
    main()

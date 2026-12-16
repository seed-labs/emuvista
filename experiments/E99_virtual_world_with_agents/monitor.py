#!/usr/bin/env python3
"""Read-only, host-side observer for the E99 Compose project."""

import argparse
import errno
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from http.client import HTTPConnection, HTTPException
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import inspect
import math
import os
from pathlib import Path
import re
import socket
import subprocess
import threading
from time import monotonic
from urllib.parse import urlencode, urlsplit

HERE = Path(__file__).resolve().parent
PROJECT_DIR_LABEL = 'com.docker.compose.project.working_dir'
SERVICE_LABEL = 'com.docker.compose.service'
AGENT_LABEL = 'org.seedsecuritylabs.seedemu.meta.org.emuvista.agent.'
AGENT_ID_LABEL = AGENT_LABEL + 'id'
CGROUP_ROOT = Path('/sys/fs/cgroup')
DOCKER_CGROUP = re.compile(r'docker-([a-f0-9]{64})\.scope|([a-f0-9]{64})')


def scrub(value, secrets=()):
    """Keep complete business observations while removing authentication material."""
    if isinstance(value, dict):
        return {key: '[redacted]' if re.search(r'password|secret|token|api.?key|otp|^authorization$|authorization.?code', key, re.I)
                else scrub(item, secrets) for key, item in value.items()}
    if isinstance(value, list):
        return [scrub(item, secrets) for item in value]
    if isinstance(value, str):
        for secret in sorted(secrets, key=len, reverse=True):
            value = value.replace(secret, '[redacted]')
        value = re.sub(r'\bsk-[A-Za-z0-9_-]+', '[redacted]', value)
        value = re.sub(r'(?i)\b(Bearer|Basic)\s+\S+', r'\1 [redacted]', value)
        return re.sub(r'(?i)(\b(?:verification|security|login|one[- ]time)\s+code\s*(?:is\s*)?[:：]?\s*)([a-z0-9]{4,12})\b',
                      r'\1[redacted]', value)
    if isinstance(value, float) and not math.isfinite(value):
        return None
    return value


def paid_orders(log, shop='shop'):
    """Observe buyer-confirmed purchases without asking sellers to query sales."""
    orders = {}
    for line in log.splitlines():
        try:
            event = json.loads(line)
        except (ValueError, TypeError):
            continue
        if (not isinstance(event, dict) or event.get('event') != 'tool_finished'
                or event.get('status') != 'success'
                or event.get('tool') not in ('shop.pay', 'shop.orders')):
            continue
        result = event.get('result')
        if not isinstance(result, dict):
            continue
        payment = result.get('payment') or {}
        for order in result.get('orders', []):
            if not isinstance(order, dict) or order.get('paid') is not True or not order.get('id'):
                continue
            checkout = order.get('checkout')
            receipt = payment if checkout and payment.get('id') == checkout else {}
            instance = receipt.get('merchant', shop)
            key = checkout or f'{instance}:{order["id"]}'
            previous = orders.get(key, {})
            sellers = [item['label'] for item in receipt.get('allocations', []) if item.get('label')]
            orders[key] = {
                'id': order['id'], 'checkout': checkout, 'shop': instance,
                'buyer': order.get('buyer'), 'paid': True,
                'title': ', '.join(item['title'] for item in order.get('items', [])),
                'amountMinor': order.get('amountMinor'), 'currency': order.get('currency'),
                'sellers': sellers or previous.get('sellers', []),
                'observed_at': previous.get('observed_at') or event.get('timestamp'),
            }
    return list(orders.values())[-30:]


def public_profile(configuration):
    """Expose identities and provider names, leaving connection secrets local."""
    persona = configuration.get('persona', {})
    return {'name': configuration['identity'],
            'display_name': persona.get('name', configuration['identity']),
            'tools': configuration.get('skills', configuration.get('allowed_tools', [])),
            'description': persona.get('background', persona.get('task', '')),
            'mode': persona.get('mode', 'legacy'),
            'framework': configuration.get('framework', {}).get('name', 'langchain'),
            'providers': [{'namespace': namespace, 'id': identity,
                           'name': settings.get('name', identity)}
                          for namespace, providers in configuration.get('tool_config', {}).items()
                          for identity, settings in providers.items()]}


# Read local events and public persona fields; never framework memory.
# Credentials are used for redaction inside the container and never exported.
COLLECT = ('import json, math, re\n' + inspect.getsource(scrub)
           + inspect.getsource(paid_orders) + inspect.getsource(public_profile)) + r'''

import fcntl, glob, json, pathlib, socket, struct, sys
p = pathlib.Path(sys.argv[1]).with_name('agent.log')
text = ''
modified = None
if p.is_file():
    modified = p.stat().st_mtime
    with p.open('rb') as f:
        offset = max(0, p.stat().st_size - 2097152)
        f.seek(offset)
        if offset:
            f.readline()
        text = f.read(2097152).decode(errors='replace')
configuration = {}
profile = {}
try:
    configuration = json.loads(pathlib.Path('/etc/emuvista-agent/config.json').read_text())
    profile = public_profile(configuration)
except (OSError, ValueError, KeyError):
    pass
entrypoint = configuration.get('framework', {}).get(
    'entrypoint', '/opt/emuvista-agent/framework/main.py').encode()
running = False
for path in glob.glob('/proc/[0-9]*/cmdline'):
    try:
        parts = pathlib.Path(path).read_bytes().split(b'\0')
        if entrypoint in parts:
            running = True
            break
    except (OSError, PermissionError):
        pass
address = None
for _, interface in socket.if_nameindex():
    if interface == 'lo':
        continue
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            address = socket.inet_ntoa(fcntl.ioctl(
                s.fileno(), 0x8915, struct.pack('256s', interface.encode()[:15]))[20:24])
        break
    except OSError:
        pass
secrets = set()


def find_secrets(value):
    if isinstance(value, dict):
        for key, item in value.items():
            if re.search(r'password|secret|token|api.?key', key, re.I) and isinstance(item, str) and item:
                secrets.add(item)
            else:
                find_secrets(item)
    elif isinstance(value, list):
        for item in value:
            find_secrets(item)


find_secrets(configuration.get('persona', {}))
find_secrets(configuration.get('tool_config', {}))
account = configuration.get('persona', {}).get('accounts', {}).get('shop', {})
shop = account.get('instance') or next(iter(configuration.get('tool_config', {}).get('shop', {})), 'shop')
sales = paid_orders(text, shop)
for secret in sorted(secrets, key=len, reverse=True):
    text = text.replace(secret, '[redacted]')
print(json.dumps({'log': text, 'modified': modified,
                  'sales': scrub(sales, secrets), 'process_running': running, 'address': address, 'profile': profile}))
'''


def discover(output):
    """Read only public metadata from compiler-staged agent configuration."""
    agents = []
    for folder in sorted(output.glob('hnode_*_agent_*')):
        dockerfile = folder / 'Dockerfile'
        if not dockerfile.is_file():
            continue
        match = re.search(r'^COPY ([a-f0-9]{32}) /etc/emuvista-agent/config\.json$',
                          dockerfile.read_text(), re.M)
        if not match:
            continue
        configuration = json.loads((folder / match[1]).read_text())
        agents.append({**public_profile(configuration), 'service': folder.name})
    return agents


def parse_events(log):
    events = []
    for line in log.splitlines()[-1200:]:
        try:
            event = json.loads(line)
        except (ValueError, TypeError):
            continue
        if isinstance(event, dict):
            events.append(scrub(event))
    # Retain only the current process run when a log contains multiple runs.
    run = next((event['run_id'] for event in reversed(events) if event.get('run_id')), None)
    if run:
        events = [event for event in events if event.get('run_id') == run]
    return events[-500:]


def _time(value):
    try:
        parsed = datetime.fromisoformat(value.replace('Z', '+00:00'))
        return parsed.astimezone(timezone.utc) if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)
    except (ValueError, AttributeError, TypeError):
        return None


def summarize(metadata, container, observation=None, error=None):
    observation = observation or {}
    metadata = {**metadata, **scrub(observation.get('profile', {}))}
    events = parse_events(observation.get('log', ''))
    calls, active = {}, {}
    phase, terminal, last_error, reply, round_number = 'starting', None, None, '', None
    cycle, intention, rest_reason, wake_at = None, '', '', None
    for index, event in enumerate(events):
        kind = event.get('event')
        if 'round' in event:
            round_number = event['round']
        if 'cycle' in event:
            cycle = event['cycle']
        if 'intention' in event:
            intention = event['intention']
        if kind == 'run_started':
            calls.clear()
            active.clear()
            terminal = None
        if kind in ('starting', 'waiting', 'paused', 'round_started', 'round_completed', 'readiness_timeout'):
            phase = {'round_started': 'running', 'round_completed': 'running',
                     'readiness_timeout': 'running'}.get(kind, kind)
        if kind in ('waking', 'moment_completed'):
            phase, wake_at, rest_reason = 'running', None, ''
            if kind == 'moment_completed':
                last_error = None
        if kind in ('resting', 'recovering'):
            phase = kind
            rest_reason, wake_at = event.get('reason', ''), event.get('wake_at')
        if event.get('message'):
            reply = event['message']
        if kind in ('round_failed', 'moment_failed', 'run_failed') or (event.get('error') and kind != 'notification_failed'):
            last_error = event.get('error', 'Agent execution failed')
        if kind == 'run_failed' or event.get('status') == 'failed':
            terminal = 'failed'
        if event.get('status') == 'complete':
            terminal = 'completed'
        if kind == 'tool_started':
            identifier = event.get('call_id', str(index))
            call = {'id': identifier, 'tool': event.get('tool'), 'status': 'running',
                    'timestamp': event.get('timestamp'), 'arguments': event.get('arguments', {}),
                    'detail_version': event.get('detail_version', 1), 'arguments_source': 'event',
                    'source': event.get('source', 'agent')}
            calls[identifier] = active[identifier] = call
        elif kind in ('tool_finished', 'tool_failed'):
            identifier = event.get('call_id', str(index))
            call = calls.setdefault(identifier, {'id': identifier, 'tool': event.get('tool')})
            timestamp = call.get('timestamp')
            if not timestamp:
                finished = _time(event.get('timestamp'))
                timestamp = (finished - timedelta(milliseconds=event.get('duration_ms')
                             or 0)).isoformat() if finished else None
            call.update(status=event.get('status', 'error' if kind == 'tool_failed' else 'success'),
                        source=event.get('source', call.get('source', 'agent')),
                        timestamp=timestamp,
                        finished_at=event.get('timestamp'),
                        duration_ms=event.get('duration_ms'), result=event.get('result'),
                        summary=event.get('summary'), result_source='event' if event.get('detail_version') == 2 else 'summary',
                        detail_version=event.get('detail_version', call.get('detail_version', 1)),
                        error=event.get('error'))
            active.pop(identifier, None)
        elif kind == 'tool':  # Existing E99 images report completion only.
            phase = 'running'
            calls['legacy-' + str(index)] = {'id': 'legacy-' + str(index), 'tool': event.get('tool'),
                                             'status': event.get('status', 'success'),
                                             'timestamp': event.get('timestamp'), 'error': event.get('error')}
    container_state = container.get('State', 'not_created')
    if error:
        status = 'unavailable'
    elif container_state != 'running':
        status = {'not_created': 'not_started', 'created': 'not_started',
                  'restarting': 'starting', 'paused': 'container_paused'}.get(container_state, 'stopped')
    elif observation.get('process_running'):
        status = 'calling_tool' if active else phase
    elif terminal:
        status = terminal
    elif observation.get('log'):
        status = 'failed'
        last_error = last_error or 'Process ended before emitting a completion event. Inspect the local startup log.'
    else:
        status = 'starting'
    if container_state != 'running' or status in ('failed', 'stopped', 'completed', 'not_started', 'unavailable'):
        for call in active.values():
            call['status'] = 'unknown' if status == 'unavailable' else 'suspended' if container_state == 'paused' else 'interrupted'
        active = {}
    address = observation.get('address')
    if not address:
        name = next(iter(container.get('Names', [])), '')
        match = re.search(r'\b(?:[0-9]{1,3}\.){3}[0-9]{1,3}\b', name)
        address = match[0] if match else None
    latest = events[-1] if events else {}
    return {**metadata, 'status': status, 'container_state': container_state, 'address': address,
            'sales': scrub(observation.get('sales', [])),
            'round': round_number, 'last_update': latest.get('timestamp'),
            'cycle': cycle, 'intention': intention, 'rest_reason': rest_reason, 'wake_at': wake_at,
            'run_id': latest.get('run_id'), 'detailed_events': any(e.get('run_id') for e in events),
            'active_tools': list(active.values()), 'calls': list(calls.values())[-150:],
            'events': events[-150:], 'reply': reply, 'error': error or last_error,
            'waiting_for': latest.get('services', []) if phase == 'waiting' else [],
            'tool_count': len(calls),
            'failure_count': sum(c['status'] in ('error', 'denied', 'interrupted') for c in calls.values())}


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
        self.agents = discover(self.output)
        if not self.agents:
            raise ValueError(
                'No compiled agents found. Run python3 virtual_world_with_agents.py first, or specify --output.')
        endpoint = self.docker('context', 'inspect', '--format', '{{.Endpoints.docker.Host}}').strip()
        scheme, _, self.socket_path = endpoint.partition('://')
        if scheme != 'unix' or not self.socket_path:
            raise ValueError('E99 Monitor requires a local Docker Unix socket.')
        self.lock = threading.Lock()
        self.observations = {}
        self.stop = threading.Event()
        self.resources = None
        self.resource_inventory = {}
        self.inventory_updated = None
        self.host_cgroups = set()
        self.cpu_samples = {}
        self.snapshot = {'updated': None, 'error': None,
                         'agents': [summarize(a, {}) for a in self.agents]}

    def docker(self, *args):
        command = ['docker', *args]
        result = subprocess.run(command, cwd=self.output, text=True,
                                capture_output=True, timeout=10)
        if result.returncode:
            raise RuntimeError(
                scrub(result.stderr.strip()[-350:]) or 'Docker observation command failed')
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

    def refresh(self):
        try:
            current = discover(self.output)
            if current:
                self.agents = current
            containers = {item['Labels'][SERVICE_LABEL]: item for item in self.list_containers(agents=True)}

            def collect(agent):
                container = containers.get(agent['service'], {})
                if container.get('State') != 'running':
                    return summarize(agent, container, self.observations.get(agent['service']))
                try:
                    state_directory = container['Labels'][AGENT_LABEL + 'state-directory']
                    raw = self.docker('exec', container['Id'],
                                      'python3', '-c', COLLECT, state_directory)
                    observation = json.loads(raw)
                    self.observations[agent['service']] = observation
                    return summarize(agent, container, observation)
                except subprocess.TimeoutExpired:
                    return summarize(agent, container, self.observations.get(agent['service']),
                                     error='Timed out reading agent status. Observation will retry.')
                except (OSError, ValueError, RuntimeError) as error:
                    return summarize(agent, container, self.observations.get(agent['service']), error=str(error))

            with ThreadPoolExecutor(max_workers=min(8, len(self.agents))) as pool:
                agents = list(pool.map(collect, self.agents))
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
            self.wfile.write(data)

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

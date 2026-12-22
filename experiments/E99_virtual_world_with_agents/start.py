#!/usr/bin/env python3
"""Start the compiled world, residents and local Play when EmuVistaSim is enabled."""

import argparse
from http.server import ThreadingHTTPServer
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import time

import yaml
from dotenv import dotenv_values

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))

from emuvista.services.EmuVistaSim.plugins.play.background import READY_FD, announce_ready, manage
from emuvista.services.EmuVistaSim.plugins.play.deployment import SIM, project_name

AGENT_LABEL = 'org.seedsecuritylabs.seedemu.meta.org.emuvista.agent.'

RESET_DATA = '''import json
import pathlib
import shutil
import sys

for name in json.loads(sys.argv[1]):
    directory = pathlib.Path(name)
    for child in directory.iterdir():
        if child.is_dir() and not child.is_symlink():
            shutil.rmtree(child)
        else:
            child.unlink()
'''


class Startup:
    def __init__(self, output, timeout=1800):
        self.output = Path(output).resolve()
        self.timeout = timeout
        self.compose_files = ['docker-compose.yml']
        self.configuration = json.loads(self.compose('config', '--format', 'json'))
        services = self.configuration['services']
        self.agents = [name for name, service in services.items()
                       if AGENT_LABEL + 'id' in service.get('labels', {})]
        if not self.agents:
            raise RuntimeError(
                'No compiled agents found. Run python3 virtual_world_with_agents.py first.')
        self.initializers = {name for name, service in services.items()
                             if service.get('labels', {}).get('org.emuvista.component') == 'initialize'}
        for service in services.values():
            self.initializers.update(name for name, dependency in service.get('depends_on', {}).items()
                                     if dependency.get('condition') == 'service_completed_successfully')
        self.infrastructure = [name for name, service in services.items()
                               if name not in self.agents
                               and not service.get('build', {}).get('dockerfile', '').startswith('dummies/')]

        deployments = [json.loads(path.read_text())
                       for path in self.output.glob('*/deployment.json')]
        roots = {Path(item['state_path']).resolve(): item['persistent'] for item in deployments}
        state_label = 'org.seedsecuritylabs.seedemu.meta.org.emuvista.state-'
        for service in services.values():
            labels = service.get('labels', {})
            if state_label + 'path' in labels:
                roots[Path(labels[state_label + 'path']).resolve()] = labels[state_label + 'persistent'] == 'true'

        self.runtime_data = {}
        for service in services.values():
            for volume in service.get('volumes', []):
                if volume['type'] == 'bind' and not volume.get('read_only'):
                    source = Path(volume['source']).resolve()
                    if source.parent in roots:
                        self.runtime_data[source] = roots[source.parent]

        agent_labels = services[self.agents[0]]['labels']
        state_root = agent_labels.get(AGENT_LABEL + 'state-root')
        state = Path(state_root) if state_root else next(
            (path.parent for path, persistent in roots.items() if persistent), None)
        self.agent_state = []
        self.state_mounts = {}
        if state:
            for name in self.agents:
                labels = services[name]['labels']
                source = state / 'agents' / labels[AGENT_LABEL + 'id']
                self.agent_state.append(source)
                self.state_mounts[name] = {'volumes': [{
                    'type': 'bind', 'source': str(source),
                    'target': labels[AGENT_LABEL + 'state-directory'],
                    'bind': {'create_host_path': False},
                }]}

    def compose(self, *arguments, timeout=120, progress=False, env=None):
        files = [argument for path in self.compose_files for argument in ('-f', path)]
        try:
            result = subprocess.run(['docker', 'compose', *files, *arguments], cwd=self.output,
                                    text=True, capture_output=not progress, timeout=timeout,
                                    stdin=subprocess.DEVNULL, env=env)
        except subprocess.TimeoutExpired:
            raise RuntimeError(
                f'Docker Compose {arguments[0]} timed out after {timeout} seconds. '
                'Inspect docker compose ps --all and the startup logs in output; '
                'containers already started are left running.') from None
        if result.returncode:
            raise RuntimeError((result.stderr or '').strip()[-1200:] or
                               'Docker Compose failed; inspect the startup output above.')
        return result.stdout

    def status(self):
        rows = [json.loads(line) for line in self.compose(
            'ps', '--all', '--format', '{{json .}}').splitlines()]
        return {row['Service']: row for row in rows}

    def prepare_data(self, reset=False):
        reset_paths = [path for path, persistent in self.runtime_data.items()
                       if reset and not persistent]
        paths = list(dict.fromkeys(reset_paths + self.agent_state))
        if not paths:
            return
        for path in paths:
            if path.is_symlink():
                raise RuntimeError('Runtime data cannot be a symbolic link')
            path.mkdir(parents=True, exist_ok=True, mode=0o700 if path in self.agent_state else 0o755)
        if self.state_mounts:
            override = 'docker-compose.agents.yml'
            (self.output /
             override).write_text(yaml.safe_dump({'services': self.state_mounts}, sort_keys=False))
            self.compose_files.append(override)

        if not reset_paths:
            print('Using saved application data and resident memory.', flush=True)
            return

        name = self.agents[0]
        image = self.configuration['services'][name].get(
            'image') or self.configuration['name'] + '-' + name
        command = ['docker', 'run', '--rm', '--pull', 'never', '--network', 'none',
                   '--entrypoint', 'python3']
        targets = {path: '/runtime/' + str(index) for index, path in enumerate(reset_paths)}
        for path, target in targets.items():
            command.extend(['--mount', 'type=bind,source=' + str(path) + ',target=' + target])
        command.extend([image, '-c', RESET_DATA, json.dumps(list(targets.values()))])
        result = subprocess.run(command, cwd=self.output, text=True, capture_output=True,
                                timeout=self.timeout, stdin=subprocess.DEVNULL)
        if result.returncode:
            raise RuntimeError(result.stderr.strip()[-1200:] or 'Runtime data preparation failed')
        print('Starting a fresh world: temporary application data cleared; initial configuration retained.', flush=True)

    def pending(self, rows):
        pending = []
        for name in self.infrastructure:
            row = rows.get(name, {})
            state = row.get('State', 'not_created')
            if name in self.initializers:
                if state == 'exited':
                    if row.get('ExitCode') != 0:
                        raise RuntimeError(
                            name + ' failed; inspect its Compose logs before starting residents')
                else:
                    pending.append(name)
            elif state != 'running' or row.get('Health', '') not in ('', 'healthy'):
                if state in ('exited', 'dead'):
                    raise RuntimeError(
                        name + ' stopped; inspect its Compose logs before starting residents')
                pending.append(name)
        return pending

    def wait(self):
        deadline = time.monotonic() + self.timeout
        while True:
            pending = self.pending(self.status())
            if not pending:
                print('Infrastructure ready: initializers completed and services healthy.', flush=True)
                return
            message = 'Waiting for infrastructure: ' + ', '.join(pending)
            if time.monotonic() >= deadline:
                raise RuntimeError(
                    'Infrastructure readiness timed out. No residents were started. ' + message)
            print(message, flush=True)
            time.sleep(min(5, max(0, deadline - time.monotonic())))

    def run(self, infrastructure_only=False, agents_only=False):
        rows = self.status()
        active = [name for name in self.agents if rows.get(name, {}).get('State') == 'running']
        if active:
            raise RuntimeError('Residents are already running. Use docker compose down before starting the world again: '
                               + ', '.join(active))
        # Check before clearing data. A remote Docker daemon has its own bridge settings.
        bridge = Path('/proc/sys/net/bridge/bridge-nf-call-iptables')
        if not agents_only and bridge.is_file() and bridge.read_text().strip() == '1':
            host = subprocess.check_output(['docker', 'info', '--format', '{{.Name}}'],
                                           text=True, timeout=30).strip()
            if host == socket.gethostname():
                raise RuntimeError(
                    'Docker host bridge filtering is enabled. It can block DNS and mail between ASes, '
                    'stalling bank and shop initialization. On the simulation host, run '
                    'sudo sysctl -w net.bridge.bridge-nf-call-iptables=0 and retry. '
                    'This affects all bridges on that host.')
        self.prepare_data(reset=not agents_only and not rows)
        if not agents_only:
            print('Starting infrastructure; resident containers remain stopped.', flush=True)
            self.compose('up', '-d', '--no-build', '--pull', 'never',
                         *self.infrastructure, timeout=self.timeout, progress=True)
        self.wait()
        if not infrastructure_only:
            print('Starting residents after successful readiness checks.', flush=True)
            environment = dict(os.environ)
            if 'LLM_API_KEY' not in environment:
                settings = dotenv_values(HERE / '.env', interpolate=False)
                environment['LLM_API_KEY'] = settings.get('LLM_API_KEY') or ''
            self.compose('up', '-d', '--no-build', '--pull', 'never',
                         '--no-deps', *self.agents, timeout=120, progress=True, env=environment)
        else:
            print('Residents remain stopped. Start them with: python3 start.py --agents-only', flush=True)


def serve_play(output, port, name):
    from emuvista.services.EmuVistaSim.plugins.physical_world import online_play
    from emuvista.services.EmuVistaSim.plugins.play.client import SimConnection
    from emuvista.services.EmuVistaSim.plugins.play.compose import Compose

    if not (output / 'sim').is_dir():
        raise RuntimeError('Play requires a world compiled with EmuVistaSim.')
    services = Compose(output / 'docker-compose.yml').services()
    handler = online_play(output, services, HERE / '.runtime', name, 'E99')
    with ThreadingHTTPServer(('127.0.0.1', port), handler) as server:
        announce_ready(f'E99 Play → http://127.0.0.1:{port}/')
        # Compose can leave api.sock behind after the simulator stops.
        server.timeout = 3
        next_check = time.monotonic() + server.timeout
        while True:
            server.handle_request()
            if time.monotonic() < next_check:
                continue
            connection = SimConnection(output, timeout=1)
            try:
                connection.connect()
            except (FileNotFoundError, ConnectionRefusedError):
                return
            finally:
                connection.close()
            next_check = time.monotonic() + server.timeout


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, default=HERE / 'output')
    # Mastodon's development server can take several minutes to become healthy.
    parser.add_argument('--timeout', type=int, default=1800)
    group = parser.add_mutually_exclusive_group()
    group.add_argument('--infrastructure-only', action='store_true')
    group.add_argument('--agents-only', action='store_true')
    group.add_argument('--play-only', action='store_true', help='Start Play for an already running world')
    group.add_argument('--stop-play', action='store_true', help='Stop only background Play')
    play = parser.add_mutually_exclusive_group()
    play.add_argument('--no-play', action='store_true', help='Skip the local Play server')
    play.add_argument('--play-port', type=int, default=8088, help='Local Play port (default 8088)')
    parser.add_argument('--name', default='玩家', help='Play name (only the default player has a wallet)')
    parser.add_argument('--foreground', action='store_true', help='With --play-only, serve until Ctrl+C')
    args = parser.parse_args()
    args.output = args.output.expanduser().resolve()
    args.name = args.name.strip()
    if not 1 <= len(args.name) <= 80 or not args.name.isprintable():
        parser.error('name must be 1 to 80 printable characters')
    if args.no_play and (args.play_only or args.stop_play):
        parser.error('--no-play conflicts with --play-only and --stop-play')
    if args.foreground and not args.play_only and READY_FD not in os.environ:
        parser.error('--foreground requires --play-only')
    if args.timeout < 1:
        parser.error('timeout must be positive')
    if not 1 <= args.play_port <= 65535:
        parser.error('play port must be between 1 and 65535')
    try:
        # manage() re-enters this script with --foreground. Never start the world twice.
        if args.foreground:
            serve_play(args.output, args.play_port, args.name)
            return
        if not (args.play_only or args.stop_play):
            startup = Startup(args.output, args.timeout)
            startup.run(args.infrastructure_only, args.agents_only)
            if args.no_play or args.agents_only or SIM not in startup.infrastructure:
                return
        try:
            manage(HERE / '.runtime', project_name('E99', args.output), stop=args.stop_play)
        except (OSError, RuntimeError) as error:
            if args.play_only or args.stop_play:
                raise
            print(f'The world is running, but Play could not start: {error}\n'
                  'Retry start.py --play-only with the same --output and an available --play-port.',
                  file=sys.stderr)
    except KeyboardInterrupt:
        parser.exit(130)
    except (OSError, KeyError, ValueError, RuntimeError, subprocess.SubprocessError) as error:
        parser.exit(1, str(error) + '\n')


if __name__ == '__main__':
    main()

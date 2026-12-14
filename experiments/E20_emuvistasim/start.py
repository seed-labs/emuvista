#!/usr/bin/env python3
"""Start the E20 Python world, browser Play, monitor and residents."""

import argparse
import json
import os
import signal
import socket
import subprocess
import sys
import time
from contextlib import suppress
from http.client import HTTPConnection, HTTPException
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
RUNTIME = HERE / '.runtime'
GAME = 'hnode_171_emuvistasim'
PAYMENT = 'payment-gateway'
SHOP = 'hnode_171_shop'
TRAFFIC = 'traffic_observer.system.seed'


def helper_processes(kind, output, port=None):
    script = HERE / f'{kind}.py'
    parser = argparse.ArgumentParser(add_help=False, exit_on_error=False, allow_abbrev=False)
    parser.add_argument('--port', type=int, default=8091 if kind == 'monitor' else 8088)
    if kind == 'monitor':
        parser.add_argument('--output', type=Path, default=HERE / 'output')
    else:
        # Manual Play sessions and standalone map previews belong to the user.
        parser.add_argument('--managed-output', dest='output', type=Path)

    for directory in Path('/proc').iterdir():
        if not directory.name.isdecimal():
            continue
        with suppress(OSError, ValueError, IndexError, argparse.ArgumentError):
            argv = os.fsdecode((directory / 'cmdline').read_bytes()).rstrip('\0').split('\0')
            if not Path(argv[0]).name.startswith('python'):
                continue
            # Older helpers inherited output/ as cwd. It may have been deleted
            # by a recompile. Absolute script and output arguments still identify them.
            cwd = directory / 'cwd'
            for index, arg in enumerate(argv[1:], 1):
                if Path(arg).name != script.name or (cwd / arg).resolve() != script:
                    continue
                opts, _ = parser.parse_known_args(argv[index + 1:])
                if opts.output and (port is None or opts.port == port) and (cwd / opts.output).resolve() == output:
                    yield int(directory.name), opts.port
                break


def state_ready(port, *, play_ports=None):
    for _ in range(2):
        conn = HTTPConnection('127.0.0.1', port, timeout=2)
        try:
            conn.request('GET', '/health' if play_ports else '/api/state')
            response = conn.getresponse()
            if response.status == 200:
                data = json.load(response)
                if play_ports:
                    return all(data.get(key) == play_ports[key] for key in ('state', 'command'))
                if isinstance(data.get('agents'), list):
                    return True
        except (OSError, HTTPException, ValueError, AttributeError):
            pass
        finally:
            conn.close()
        time.sleep(0.2)
    return False


def stop_helper(kind, port, output):
    pids = set(helper_processes(kind, output, port))
    for pid, _ in pids:
        with suppress(ProcessLookupError):
            os.kill(pid, signal.SIGTERM)
            # A suspended helper cannot process SIGTERM until it resumes.
            os.kill(pid, signal.SIGCONT)
    deadline = time.monotonic() + 5
    while pids.intersection(helper_processes(kind, output, port)):
        if time.monotonic() >= deadline:
            raise RuntimeError(f'E20 {kind} on port {port} did not stop within 5 seconds.')
        time.sleep(0.1)
    if pids:
        wait_for_release([port])


def ensure_helper(kind, output, ports):
    port = ports[kind]
    log = RUNTIME / f'{kind}-{port}.log'
    child = None
    if not list(helper_processes(kind, output, port)):
        options = ['--online', '--managed-output', output] if kind == 'play' else ['--output', output]
        with log.open('ab') as stream:
            child = subprocess.Popen(
                [sys.executable, '-u', '-B', HERE / f'{kind}.py', *options, '--port', str(port)],
                cwd=HERE, start_new_session=True, stdin=subprocess.DEVNULL, stdout=stream, stderr=subprocess.STDOUT)
    deadline = time.monotonic() + 15
    while time.monotonic() < deadline:
        if child and child.poll() is not None:
            break
        if state_ready(port, play_ports=ports if kind == 'play' else None):
            print(f'{kind.title()} ready at http://127.0.0.1:{port}/', flush=True)
            return
    if child and child.poll() is None:
        child.terminate()
        child.wait(timeout=5)
    raise RuntimeError(f'{kind.title()} did not respond. See {log}')


def available(port, host='127.0.0.1'):
    with socket.socket() as probe:
        probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            probe.bind((host, port))
            probe.listen()
        except OSError:
            return False
    return True


def wait_for_release(ports):
    deadline = time.monotonic() + 3
    while time.monotonic() < deadline and not all(available(port) for port in ports):
        time.sleep(0.1)


def reuse_monitor(output, previous, requested=None):
    """Keep one healthy dashboard for this deployment, even after losing the port file."""
    ports = {port for _, port in helper_processes('monitor', output)}
    if not ports:
        return None
    if requested is None:
        # Preserve the URL currently in use. Fall back to discovery after a recompile.
        candidates = [previous.get('monitor'), previous.get('requested_monitor', 8091), *sorted(ports)]
    else:
        candidates = [requested]
        if previous.get('requested_monitor') == requested:
            candidates.append(previous.get('monitor'))
    keep = next((p for p in dict.fromkeys(candidates) if p in ports and state_ready(p)), None)
    for port in sorted(ports):
        if port != keep:
            print(f'Stopping old E20 monitor on port {port}.', flush=True)
            stop_helper('monitor', port, output)
    return keep


def prepare_ports(args, startup, rows, previous):
    """Reuse live bindings and recover only services belonging to this deployment."""
    services = startup.configuration['services']
    state = next(int(p['published']) for p in services[GAME]['ports'] if int(p['target']) == 8090)
    wallet = services[PAYMENT]['ports'][0]
    preferred = args.monitor_port or previous.get('requested_monitor', 8091)
    desired = {'state': state, 'command': 8092, 'payment': int(wallet['published']), 'monitor': preferred}
    desired['shop'] = int(services[SHOP]['ports'][0]['published'])
    if not args.no_play:
        desired['play'] = args.play_port
    if TRAFFIC in services:
        desired['traffic'] = int(services[TRAFFIC]['environment']['TRAFFIC_CONTROL_ADDR'].rsplit(':', 1)[1])
    chosen = {}
    for service, targets in ((GAME, {'state': 8090, 'command': 8088}),
                             (PAYMENT, {'payment': int(wallet['target'])}), (SHOP, {'shop': 80}),
                             (TRAFFIC, {'traffic': None})):
        row = rows.get(service, {})
        if service not in services or row.get('State') != 'running':
            continue
        # Compose project names often default to "output" in different experiments.
        labels = row.get('Labels', '').split(',')
        if f'com.docker.compose.project.working_dir={args.output}' not in labels:
            raise RuntimeError(f'{service} belongs to a different Compose deployment. Leaving it running.')
        bindings = {p['TargetPort']: p['PublishedPort'] for p in row.get('Publishers') or []
                    if p.get('PublishedPort') and p.get('Protocol') == 'tcp'}
        current = {key: bindings[target] for key, target in targets.items() if target in bindings}
        if service == TRAFFIC:
            current['traffic'] = previous.get('traffic', desired['traffic'])
        failed = row.get('Health') == 'unhealthy'
        if service == GAME and 'state' in current and row.get('Health') != 'starting':
            failed = failed or not state_ready(current['state'])
        if failed:
            print(f'Restarting unresponsive E20 service {service}.', flush=True)
            startup.compose('stop', service, timeout=args.timeout, progress=True)
            wait_for_release(current.values())
        else:
            chosen.update(current)

    monitor = reuse_monitor(args.output, previous, args.monitor_port)
    if monitor is not None:
        chosen['monitor'] = monitor

    for _, port in list(helper_processes('play', args.output)):
        reuse = (port == args.play_port or
                 (previous.get('requested_play') == args.play_port and previous.get('play') == port))
        if not args.no_play and reuse and 'play' not in chosen:
            chosen['play'] = port
        else:
            stop_helper('play', port, args.output)

    existing_play = chosen.get('play')
    reserved = set(desired.values()) | {8088}
    for key, port in desired.items():
        if key in chosen:
            continue
        host = '0.0.0.0' if key == 'traffic' else '127.0.0.1'
        if port in chosen.values() or not available(port, host):
            first = min(port + 1, 65536 - 100)
            for candidate in range(first, first + 100):
                if candidate not in reserved and candidate not in chosen.values() and available(candidate, host):
                    print(f'E20 {key} port {port} is busy. Using {candidate}.', flush=True)
                    port = candidate
                    break
            else:
                raise RuntimeError(f'No free port near {port} for {key}.')
        chosen[key] = port
    if 'play' in chosen:
        chosen['requested_play'] = args.play_port
        if existing_play and not state_ready(existing_play, play_ports=chosen):
            print(f'Restarting Play on port {existing_play}.', flush=True)
            stop_helper('play', existing_play, args.output)
    chosen['requested_monitor'] = preferred
    apply_port_overrides(startup, desired, chosen)
    return chosen


def apply_port_overrides(startup, desired, chosen):
    # Compose normally appends published ports. Replace the list to release the old bindings.
    lines = ['services:']
    if any(chosen[key] != desired[key] for key in ('state', 'command')):
        lines.extend([f'  {GAME}:', '    ports: !override',
                      f'      - "127.0.0.1:{chosen["state"]}:8090"',
                      f'      - "127.0.0.1:{chosen["command"]}:8088"'])
    if any(chosen[key] != desired[key] for key in ('payment', 'shop')):
        port, shop_port = chosen['payment'], chosen['shop']
        lines.extend([f'  {SHOP}:', '    ports: !override', f'      - "127.0.0.1:{shop_port}:80"',
                      '    environment:', f'      E20_PAYMENT_PORT: "{port}"', f'      E20_SHOP_PORT: "{shop_port}"'])
        target = int(startup.configuration['services'][PAYMENT]['ports'][0]['target'])
        nginx = (startup.output / 'payment/config/nginx.conf').read_text()
        # Accounting follows browser URLs via payment.com on their original port.
        if port != desired['payment']:
            listener = f'listen {target};'
            if listener not in nginx:
                raise RuntimeError(f'Payment gateway has no listener on {target}.')
            nginx = nginx.replace(listener, f'{listener}\n      listen {port};', 1)
        alternate = startup.output / 'e20-payment-nginx.conf'
        alternate.write_text(nginx.replace(f'http://localhost:{desired["shop"]}', f'http://localhost:{shop_port}'))
        lines.extend([f'  {PAYMENT}:', '    ports: !override', f'      - "127.0.0.1:{port}:{target}"',
                      '    volumes:', f'      - "./{alternate.name}:/payment-config/nginx.conf:ro"',
                      '  payment-notifications-ts:', '    environment:', f'      KOMUNITIN_APP_URL: http://localhost:{port}',
                      '  payment-accounting:', '    environment:', f'      PAYMENT_BROWSER_PORT: "{port}"'])
        if shop_port != desired['shop']:
            merchants = json.loads((startup.output / 'payment/config/merchants.json').read_text())
            for merchant in merchants:
                if merchant['id'] == 'shop':
                    merchant['returnOrigins'] = ['http://shop.com', f'http://localhost:{shop_port}',
                                                 f'http://127.0.0.1:{shop_port}']
            registrations = startup.output / 'e20-merchants.json'
            registrations.write_text(json.dumps(merchants))
            registrations.chmod(0o600)
            lines.extend(['    volumes:', f'      - "./{registrations.name}:/payment-config/merchants.json:ro"'])
    if chosen.get('traffic') != desired.get('traffic'):
        lines.extend([f'  {TRAFFIC}:', '    environment:', f'      TRAFFIC_CONTROL_ADDR: ":{chosen["traffic"]}"'])
    if len(lines) > 1:
        override = startup.output / 'compose.e20-ports.yml'
        override.write_text('\n'.join(lines) + '\n')
        startup.compose_files.append(override.name)
        startup.compose('config', '--quiet')


def start_infrastructure(args, startup, *, new_configuration):
    services = startup.configuration['services']
    buildable = [name for name, service in services.items() if service.get('build')]
    images = [services[name].get('image') or f"{startup.configuration['name']}-{name}"
              for name in buildable]
    if new_configuration or subprocess.run(
        ['docker', 'image', 'inspect', *images], check=False, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
    ).returncode:
        bases = [name for name in buildable if services[name]['build'].get('dockerfile', '').startswith('dummies/')]
        if bases:
            startup.compose('build', *bases, timeout=args.timeout, progress=True)
        startup.compose('build', timeout=args.timeout, progress=True)

    startup.compose('up', '-d', '--no-build', *startup.infrastructure,
                    timeout=args.timeout, progress=True)
    startup.wait()


def resident_environment(env_file):
    """Supply the model key only to the Compose command that starts residents."""
    from dotenv import dotenv_values

    environment = os.environ.copy()
    if 'LLM_API_KEY' not in environment:
        environment['LLM_API_KEY'] = dotenv_values(env_file, interpolate=False).get('LLM_API_KEY') or ''
    if not environment['LLM_API_KEY'].strip():
        raise RuntimeError(f'Set LLM_API_KEY in {env_file} or the shell before starting residents.')
    return environment


def run(args):
    import fcntl
    sys.path.insert(0, str(ROOT))
    from experiments.E99_virtual_world_with_agents.start import Startup

    RUNTIME.mkdir(exist_ok=True)
    with (RUNTIME / 'start.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        port_file = args.output / 'e20-ports.json'
        if args.stop_helpers:
            for kind in ('play', 'monitor'):
                for _, port in list(helper_processes(kind, args.output)):
                    stop_helper(kind, port, args.output)
            print('E20 monitor and managed Play stopped.')
            return
        previous = json.loads(port_file.read_text()) if port_file.exists() else {}
        if args.play_port is None:
            args.play_port = previous.get('requested_play', 8088)
        new_configuration = not (args.output / 'docker-compose.yml').is_file()
        if new_configuration:
            if args.output.exists() and any(args.output.iterdir()):
                raise RuntimeError(f'Missing docker-compose.yml in {args.output}.')
            python = ROOT / '.venv/bin/python'
            subprocess.run([python if python.is_file() else sys.executable, HERE / 'experiment.py',
                            '--output', args.output, '--env-file', args.env_file], check=True)
        startup = Startup(args.output, args.timeout)
        startup.compose_files.append(str(HERE / 'compose.play.yml'))
        services = startup.configuration['services']
        if any('LLM_API_KEY' not in services[name].get('environment', {}) for name in startup.agents):
            raise RuntimeError('Legacy AgentService deployment. Back up the current output and ledger, '
                               'then recompile and rebuild E20 or choose a new --output directory.')
        agent_env = resident_environment(args.env_file)
        if PAYMENT not in services:
            raise RuntimeError('This deployment has no payment service. Recompile and rebuild E20.')
        if SHOP not in services:
            raise RuntimeError('This deployment predates Shop. Recompile and rebuild E20 or use a new --output.')
        rows = startup.status()
        ports = prepare_ports(args, startup, rows, previous)
        active = [name for name in startup.agents if rows.get(name, {}).get('State') == 'running']
        if active:
            print('Already running (existing rest schedules continue): ' + ', '.join(active), flush=True)
        start_infrastructure(args, startup, new_configuration=new_configuration)
        port_file.with_suffix('.tmp').write_text(json.dumps(ports, indent=2) + '\n')
        port_file.with_suffix('.tmp').replace(port_file)
        print(f'Payment wallets at http://127.0.0.1:{ports["payment"]}/', flush=True)
        print(f'Shop at http://127.0.0.1:{ports["shop"]}/', flush=True)
        ensure_helper('monitor', args.output, ports)
        if not args.no_play:
            ensure_helper('play', args.output, ports)
        startup.compose('up', '-d', '--no-deps', '--no-build', *startup.agents,
                        timeout=args.timeout, progress=True, env=agent_env)
        print(f'EmuVistaSim state at http://127.0.0.1:{ports["state"]}/api/state.')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, default=HERE / 'output', help='Deployment directory (default: output/)')
    parser.add_argument('--env-file', type=Path, default=HERE / '.env',
                        help='Model settings for compilation and runtime API key (default: .env)')
    parser.add_argument('--timeout', type=int, default=900)
    parser.add_argument('--monitor-port', type=int, help='Preferred monitor port (default: 8091)')
    play = parser.add_mutually_exclusive_group()
    play.add_argument('--play-port', type=int, help='Preferred browser Play port (default: 8088)')
    play.add_argument('--no-play', action='store_true', help='Run without the managed browser Play server.')
    parser.add_argument('--stop-helpers', action='store_true', help='Stop the matching monitor and managed Play.')
    args = parser.parse_args()
    if args.timeout < 1 or any(p is not None and not 1 <= p <= 65535 for p in (args.monitor_port, args.play_port)):
        parser.error('Monitor and Play ports must be between 1 and 65535 and timeout must be positive.')
    args.output = args.output.resolve()
    try:
        run(args)
    except (ImportError, OSError, TypeError, ValueError, RuntimeError, subprocess.SubprocessError) as exc:
        parser.exit(1, str(exc) + '\n')


if __name__ == '__main__':
    main()

#!/usr/bin/env python3
"""Start the Python world and monitor, optionally connecting the Windows UE plugin."""

import argparse
import os
import signal
import socket
import subprocess
import sys
import time
from contextlib import suppress
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
RUNTIME = HERE / '.runtime'


def monitor_processes(port, output):
    for directory in Path('/proc').iterdir():
        if not directory.name.isdecimal():
            continue
        with suppress(OSError, ValueError, IndexError):
            argv = os.fsdecode((directory / 'cmdline').read_bytes()).rstrip('\0').split('\0')
            if not Path(argv[0]).name.startswith('python'):
                continue
            cwd = (directory / 'cwd').resolve(strict=True)
            for index, arg in enumerate(argv[1:], 1):
                if Path(arg).name != 'monitor.py' or (cwd / arg).resolve() != HERE / 'monitor.py':
                    continue
                parser = argparse.ArgumentParser(add_help=False, exit_on_error=False)
                parser.add_argument('--port', type=int, default=8091)
                parser.add_argument('--output', type=Path, default=HERE / 'output')
                opts, _ = parser.parse_known_args(argv[index + 1:])
                if opts.port == port and (cwd / opts.output).resolve() == output:
                    yield int(directory.name)
                break


def ensure_monitor(args):
    pids = list(monitor_processes(args.monitor_port, args.output))
    if args.stop_helpers:
        for pid in pids:
            with suppress(ProcessLookupError):
                os.kill(pid, signal.SIGTERM)
        return
    log = RUNTIME / f'monitor-{args.monitor_port}.log'
    child = None
    if not pids:
        with socket.socket() as probe:
            probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            try:
                probe.bind(('127.0.0.1', args.monitor_port))
            except OSError as exc:
                raise RuntimeError(f'Monitor port {args.monitor_port} is unavailable: {exc}') from exc
        with log.open('ab') as stream:
            child = subprocess.Popen(
                [sys.executable, '-u', '-B', HERE / 'monitor.py', '--output', args.output,
                 '--port', str(args.monitor_port)], start_new_session=True, stdin=subprocess.DEVNULL,
                stdout=stream, stderr=subprocess.STDOUT)
    deadline = time.monotonic() + 15
    while time.monotonic() < deadline:
        if child and child.poll() is not None:
            break
        try:
            with socket.create_connection(('127.0.0.1', args.monitor_port), timeout=0.5):
                print(f'Monitor ready at http://127.0.0.1:{args.monitor_port}/', flush=True)
                return
        except OSError:
            time.sleep(0.15)
    raise RuntimeError(f'Monitor did not start listening. See {log}')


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


def run(args):
    import fcntl
    sys.path.insert(0, str(ROOT))
    from experiments.E99_virtual_world_with_agents.start import Startup

    RUNTIME.mkdir(exist_ok=True)
    with (RUNTIME / 'start.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if args.no_ue:
            if args.monitor_port is None:
                args.monitor_port = 8091
        else:
            from services.EmuVistaSim.plugins.ue import launcher
            config = launcher.configure(args)
        new_configuration = not (args.output / 'docker-compose.yml').is_file()
        if new_configuration:
            if args.stop_helpers or (args.output.exists() and any(args.output.iterdir())):
                raise RuntimeError(f'Missing docker-compose.yml in {args.output}.')
            python = ROOT / '.venv/bin/python'
            subprocess.run([python if python.is_file() else sys.executable, HERE / 'experiment.py',
                            '--output', args.output, *(['--no-ue'] if args.no_ue else [])], check=True)
        has_bridge = (args.output / 'ue-bridge.key').is_file()
        if has_bridge != (not args.no_ue):
            raise RuntimeError(f'UE mode does not match {args.output}. Check --no-ue and --output.')
        startup = Startup(args.output, args.timeout)
        services = startup.configuration['services']
        port = next(int(entry['published']) for entry in services['hnode_171_emuvistasim']['ports']
                    if int(entry['target']) == 8090)
        if not args.stop_helpers:
            if 'payment-gateway' not in services:
                raise RuntimeError(
                    'This deployment has no payment service. Regenerate it with experiment.py '
                    'and rebuild the Compose images before starting E20.')
            payment_port = int(services['payment-gateway']['ports'][0]['published'])
            if args.monitor_port in (port, payment_port):
                raise RuntimeError('The monitor port must differ from the game state and payment ports.')
            rows = startup.status()
            active = [name for name in startup.agents if rows.get(name, {}).get('State') == 'running']
            if active:
                print('Already running (existing rest schedules continue): ' + ', '.join(active), flush=True)
            start_infrastructure(args, startup, new_configuration=new_configuration)
            print(f'Payment wallets at http://127.0.0.1:{payment_port}/', flush=True)
        ensure_monitor(args)
        if not args.no_ue:
            launcher.run(args, config, port, RUNTIME)
        if args.stop_helpers:
            print('EmuVistaSim helpers stopped.')
        else:
            startup.compose('up', '-d', '--no-deps', '--no-build', *startup.agents,
                            timeout=args.timeout, progress=True)
            print(f'EmuVistaSim state at http://127.0.0.1:{port}/api/state.')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--no-ue', action='store_true', help='Run Python only, without Windows or UnrealCV.')
    parser.add_argument('--output', type=Path, help='Deployment directory (separate defaults for each mode)')
    parser.add_argument('--timeout', type=int, default=900)
    parser.add_argument('--monitor-port', type=int, help='Monitor port (saved to connection.json in UE mode)')
    parser.add_argument('--stop-helpers', action='store_true', help='Stop the matching monitor and optional bridge.')
    plugin = parser.add_argument_group('UE plugin')
    plugin.add_argument('--ue-host')
    plugin.add_argument('--ue-port', type=int)
    plugin.add_argument('--connection-file', type=Path, help='UE monitor settings beside EmuvistaSim.exe')
    plugin.add_argument('--windows-python')
    args = parser.parse_args()
    if args.timeout < 1 or (args.monitor_port is not None and not 1 <= args.monitor_port <= 65535):
        parser.error('Monitor port must be between 1 and 65535 and timeout must be positive.')
    if args.output is None:
        args.output = RUNTIME / 'python-world' if args.no_ue else HERE / 'output'
    args.output = args.output.resolve()
    try:
        run(args)
    except (ImportError, OSError, TypeError, ValueError, RuntimeError, subprocess.SubprocessError) as exc:
        parser.exit(1, str(exc) + '\n')


if __name__ == '__main__':
    main()

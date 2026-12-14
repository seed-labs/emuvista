"""Optional WSL/Windows launcher for the UnrealCV bridge and UE monitor settings."""

import argparse
import json
import os
import subprocess
import sys
import tempfile
from contextlib import suppress
from pathlib import Path

WINDOWS_PYTHON = '/mnt/c/SimWorld/.venv/Scripts/python.exe'
CONNECTION_FILE = Path('/mnt/c/UE/EmuvistaSimWalkPreview/Windows/connection.json')


def read_connection(path):
    try:
        config = json.loads(path.read_text(encoding='utf-8-sig'))
    except FileNotFoundError:
        return {'monitor_host': '127.0.0.1', 'monitor_port': 8091}
    if not isinstance(config, dict):
        raise TypeError(f'Expected a JSON object in {path}')
    port = config.get('monitor_port')
    if type(port) is not int or not 1 <= port <= 65535:
        raise ValueError(f'monitor_port must be an integer between 1 and 65535 in {path}')
    return config


def publish_connection(path, config, port):
    if path.is_file() and config['monitor_port'] == port:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    temp_path = None
    try:
        with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', dir=path.parent, delete=False) as tmp:
            temp_path = Path(tmp.name)
            json.dump({**config, 'monitor_port': port}, tmp, ensure_ascii=False, indent=2)
            tmp.write('\n')
        temp_path.replace(path)
    finally:
        if temp_path is not None:
            temp_path.unlink(missing_ok=True)


def configure(args):
    args.windows_python = args.windows_python or os.getenv('EMUVISTASIM_WINDOWS_PYTHON', WINDOWS_PYTHON)
    if not Path(args.windows_python).is_file():
        raise RuntimeError('Specify the Windows python.exe with --windows-python.')
    args.connection_file = args.connection_file or CONNECTION_FILE
    args.ue_host = args.ue_host or os.getenv('UNREALCV_HOST', '127.0.0.1')
    if args.ue_port is None:
        args.ue_port = int(os.getenv('UNREALCV_PORT', '9000'))
    if not 1 <= args.ue_port <= 65535:
        raise ValueError('UE port must be between 1 and 65535.')
    config = read_connection(args.connection_file)
    if args.monitor_port is None:
        args.monitor_port = config['monitor_port']
    return config


def run(args, config, port, runtime):
    def windows_path(path):
        return subprocess.check_output(['wslpath', '-aw', path], text=True).strip()

    command = [args.windows_python, '-B', windows_path(__file__), '--url', f'http://127.0.0.1:{port}',
               '--ue-host', args.ue_host, '--ue-port', str(args.ue_port), '--runtime', windows_path(runtime),
               '--key-file', windows_path(args.output / 'speech.key')]
    if args.stop_helpers:
        command.append('--stop-helpers')
    else:
        publish_connection(args.connection_file, config, args.monitor_port)
        print(f'UE monitor configuration: {args.connection_file}', flush=True)
    subprocess.run(command, check=True)


def windows_bridge(args):
    # This part runs in the Windows Python environment that can reach UnrealCV on loopback.
    import psutil
    from unrealcv_bridge import argument_parser

    script = Path(__file__).with_name('unrealcv_bridge.py').resolve()
    previous = script.parents[2] / 'host/unrealcv_bridge.py'
    bridge_modified = max(script.stat().st_mtime, args.key_file.stat().st_mtime if args.key_file.is_file() else 0)
    matches = []
    for proc in psutil.process_iter(['name']):
        if (proc.info['name'] or '').lower() not in ('python.exe', 'pythonw.exe'):
            continue
        with suppress(psutil.NoSuchProcess, psutil.AccessDenied, OSError):
            argv = proc.cmdline()
            for index, arg in enumerate(argv[1:], 1):
                if Path(arg).name != script.name:
                    continue
                source = (Path(proc.cwd()) / arg).resolve()
                if source not in (script, previous):
                    continue
                opts = argument_parser(proc.environ()).parse_args(argv[index + 1:])
                if not opts.once and (opts.ue_host, opts.ue_port) == (args.ue_host, args.ue_port):
                    url_changed = opts.state_url.rstrip('/') != args.url
                    if opts.key_file is None or (Path(proc.cwd()) / opts.key_file).resolve().parent != args.key_file.resolve().parent:
                        if args.stop_helpers:
                            break
                        raise RuntimeError(f'Another EmuVistaSim world already uses UE port {args.ue_port}.')
                    matches.append((proc, url_changed or source == previous or opts.key_file.name == 'ue-bridge.key'))
                break
    # Replace a detached client if the renderer code or deployment changed.
    for proc, replace in matches.copy():
        if args.stop_helpers or replace or proc.create_time() < bridge_modified:
            with suppress(psutil.NoSuchProcess):
                proc.terminate()
                proc.wait(timeout=5)
            matches.remove((proc, replace))
    if args.stop_helpers:
        return
    if matches:
        print(f'Reusing the EmuVistaSim bridge for UE at {args.ue_host}:{args.ue_port}.')
    else:
        log = args.runtime / f'bridge-{args.ue_port}.log'
        with log.open('ab') as stream:
            child = subprocess.Popen(
                [sys.executable, '-u', '-B', script, '--state-url', args.url,
                 '--ue-host', args.ue_host, '--ue-port', str(args.ue_port), '--key-file', args.key_file],
                stdin=subprocess.DEVNULL, stdout=stream, stderr=subprocess.STDOUT,
                creationflags=subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP)
        try:
            child.wait(timeout=1)
        except subprocess.TimeoutExpired:
            print(f'EmuVistaSim bridge started for UE at {args.ue_host}:{args.ue_port}. Log: {log}')
            return
        raise RuntimeError(f'EmuVistaSim bridge exited on startup. See {log}')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--url', required=True)
    parser.add_argument('--ue-host', required=True)
    parser.add_argument('--ue-port', type=int, required=True)
    parser.add_argument('--key-file', type=Path, required=True)
    parser.add_argument('--runtime', type=Path, required=True)
    parser.add_argument('--stop-helpers', action='store_true')
    try:
        windows_bridge(parser.parse_args())
    except (ImportError, OSError, ValueError, RuntimeError, subprocess.SubprocessError) as exc:
        parser.exit(1, str(exc) + '\n')

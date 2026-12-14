#!/usr/bin/env python3
"""Connect the optional Unreal Engine viewer to a running E20 Python world."""

import argparse
import json
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
from services.EmuVistaSim.plugins.ue import launcher


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, default=HERE / 'output', help='Deployment used by start.py')
    parser.add_argument('--state-port', type=int, help='Override the published game state port')
    parser.add_argument('--monitor-port', type=int, help='Override the monitor port for the UE panel')
    parser.add_argument('--ue-host', help='UnrealCV host (default: 127.0.0.1)')
    parser.add_argument('--ue-port', type=int, help='UnrealCV port (default: 9000)')
    parser.add_argument('--connection-file', type=Path, help='Monitor settings beside EmuvistaSim.exe')
    parser.add_argument('--windows-python', help='Windows python.exe with unrealcv and psutil')
    parser.add_argument('--stop', dest='stop_helpers', action='store_true', help='Disconnect only this viewer')
    args = parser.parse_args()
    args.output = args.output.resolve()
    try:
        port_file = args.output / 'e20-ports.json'
        ports = json.loads(port_file.read_text()) if port_file.exists() else {}
        state = args.state_port if args.state_port is not None else ports.get('state', 8090)
        if args.monitor_port is None:
            args.monitor_port = ports.get('monitor')
        config = launcher.configure(args)
        if not all(type(p) is int and 1 <= p <= 65535 for p in (state, args.monitor_port)):
            parser.error('State and monitor ports must be between 1 and 65535.')
        runtime = HERE / '.runtime'
        runtime.mkdir(exist_ok=True)
        launcher.run(args, config, state, runtime)
        if args.stop_helpers:
            print('UE renderer disconnected. The Python world continues running.')
    except (OSError, TypeError, ValueError, RuntimeError, subprocess.SubprocessError) as exc:
        parser.exit(1, str(exc) + '\n')


if __name__ == '__main__':
    main()

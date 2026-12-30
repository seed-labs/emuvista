"""Export aggregate firewall drops or active OpenVPN sessions to the security sensor."""

import argparse
from ipaddress import IPv4Address
import json
import os
from pathlib import Path
import re
import socket
import subprocess
import time


INTERVAL = 15
PORT = 1516


def drop_counters():
    """Read the chain policy and explicit DROP rules in their fixed installation order."""
    result = subprocess.run(
        ['iptables', '-w', '2', '-nvx', '-L', 'FORWARD'],
        check=True, timeout=5, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
        text=True, env=dict(os.environ, LC_ALL='C'),
    )
    lines = result.stdout.splitlines()
    policy = lines and re.match(r'Chain FORWARD \(policy DROP\s+(\d+)\s+packets?,', lines[0])
    if not policy:
        raise ValueError('Waiting for firewall policy')
    counters = [int(policy[1])]
    for line in lines[1:]:
        fields = line.split()
        if len(fields) >= 3 and fields[2] == 'DROP':
            counters.append(int(fields[0]))
    return counters


def dropped_since(previous, current):
    if previous is None or len(current) != len(previous):
        return 0
    # Rule counters can reset independently when a policy is reloaded.
    return sum(new - old if new >= old else new for old, new in zip(previous, current))


def active_sessions(path=Path('/run/company-vpn.status')):
    """Ignore incomplete snapshots while OpenVPN rewrites the version 2 status file."""
    header = False
    count = 0
    with path.open('rb') as status:
        # OpenVPN refreshes the file every ten seconds. A stopped daemon can
        # leave a complete client list behind.
        if time.time() - os.fstat(status.fileno()).st_mtime > 3 * INTERVAL:
            raise ValueError('Stale VPN status')
        for line in status:
            if line.startswith(b'HEADER,CLIENT_LIST,'):
                header = True
            elif line.startswith(b'CLIENT_LIST,'):
                count += 1
            elif line.strip() == b'END' and header:
                return count
    raise ValueError('Waiting for complete VPN status')


def run(role, sensor):
    previous = None
    unavailable = False
    while True:
        started = time.monotonic()
        try:
            current = None
            if role == 'vpn':
                sample = {'active': active_sessions()}
            else:
                current = drop_counters()
                sample = {'dropped': dropped_since(previous, current)}
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sender:
                sender.settimeout(2)
                sender.sendto(json.dumps(sample).encode(), (str(sensor), PORT))
            previous = current
            unavailable = False
        except (OSError, subprocess.SubprocessError, ValueError):
            if not unavailable:
                print('Telemetry unavailable, retrying next interval')
            unavailable = True
        time.sleep(max(0, started + INTERVAL - time.monotonic()))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('role', choices=('edge', 'core', 'vpn'))
    parser.add_argument('sensor', type=IPv4Address)
    args = parser.parse_args()
    run(args.role, args.sensor)

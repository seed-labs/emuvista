#!/usr/bin/env python3
"""Manage two temporary IPv4 forwarding prohibitions inside H98's guest router."""

import argparse
import fcntl
import json
import os
import subprocess
from pathlib import Path

from memory import OUTPUT

ROUTER = 'as164r-Guest_Devices_Router-10.164.1.100'
INTERFACES = {'guest': '10.164.100.254', 'backbone': '10.164.1.100'}
RULES = {16430: '10.164.30.0/24', 16440: '10.164.40.0/24'}
PROTOCOL = '214'


def run(*args):
    result = subprocess.run(
        args, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=10, check=False
    )
    if result.returncode:
        raise RuntimeError(result.stderr.strip()[-300:] or 'Router operation failed.')
    return result.stdout.strip()


def parse_rules(output):
    # Numeric, detailed output includes the routing protocol reserved for this experiment.
    found = set()
    default = {0: '255', 32766: '254', 32767: '253'}
    for line in output.splitlines():
        number, selectors = line.split(':', 1)
        priority = int(number)
        tokens = selectors.split()
        if priority in default and tokens == ['from', 'all', 'lookup', default[priority], 'proto', '2']:
            continue
        if priority not in RULES:
            if priority <= max(RULES):
                raise RuntimeError(f'Unexpected higher-priority routing policy at {priority}.')
            continue
        expected = ['from', 'all', 'to', RULES[priority], 'iif', 'guest']
        if (
            priority in found
            or tokens[:6] != expected
            or tokens[6:]
            not in (
                ['prohibit', 'proto', PROTOCOL],
                ['proto', PROTOCOL, 'prohibit'],
                ['8', 'proto', PROTOCOL],
            )
        ):
            raise RuntimeError(f'Unrecognized policy at reserved priority {priority}.')
        found.add(priority)
    return found


def rule(action, priority):
    return [
        'ip',
        '-4',
        'rule',
        action,
        'pref',
        str(priority),
        'iif',
        'guest',
        'to',
        RULES[priority],
        'protocol',
        PROTOCOL,
        'prohibit',
    ]


class Router:
    def __init__(self):
        fields = (
            '{{.Id}} {{.State.Running}} {{.HostConfig.NetworkMode}} '
            '{{index .Config.Labels "com.docker.compose.service"}} '
            '{{index .Config.Labels "com.docker.compose.project.working_dir"}}'
        )
        identity = (
            run('docker', 'inspect', '--type', 'container', '-f', fields, ROUTER).strip().split(maxsplit=4)
        )
        if identity[1:] != ['true', 'output_net_164_backbone', 'rnode_164_guest_router', str(OUTPUT)]:
            raise RuntimeError('This is not the expected H98 router.')
        self.container = identity[0]
        if self.execute('readlink', '/proc/self/ns/net') == os.readlink('/proc/self/ns/net'):
            raise RuntimeError('Refusing to operate in the host network namespace.')
        devices = json.loads(self.execute('ip', '-j', '-4', 'addr', 'show'))
        addresses = {
            (d['ifname'], ip['local'])
            for d in devices
            if 'UP' in d['flags']
            for ip in d['addr_info']
            if ip['prefixlen'] == 24
        }
        if addresses != set(INTERFACES.items()):
            raise RuntimeError('Router interfaces differ from the H98 guest topology.')
        for subnet in RULES.values():
            routes = json.loads(self.execute('ip', '-j', '-4', 'route', 'show', subnet))
            if not routes or not all(r.get('dev') == 'backbone' and r.get('dst') == subnet for r in routes):
                raise RuntimeError(f'Check the route to {subnet} before changing policy.')

    def execute(self, *args):
        return run('docker', 'exec', self.container, *args)

    def status(self):
        return parse_rules(self.execute('ip', '-4', '-o', '-details', '-N', 'rule', 'show'))


def reconcile(router, action):
    before = router.status()
    remove = action == 'rollback'
    delta = [p for p in RULES if (p in before) == remove]
    op, undo = ('del', 'add') if remove else ('add', 'del')
    plan = [] if action == 'status' else [rule(op, p) for p in delta]
    if action in ('apply', 'rollback'):
        changed = []
        try:
            for priority, command in zip(delta, plan):
                router.execute(*command)
                changed.append(priority)
            if router.status() != (set() if remove else set(RULES)):
                raise RuntimeError('Router did not retain the expected rules.')
        except Exception:
            for priority in reversed(changed):
                router.execute(*rule(undo, priority))
            raise
    return {
        'action': action,
        'router': ROUTER,
        'before': sorted(before),
        'commands': plan,
        'active': sorted(router.status()),
        'stateless': True,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', nargs='?', default='plan', choices=['plan', 'status', 'apply', 'rollback'])
    args = parser.parse_args()
    with Path(__file__).open() as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        print(json.dumps(reconcile(Router(), args.action), indent=2))


if __name__ == '__main__':
    try:
        main()
    except (RuntimeError, OSError, ValueError, subprocess.TimeoutExpired) as error:
        raise SystemExit(str(error))

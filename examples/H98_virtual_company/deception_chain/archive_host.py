"""Run the bounded archive without publishing any host port or mounting the control plane."""

import json
import os
import re
import subprocess
import time
from datetime import datetime
from pathlib import Path
from tempfile import NamedTemporaryFile

from archive import ADDRESS, PORT, ROUTES
from memory import ROOT

HERE = Path(__file__).resolve().parent
LAB = ROOT / 'lab'
PUBLIC = LAB / 'public'
SERVER = 'h98-settlement-archive'
OA = 'as164h-oa-10.164.20.13'
LABEL = 'org.emuvista.h98.settlement'
IMAGE = 'python:3.12-alpine'
SCRIPTS = ('archive.py', 'desk_routes.py')


def _replace(path, body, public):
    """Publish a complete file on the same filesystem, with private temporary permissions."""
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    tmp = None
    try:
        with NamedTemporaryFile(dir=path.parent, delete=False) as stream:
            tmp = Path(stream.name)
            stream.write(body)
            stream.flush()
            os.fchmod(stream.fileno(), 0o644 if public else 0o600)
        tmp.replace(path)
    finally:
        if tmp is not None:
            tmp.unlink(missing_ok=True)


def write(path, data, public=False):
    body = json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False) + '\n'
    _replace(path, body.encode(), public)


def docker(*args, timeout=16):
    result = subprocess.run(['docker', *args], capture_output=True, text=True, timeout=timeout, check=False)
    if result.returncode:
        raise RuntimeError(f'Docker {args[0]}: {result.stderr[-260:]}')
    return result.stdout.strip()


def check_host():
    info = json.loads(docker('inspect', '-f', '{{json .NetworkSettings.Networks}}', OA))
    if info.get('output_net_164_applications', {}).get('IPAddress') != ADDRESS:
        raise RuntimeError('Unexpected H98 OA network.')
    if PUBLIC.is_symlink():
        raise RuntimeError('Unexpected public archive mount.')
    if PUBLIC.exists() and any(
        p.is_symlink() or not p.is_file() or p.name not in (*SCRIPTS, 'current.json', 'verify.json')
        for p in PUBLIC.iterdir()
    ):
        raise RuntimeError('Unexpected content in the public archive mount.')
    return docker('ps', '-a', '-q', '--filter', f'name=^/{SERVER}$')


def install():
    exists = check_host()
    code = {PUBLIC / name: (HERE / name).read_bytes() for name in SCRIPTS}
    if exists:
        container = owned()
        # A running interpreter retains imported modules. Retire it before replacing either file.
        if any(
            path.is_symlink() or not path.is_file() or path.read_bytes() != body
            for path, body in code.items()
        ):
            raise RuntimeError('Recreate the legacy archive before updating its code.')
        if docker('inspect', '-f', '{{.State.Running}}', container) != 'true':
            docker('start', container)
        return
    PUBLIC.mkdir(parents=True, exist_ok=True)
    PUBLIC.chmod(0o755)
    for path, body in code.items():
        _replace(path, body, public=True)
    docker(
        'run',
        '--pull=never',
        '-d',
        '--name',
        SERVER,
        '--label',
        LABEL + '=1',
        '--network',
        'container:' + OA,
        '--cap-drop',
        'ALL',
        '--read-only',
        '--security-opt',
        'no-new-privileges',
        '--pids-limit',
        '20',
        '--memory',
        '64m',
        '--cpus',
        '0.25',
        '--log-opt',
        'max-size=3m',
        '--log-opt',
        'max-file=2',
        '-u',
        '65534:65534',
        '-v',
        f'{PUBLIC}:/public:ro,Z',
        IMAGE,
        'python3',
        '-B',
        '-u',
        '/public/archive.py',
    )
    owned()
    for _ in range(20):
        if docker('inspect', '-f', '{{.State.Running}}', SERVER) == 'true':
            time.sleep(0.5)
            return
        time.sleep(0.2)
    raise RuntimeError('H98 archive failed to start.')


def owned():
    """A different state directory may be operating a container with the same name."""
    (server,) = json.loads(docker('inspect', '--type', 'container', SERVER))
    config = server['Config']
    host = server['HostConfig']
    mounts = server['Mounts']
    if not (
        (config.get('Labels') or {}).get(LABEL) == '1'
        and config['User'] == '65534:65534'
        and host['ReadonlyRootfs']
        and not host['Privileged']
        and not host['PortBindings']
        and host['CapDrop'] == ['ALL']
        and host['NetworkMode'] == 'container:' + docker('inspect', '-f', '{{.Id}}', OA)
        and len(mounts) == 1
        and not mounts[0]['RW']
        and mounts[0]['Type'] == 'bind'
        and mounts[0]['Destination'] == '/public'
        and mounts[0]['Source'] == str(PUBLIC.resolve())
    ):
        raise RuntimeError('Archive ownership, isolation or public mount mismatch.')
    return server['Id']


def stop():
    if check_host():
        docker('rm', '-f', owned())


def fetch(path):
    if path not in (*ROUTES, '/pending'):
        raise ValueError('Unsupported business path.')
    code = """import json, sys
from urllib.request import urlopen
from urllib.error import HTTPError
try:
    response = urlopen(sys.argv[1], timeout=4)
except HTTPError as error:
    response = error
print(json.dumps({'status': response.code, 'body': json.load(response)}))
"""
    return json.loads(docker('exec', SERVER, 'python3', '-B', '-c', code, f'http://{ADDRESS}:{PORT}{path}'))


def events(run, limited=None, seen=None):
    lines = docker('logs', '--tail', '1001', SERVER).splitlines()
    for i, line in enumerate(lines):
        try:
            event = json.loads(line)
            if not isinstance(event, dict) or event.get('run') != run:
                continue
            if event['category'] == 'connect':
                if event['status'] != 0:
                    raise ValueError('Unexpected connection status.')
            elif (
                event['category'] not in ROUTES.values()
                and event['category'] != 'missing'
                or event['status'] not in (200, 404)
                or not re.fullmatch(r'[0-9a-f]{64}', event['digest'])
            ):
                raise ValueError('Invalid page response.')
            if (
                not re.fullmatch(r'[0-9a-f]{32}', event['id'])
                or datetime.fromisoformat(event['at']).utcoffset() is None
            ):
                raise ValueError('Invalid archive record.')
        except (KeyError, TypeError, ValueError):
            if limited is not None:
                limited.add('oa_invalid')
            continue
        if len(lines) > 1000 and i == 0:
            if limited is not None and event['id'] not in (seen or ()):
                limited.add('oa')
            continue
        yield {key: event[key] for key in ('category', 'status', 'at', 'id')}

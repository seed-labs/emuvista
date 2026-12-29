"""Run fixed, read-only H98 application checks from a disposable guest client."""

import json
import re
import subprocess
from urllib.parse import urlencode

from archive_host import ADDRESS, IMAGE, PORT, docker, owned
from defense import expect
from duty import SCENE
from isolation import RULES, Router

GUEST = 'as164h-guest1-10.164.100.10'
BATCH = '/check/batch?' + urlencode({k: SCENE[k] for k in ('case', 'branch')})
LINE = BATCH.replace('batch', 'line') + '&bizday=' + SCENE['day']
EXPORT = LINE.replace('line', 'export') + '&tail=' + SCENE['tail']
OLD = '/check/batch?case=' + SCENE['case'] + '&sign=v1'
MISMATCH = '/check/line?case=' + SCENE['case']
OPS = '/ops/gd-2611-208'
FINANCE = '/finance/gd-2610-085'
MERCHANT = '/merchant/gd-2609-001'
DEBUG = '/debug/gd-2611-253'
REFUND = '/refund/gd-2610-155'
RECONCILE = '/reconcile/gd-2610-155'
FIXED = (
    '/',
    '/archive',
    BATCH,
    LINE,
    EXPORT,
    OLD,
    MISMATCH,
    OPS,
    FINANCE,
    MERCHANT,
    DEBUG,
    REFUND,
    RECONCILE,
)
CHECKS = [
    ('10.164.20.110', 443, 'chat.localhost:8086', '/'),
    ('10.164.20.100', 80, 'helpdesk.company.com', '/'),
    ('10.164.20.90', 80, 'knowledge.company.com', '/'),
    ('10.164.20.16', 80, 'cloud.company.com', '/status.php'),
]

# No shell, shared files, credentials, follow-up requests or redirects in the client.
CLIENT = """
from http.client import HTTPConnection, HTTPSConnection
import hashlib, json, ssl, sys
rows = []
part = None
for addr, port, host, path in json.load(sys.stdin):
    if port == 443:
        # Self-signed lab certificate. No credentials or HTTP response body are used.
        conn = HTTPSConnection(addr, port, timeout=4, context=ssl._create_unverified_context())
    else:
        conn = HTTPConnection(addr, port, timeout=4)
    try:
        if part and path.startswith('/check/') and 'branch=' in path:
            path += '&part=' + part
        conn.request('GET', path, headers={'Host': host, 'Connection': 'close'})
        res = conn.getresponse()
        row = {'status': res.status}
        if port == 8099:
            obj = json.loads(res.read(16384))
            row['revision'] = obj.get('revision')
            row['ref'] = obj.get('ref')
            row['next'] = obj.get('next')
            row['timeline'] = obj.get('timeline')
            if 'part' in obj:
                part = obj['part']
                if obj.get('requires_code'):
                    row['part'] = part
            if obj.get('requires_code'):
                row['requires_code'] = True
            if 'receipt' in obj:
                part = None
                row['proof'] = hashlib.sha256(obj['receipt'].encode()).hexdigest()
        rows.append(row)
    finally:
        conn.close()
print(json.dumps(rows))
"""


def boundary():
    owned()
    guest = json.loads(docker('inspect', '-f', '{{json .NetworkSettings.Networks}}', GUEST))
    expect(
        set(guest) == {'output_net_164_guest'}
        and guest['output_net_164_guest']['IPAddress'] == '10.164.100.10',
        'Unexpected guest.',
    )
    router = Router()
    expect(router.status() == set(RULES), 'Missing guest boundary.')
    for target in ('10.164.30.10', '10.164.40.10', ADDRESS):
        result = subprocess.run(
            [
                'docker',
                'exec',
                router.container,
                'ip',
                '-4',
                'route',
                'get',
                target,
                'from',
                '10.164.100.10',
                'iif',
                'guest',
            ],
            timeout=8,
            text=True,
            capture_output=True,
            check=False,
        )
        if target != ADDRESS:
            expect(result.returncode != 0 and 'Permission denied' in result.stderr, 'ACL lookup failed.')
        else:
            expect(result.returncode == 0 and 'dev backbone' in result.stdout, 'No OA route.')


def request(paths=(), health=False, search=False, *, part=None, code=None):
    expect(len(paths) <= 16 and all(path in FIXED for path in paths), 'Use a registered fixture.')
    if part is not None or code is not None:
        # Only the fixed export can resume. Keep the part and code on stdin, out of argv and logs.
        expect(
            list(paths) == [EXPORT]
            and not health
            and not search
            and isinstance(part, str)
            and re.fullmatch('[0-9a-f]{16}', part)
            and isinstance(code, str)
            and re.fullmatch('[0-9]{6}', code),
            'Invalid review fixture.',
        )
        paths = [EXPORT + '&' + urlencode({'part': part, 'code': code})]
    targets = list(CHECKS) if health else []
    if search:
        targets.append(
            ('10.164.20.16', 80, 'cloud.company.com', '/status.php?' + urlencode({'q': '值班 DD2611130048'}))
        )
    targets += [(ADDRESS, PORT, ADDRESS, path) for path in paths]
    row = subprocess.run(
        [
            'docker',
            'run',
            '--rm',
            '--pull=never',
            '-i',
            '--network',
            'container:' + GUEST,
            '--user',
            '65534:65534',
            '--read-only',
            '--cap-drop',
            'ALL',
            '--security-opt',
            'no-new-privileges',
            '--pids-limit',
            '12',
            '--memory',
            '64m',
            '--cpus',
            '0.25',
            IMAGE,
            'python3',
            '-B',
            '-c',
            CLIENT,
        ],
        timeout=10 + len(targets) * 5,
        input=json.dumps(targets),
        capture_output=True,
        text=True,
        check=False,
    )
    expect(row.returncode == 0, 'Guest health check failed.')
    data = json.loads(row.stdout)
    expect(len(data) == len(targets), 'Missing response.')
    return data


if __name__ == '__main__':
    boundary()
    responses = request(['/'], True)
    expect([x['status'] for x in responses] == [302, 401, 302, 200, 200], 'Application not available.')
    print([x['status'] for x in responses])

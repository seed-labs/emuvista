#!/usr/bin/env python3
"""Retire only the original three H98 example employees through ERP's employee lifecycle."""

import argparse
import fcntl
import json
import os
import subprocess
import time
from pathlib import Path

from memory import OUTPUT, ROOT

ROSTER = {
    'EMP0001': [
        'Alice',
        'Chen',
        'alice@company.com',
        [
            'Employee',
            'Expense Approver',
            'Interviewer',
            'Leave Approver',
            'Projects Manager',
            'Projects User',
            'Purchase Manager',
            'Sales Manager',
            'Stock Manager',
        ],
    ],
    'EMP0002': ['Bob', 'Li', 'bob@company.com', ['Employee']],
    'EMP0003': [
        'Carol',
        'Wang',
        'carol@company.com',
        ['Accounts Manager', 'Employee', 'HR Manager', 'HR User', 'Leave Approver', 'Projects User'],
    ],
}
SNAPSHOT = ROOT / 'demo-before.json'
ERP = 'company-erp-backend'
DIRECTORY = 'company-identity-directory'

ERP_CODE = """
import os
import frappe

def inspect_staff(lock=False):
    people = {}
    for code, (first, last, email, roles) in roster.items():
        person = frappe.db.get_value('Employee', code,
            ['employee_number', 'user_id', 'company', 'status', 'first_name', 'last_name', 'modified'],
            as_dict=True, for_update=lock)
        if (not person or person.employee_number != code or person.user_id != email
                or person.company != 'Example Company' or person.status not in ('Active', 'Inactive')
                or [person.first_name, person.last_name] != [first, last]):
            raise ValueError('Unexpected employee: ' + code)
        user = frappe.db.get_value('User', email,
            ['username', 'email', 'enabled', 'user_type', 'custom_employee_id', 'first_name', 'last_name'],
            as_dict=True, for_update=lock)
        if (not user or user.username != code.lower() or user.email != email
                or user.user_type != 'System User' or user.custom_employee_id != code
                or [user.first_name, user.last_name] != [first, last]):
            raise ValueError('Unexpected user: ' + code)
        assigned = frappe.get_all('Has Role', filters={'parent': email, 'parenttype': 'User'}, pluck='role')
        if sorted(assigned) != roles or bool(user.enabled) != (person.status == 'Active'):
            raise ValueError('Unexpected ERP roles or state: ' + code)
        people[code] = {'active': bool(user.enabled), 'revision': str(person.modified)}
    staff = frappe.db.count('Employee', {'company': '杭州澄栈数智服务有限公司', 'status': 'Active',
                                         'name': ['in', ['CZ%04d' % i for i in range(1, 41)]]})
    if staff != 40:
        raise ValueError('The simulated workforce does not match the expected 40 active people.')
    return {'people': people, 'active_cz': staff}


os.chdir('/home/frappe/frappe-bench/sites')
frappe.init(site=os.environ['ERP_SITE'], sites_path=os.getcwd())
frappe.connect()
try:
    frappe.set_user('Administrator')
    current = inspect_staff(target is not None)
    if target is not None:
        if current != expected:
            raise ValueError('ERP changed during preflight.')
        order = ('EMP0001', 'EMP0002', 'EMP0003') if target else ('EMP0002', 'EMP0001', 'EMP0003')
        for code in order:
            employee = frappe.get_doc('Employee', code)
            employee.check_permission('write')
            employee.status = 'Active' if target else 'Inactive'
            employee.save()
        current = inspect_staff()
        if any(state['active'] != target for state in current['people'].values()):
            raise ValueError('ERP did not synchronize user status.')
        frappe.db.commit()
    print('H98_RESULT ' + json.dumps(current))
finally:
    frappe.db.rollback()
    frappe.destroy()
"""

DIRECTORY_CODE = """
from urllib.parse import urlencode
from initialize import admin_token, request

access = admin_token()
result = {}
for code, (first, last, email, _) in roster.items():
    query = urlencode({'username': code.lower(), 'exact': 'true'})
    user, = request('GET', '/admin/realms/company/users?' + query, token=access)
    if (user['username'] != code.lower() or user['email'] != email
            or [user['firstName'], user['lastName']] != [first, last]
            or user.get('attributes', {}).get('employee_id') != [code]
            or type(user.get('enabled')) is not bool):
        raise ValueError('Unexpected Keycloak identity: ' + code)
    result[code] = {'id': user['id'], 'active': user['enabled']}
print('H98_RESULT ' + json.dumps(result))
"""


def container(service):
    fields = (
        '{{.Id}} {{.State.Running}} {{.HostConfig.NetworkMode}} '
        '{{index .Config.Labels "com.docker.compose.service"}} '
        '{{index .Config.Labels "com.docker.compose.project.working_dir"}}'
    )
    parts = (
        subprocess.check_output(
            ['docker', 'inspect', '--type', 'container', '-f', fields, service], text=True, timeout=10
        )
        .strip()
        .split(maxsplit=4)
    )
    if parts[1:] != ['true', 'output_net_164_applications', service, str(OUTPUT)]:
        raise RuntimeError(f'Unexpected H98 service: {service}')
    return parts[0]


def invoke(service, code, target=None, expected=None):
    cmd = ['docker', 'exec', '-i']
    if service == ERP:
        cmd += ['-u', 'frappe', container(ERP), '/home/frappe/frappe-bench/env/bin/python', '-B', '-']
    else:
        cmd += ['-w', '/identity-config', container(DIRECTORY), 'python3', '-B', '-']
    script = f'import json\nroster = {ROSTER!r}\ntarget = {target!r}\nexpected = {expected!r}\n' + code
    result = subprocess.run(cmd, text=True, input=script, capture_output=True, timeout=60, check=False)
    rows = [
        line.removeprefix('H98_RESULT ')
        for line in result.stdout.splitlines()
        if line.startswith('H98_RESULT ')
    ]
    if result.returncode or len(rows) != 1:
        reason = next(
            (
                line
                for line in reversed(result.stderr.splitlines())
                if line.startswith(
                    ('ValueError: Unexpected ', 'ValueError: ERP ', 'ValueError: The simulated ')
                )
            ),
            'check the native employee and directory state',
        )
        raise RuntimeError(f'{service} operation failed: {reason}')
    return json.loads(rows[0])


def status():
    return {'erp': invoke(ERP, ERP_CODE), 'directory': invoke(DIRECTORY, DIRECTORY_CODE)}


def state(snapshot):
    if snapshot['erp']['active_cz'] != 40:
        raise ValueError('Unexpected synthetic company state.')
    flags = []
    for records in (snapshot['erp']['people'], snapshot['directory']):
        if set(records) != set(ROSTER):
            raise ValueError('Unexpected cohort.')
        flags.extend(r['active'] for r in records.values())
    if any(type(flag) is not bool for flag in flags) or len(set(flags)) != 1:
        raise ValueError('Mixed status. Wait for directory sync and inspect before retrying.')
    return flags[0]


def transition(action, before, path=SNAPSHOT):
    current = state(before)
    target = action == 'rollback'
    if current == target:
        return False
    if path.is_symlink() or path.parent.is_symlink():
        raise ValueError('A snapshot may not be a symlink.')
    if target:
        info = path.stat()
        if info.st_uid != os.getuid() or info.st_mode & 0o077:
            raise ValueError('Invalid snapshot permissions.')
        backup = json.loads(path.read_text())
        if not state(backup) or backup.get('disabled') != before['erp']:
            raise ValueError('No matching completed retirement snapshot.')
        if any(backup['directory'][code]['id'] != before['directory'][code]['id'] for code in ROSTER):
            raise ValueError('Directory identity changed.')
    else:
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        with path.open('x') as stream:
            os.fchmod(stream.fileno(), 0o600)
            json.dump(before, stream)
            stream.flush()
            os.fsync(stream.fileno())
    after = invoke(ERP, ERP_CODE, target, before['erp'])
    if not target:
        temp = path.with_suffix('.next')
        with temp.open('x') as stream:
            os.fchmod(stream.fileno(), 0o600)
            json.dump({**before, 'disabled': after}, stream)
            stream.flush()
            os.fsync(stream.fileno())
        temp.replace(path)
    for _ in range(12):
        time.sleep(5)
        users = invoke(DIRECTORY, DIRECTORY_CODE)
        if any(users[code]['id'] != before['directory'][code]['id'] for code in ROSTER):
            raise RuntimeError('Directory identity changed. Inspect the ERP snapshot.')
        if all(row['active'] == target for row in users.values()):
            return True
    raise RuntimeError('ERP committed. Keycloak did not converge within the observation window.')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        'action', nargs='?', choices=['plan', 'status', 'disable', 'rollback'], default='plan'
    )
    args = parser.parse_args()
    os.umask(0o077)
    with Path(__file__).open() as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        current = status()
        changed = False
        if args.action in ('disable', 'rollback'):
            changed = transition(args.action, current)
            current = status()
            if state(current) != (args.action == 'rollback'):
                raise RuntimeError('Post-check failed.')
        print(
            json.dumps(
                {
                    'action': args.action,
                    'changed': changed,
                    'active_cz': current['erp']['active_cz'],
                    'snapshot': SNAPSHOT.exists(),
                    'employees': {
                        k: {
                            'erp': current['erp']['people'][k]['active'],
                            'keycloak': current['directory'][k]['active'],
                        }
                        for k in ROSTER
                    },
                },
                indent=2,
            )
        )


if __name__ == '__main__':
    try:
        main()
    except (ValueError, OSError, RuntimeError, subprocess.SubprocessError, KeyError) as error:
        raise SystemExit(str(error))

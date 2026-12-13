#!/usr/bin/env python3
"""Verify H98 connectivity, leave approvals and optional commerce workflows."""

import argparse
import json
from pathlib import Path
import subprocess
from uuid import uuid4
from time import monotonic, sleep

HERE = Path(__file__).resolve().parent
VISITOR = 'hnode_163_visitor'
REMOTE = 'hnode_163_remote_employee'
OFFICE = 'hnode_164_office_employee'
ADMIN = 'hnode_164_admin'
CLOUD = 'hnode_164_cloud'
PORTAL = 'http://portal.company.com/'
OPERATIONS = 'http://ops.company.com/'
WALLET = 'http://www.company.com/wallet/'
LOGIN = 'http://login.company.com/realms/company/.well-known/openid-configuration'
DEVELOPER_PORTAL = 'https://developers.company.com:9443/devportal'
DIRECTORY = 'https://developers.company.com:8243/merchant-directory/1.0.0/stores'
AUDIT_HEALTH = 'http://audit.company.com:3000/api/health'


class Demo:
    def __init__(self, compose, project):
        self.compose = ['docker', 'compose', '-f', str(compose.resolve())]
        if project:
            self.compose.extend(['-p', project])

    def run(self, service, *arguments, input_data=None, timeout=90):
        return subprocess.run(
            [*self.compose, 'exec', '-T', service, *arguments], input=input_data,
            text=True, capture_output=True, timeout=timeout,
        )

    def curl(self, service, url, *arguments):
        return self.run(service, 'curl', '-kfsSL', '--connect-timeout', '3', '--max-time', '12',
                        *arguments, url)

    def require(self, result, reason):
        if result.returncode:
            raise RuntimeError(f'{reason}: {result.stderr or result.stdout}')
        return result.stdout

    def ready(self, service, url, timeout=360):
        deadline = monotonic() + timeout
        while True:
            result = self.curl(service, url)
            if result.returncode == 0:
                return result.stdout
            if monotonic() >= deadline:
                return self.require(result, f'{service} could not reach {url}')
            sleep(3)

    def check_workspace(self):
        result = subprocess.run([*self.compose, 'wait', 'company-commerce-initialize'],
                                text=True, capture_output=True, timeout=600)
        self.require(result, 'Workspace setup failed. Check logs for company-commerce-initialize')
        print('PASS: handbook, project tasks, shared file and API initialization')


def check_network(demo):
    website = 'http://www.company.com/'
    home = demo.ready(VISITOR, website)
    assert 'href="/wallet/"' in home and '支付钱包' in demo.ready(VISITOR, WALLET)
    assert len(json.loads(demo.ready(VISITOR, WALLET + 'profiles'))) >= 4
    assert 'login.company.com' in demo.ready(REMOTE, OPERATIONS)
    demo.ready(OFFICE, OPERATIONS)
    assert '蚂蚁集团' in home and '非官方演示环境' in home
    for path, heading in (
        ('alipay/', '支付宝服务目录'), ('merchant/', '支付宝商家平台'),
        ('open/', '支付宝开放平台'), ('partner/', '支付宝服务商平台'),
        ('help/', '支付宝服务大厅'), ('models/', '大模型服务平台'), ('jobs/', '加入蚂蚁'),
    ):
        assert f'href="/{path}"' in home, path
        assert f'<h1>{heading}</h1>' in demo.ready(VISITOR, website + path), path
    jobs = 'http://jobs.company.com/jobs'
    vacancies = demo.ready(VISITOR, jobs)
    assert '开放岗位' in vacancies
    for title in json.loads((HERE / 'company.json').read_text())['business']['openings']:
        assert title in vacancies, f'Missing public job listing: {title}'
    recruitment = demo.curl(VISITOR, jobs, '-o', '/dev/null', '-w', '%{url_effective}')
    assert demo.require(recruitment, 'Could not follow the recruitment redirect') == jobs + '/'
    assert '蚂蚁集团员工门户' in demo.ready(OFFICE, PORTAL)
    assert json.loads(demo.ready(OFFICE, LOGIN))['issuer'] == 'http://login.company.com/realms/company'
    assert '蚂蚁集团员工门户' in demo.ready(REMOTE, PORTAL)
    demo.require(demo.run(REMOTE, 'ip', '-4', 'addr', 'show', 'dev', 'company-tun'),
                 'VPN client has no tunnel interface')

    demo.ready(OFFICE, DEVELOPER_PORTAL)
    demo.ready(REMOTE, DEVELOPER_PORTAL)
    check_directory(demo)
    assert json.loads(demo.ready(ADMIN, AUDIT_HEALTH))['database'] == 'ok'
    # Confirm the private applications are up before treating blocked access as a pass.
    for service, url in (
        (VISITOR, 'http://10.164.30.130:2025/'), (OFFICE, 'http://10.164.30.130:2025/'),
        (VISITOR, PORTAL), (VISITOR, OPERATIONS), (VISITOR, LOGIN), (VISITOR, DEVELOPER_PORTAL),
        (VISITOR, DIRECTORY),
        ('hnode_164_website', PORTAL), (OFFICE, AUDIT_HEALTH), (REMOTE, AUDIT_HEALTH),
    ):
        result = demo.curl(service, url)
        assert result.returncode in (7, 28), f'{service} access to {url} returned {result.returncode}'

    # The same database listening socket is reachable from the approved application LAN.
    database = ['bash', '-c', 'timeout 4 bash -c "true > /dev/tcp/10.164.30.10/5432"']
    demo.require(demo.run(CLOUD, *database), 'Cloud application cannot reach its database')
    for service in (OFFICE, REMOTE, VISITOR):
        assert demo.run(service, *database).returncode != 0, f'{service} reached the data LAN'
    print('PASS: eight public pages, recruitment redirect, office and VPN access, private LAN boundaries')


def check_directory(demo):
    shops = json.loads(demo.ready(VISITOR, WALLET + 'stores'))['stores']
    for service in (OFFICE, REMOTE):
        assert json.loads(demo.ready(service, DIRECTORY))['stores'] == shops, service
    print('PASS: developer gateway matches wallet directory over office and VPN')
    return shops


def check_applications(demo):
    portal = demo.ready(OFFICE, PORTAL)
    for url in (OPERATIONS, 'http://login.company.com/realms/company/account/', 'http://erp.company.com/hrms',
                'http://erp.company.com/app/leave-application', 'http://erp.company.com/app/expense-claim',
                'http://erp.company.com/app/job-opening', 'http://erp.company.com/app/task',
                'http://erp.company.com/app/customer', 'http://erp.company.com/app/payment-entry',
                'http://cloud.company.com',
                'https://chat.company.com', 'http://knowledge.company.com',
                'http://projects.company.com', 'http://helpdesk.company.com',
                DIRECTORY, DEVELOPER_PORTAL, 'https://developers.company.com:9443/publisher'):
        assert f'href="{url}"' in portal, f'Employee portal is missing {url}'
        demo.ready(OFFICE, url)
    for url in (OPERATIONS, 'http://projects.company.com/', 'http://helpdesk.company.com/'):
        result = demo.curl(OFFICE, url, '-o', '/dev/null', '-w', '%{url_effective}')
        destination = demo.require(result, f'Could not follow the redirect for {url}')
        assert destination.startswith('http://login.company.com/realms/company/'), destination
    print('PASS: employee applications and company-login redirects')
    check_audit(demo)


def check_audit(demo):
    logs = demo.ready(ADMIN, 'http://10.164.40.21:3100/ready')
    assert 'ready' in logs.lower()
    marker = 'company_demo_audit=' + uuid4().hex
    query = 'http://10.164.40.21:3100/loki/api/v1/query_range'
    deadline = monotonic() + 45
    while True:
        demo.require(demo.curl(OFFICE, PORTAL + '?' + marker), 'Could not create a portal access event')
        result = demo.curl(ADMIN, query, '-G', '--data-urlencode', 'query={job="company_portal"}')
        if result.returncode == 0 and marker in result.stdout:
            break
        if monotonic() >= deadline:
            raise RuntimeError('Portal traffic did not reach the audit store')
        sleep(2)
    print('PASS: portal access record reached the audit store')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, default=Path('output'))
    parser.add_argument('--project', help='Compose project name, if explicitly set at startup')
    parser.add_argument('--commerce', action='store_true', help='Exercise wallet, refund, reconciliation and GLPI using simulated funds')
    parser.add_argument('--skip-leave', action='store_true', help='Repeat the checks without creating a leave application')
    args = parser.parse_args()
    demo = Demo(args.output / 'docker-compose.yml', args.project)
    check_network(demo)
    check_applications(demo)
    if args.commerce:
        demo.check_workspace()
        scenario = (HERE / 'commerce_workflow.py').read_text()
        report = demo.require(demo.run(OFFICE, 'python3', '-', input_data=scenario, timeout=240),
                              'Commerce workflow failed').strip()
        print(report)
        assert any(shop['id'] == 'books' for shop in check_directory(demo))
        marker = report.split()[-1]
        deadline = monotonic() + 45
        while True:
            logs = demo.curl(ADMIN, 'http://10.164.40.21:3100/loki/api/v1/query_range', '-G',
                             '--data-urlencode', 'query={job="company_operations"} |= "' + marker + '"')
            if logs.returncode == 0 and json.loads(logs.stdout)['data']['result']:
                break
            if monotonic() >= deadline:
                raise RuntimeError('No payment event in Loki')
            sleep(2)
        print('PASS: operation recorded in audit store')
    if args.skip_leave:
        return
    scenario = (HERE / 'leave_workflow.py').read_text()
    print(demo.require(demo.run(OFFICE, 'python3', '-', input_data=scenario),
                       'Employee leave workflow failed').strip())


if __name__ == '__main__':
    main()

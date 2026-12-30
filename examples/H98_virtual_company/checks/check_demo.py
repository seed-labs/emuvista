#!/usr/bin/env python3
"""Verify H98 connectivity, leave approvals and optional commerce workflows."""

import argparse
import json
from pathlib import Path
import subprocess
from uuid import uuid4
from time import monotonic, sleep, time_ns

HERE = Path(__file__).resolve().parent
SCENARIO = HERE.parent
VISITOR = 'hnode_163_visitor'
REMOTE = 'hnode_163_remote_employee'
OFFICE = 'hnode_164_office_employee'
BRANCH = 'hnode_164_branch_employee'
ADMIN = 'hnode_164_admin'
CLOUD = 'hnode_164_cloud'
PORTAL = 'http://portal.alipay.com/'
OPERATIONS = 'http://ops.alipay.com/'
WALLET = 'http://wallet.alipay.com/'
LOGIN = 'http://sso.alipay.com/realms/company/.well-known/openid-configuration'
DEVELOPER_PORTAL = 'https://developers.alipay.com:9443/devportal'
DIRECTORY = 'https://developers.alipay.com:8243/merchant-directory/1.0.0/stores'
AUDIT_HEALTH = 'http://audit.alipay.com:3000/api/health'


class Demo:
    def __init__(self, compose, project):
        self.output = compose.resolve().parent
        self.compose = ['docker', 'compose', '-f', str(compose.resolve())]
        if project:
            self.compose.extend(['-p', project])

    def run(self, service, *arguments, input_data=None, timeout=90):
        return subprocess.run(
            [*self.compose, 'exec', '-T', service, *arguments], input=input_data,
            text=True, capture_output=True, timeout=timeout,
        )

    def employee_workflow(self, source, *arguments, input_data='', timeout=90, onboarding=False):
        company = json.loads((self.output / 'company-erp/config/company.json').read_text())
        employees = company['employees']
        passwords = {key: person['password'] for person in employees for key in (person['id'], person['email'])}
        if onboarding:
            deployed = self.output / 'initial-logins.json'
            passwords['Administrator'] = (json.loads(deployed.read_text())['administrators']['erp']
                                          if deployed.exists() else 'ERPAdminDemo123!')
        return self.run(OFFICE, 'python3', '-c', source, *arguments,
                        input_data=json.dumps(passwords) + '\n' + input_data, timeout=timeout)

    def curl(self, service, url, *arguments):
        return self.run(service, 'curl', '-kfsSL', '-b', '', '--connect-timeout', '3', '--max-time', '12',
                        *arguments, url)

    def require(self, result, reason):
        if result.returncode:
            details = '\n'.join(part.strip() for part in (result.stdout, result.stderr) if part)
            raise RuntimeError(f'{reason}: {details}')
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

    def public_checks(self, args):
        flags = []
        if args.public or args.onboard:
            result = subprocess.run([*self.compose, 'wait', 'company-bank-initialize'],
                                    text=True, capture_output=True, timeout=600)
            self.require(result, 'Partner bank setup failed')
            flags.append('--public')
        if args.onboard:
            flags.append('--onboard')
        if args.models:
            self.ready('company-local-model', 'http://127.0.0.1:8189/health', timeout=180)
            flags.append('--models')
        # Keep the office image free of test files. Only the scripts live in the
        # temporary directory. Generated demo credentials travel over stdin.
        files = {name: (HERE / name).read_text() for name in
                 ('leave_workflow.py', 'commerce_workflow.py', 'public_workflow.py')}
        runner = """
import json, runpy, sys, tempfile
from pathlib import Path
passwords = json.loads(sys.stdin.readline())
with tempfile.TemporaryDirectory() as folder:
    for name, source in json.loads(sys.stdin.readline()).items():
        Path(folder, name).write_text(source)
    sys.path.insert(0, folder)
    import commerce_workflow, leave_workflow
    commerce_workflow.EMPLOYEE_PASSWORDS.update(passwords)
    leave_workflow.EMPLOYEE_PASSWORDS.update(passwords)
    runpy.run_module('public_workflow', run_name='__main__')
"""
        payload = json.dumps(files) + '\n' + (args.output / 'demo-wallet.json').read_text()
        result = self.employee_workflow(runner, *flags, input_data=payload, timeout=520, onboarding=args.onboard)
        print(self.require(result, 'Public workflow failed').strip())

    def check_workspace(self):
        result = subprocess.run([*self.compose, 'wait', 'company-commerce-initialize'],
                                text=True, capture_output=True, timeout=600)
        self.require(result, 'Workspace setup failed. Check logs for company-commerce-initialize')
        print('PASS: handbook, project tasks, shared file and API initialization')


def check_campus(demo):
    for router, interfaces in {
        'core': ('hq_a', 'hq_b', 'hq_branch'), 'dc_a': ('hq_a', 'dc_link'),
        'dc_b': ('hq_b', 'dc_link', 'branch_b'), 'regional': ('hq_branch', 'branch_b'),
    }.items():
        name = 'rnode_164_' + router
        peers = demo.require(demo.run(name, 'birdc', 'show', 'ospf', 'neighbors'), name)
        for interface in interfaces:
            assert any('Full/' in row and interface in row.split() for row in peers.splitlines()), peers
    for router, host, link in [('dc_a', '10.164.21.90', 'dc_link'), ('regional', '10.164.21.80', 'branch_b'),
                               ('regional', '10.164.20.17', 'hq_branch')]:
        routes = demo.require(demo.run('rnode_164_' + router, 'ip', 'route', 'get', host), router)
        # The branch can also reach DC A via DC B at equal cost.
        if router == 'regional' and host == '10.164.20.17':
            assert 'dev hq_branch ' in routes or 'dev branch_b ' in routes, routes
        else:
            assert f'dev {link} ' in routes, routes
    for client in (OFFICE, BRANCH, REMOTE):
        # BookStack auto-submits its SAML form in a browser, but curl stops here.
        assert 'wiki.alipay.com/saml2/login' in demo.ready(client, 'http://wiki.alipay.com/'), client
        for service in ('http://projects.alipay.com/', OPERATIONS + 'office'):
            assert 'sso.alipay.com' in demo.ready(client, service), (client, service)
    print('PASS: OSPF neighbors, inter-DC forwarding and employee access from HQ, branch and VPN')


def check_failover(demo):
    """Opt-in interruption of the simulated inter-DC link, never a host interface."""
    routers = {'rnode_164_dc_a': ('10.164.21.90', 'hq_a'),
               'rnode_164_dc_b': ('10.164.20.120', 'hq_b')}

    def wait_for_route(direct):
        deadline = monotonic() + 75
        for router, (host, alternate) in routers.items():
            interface = 'dc_link' if direct else alternate
            while True:
                result = demo.run(router, 'ip', 'route', 'get', host)
                if result.returncode == 0 and f'dev {interface} ' in result.stdout:
                    break
                if monotonic() >= deadline:
                    raise RuntimeError(f'{router} expected {interface} to {host}: {result.stdout or result.stderr}')
                sleep(1)
        probe = demo.run('company-commerce-api', 'curl', '-sS', '--max-time', '8', '-o', '/dev/null',
                         '-w', '%{http_code}', '-H', 'Host: wiki.alipay.com', 'http://10.164.21.90/')
        status = demo.require(probe, 'DC A could not reach the knowledge base in DC B')
        assert status.startswith(('2', '3')), status

    wait_for_route(True)
    try:
        for router in routers:
            demo.require(demo.run(router, 'ip', 'link', 'set', 'dc_link', 'down'), router)
        wait_for_route(False)
        print('PASS: inter-DC service request routed through HQ during the link outage')
    finally:
        results = [demo.run(router, 'ip', 'link', 'set', 'dc_link', 'up') for router in routers]
        for result in results:
            demo.require(result, 'Could not restore the simulated inter-DC link')
        wait_for_route(True)
    print('PASS: direct inter-DC route and service access restored')


def check_network(demo):
    website = 'http://www.alipay.com/'
    home = demo.ready(VISITOR, website)
    assert 'wallet.alipay.com' not in home and '个人钱包' not in home
    assert 'data-site="personal"' in demo.ready(VISITOR, WALLET)
    for removed in (website + 'wallet/', WALLET + 'profiles'):
        response = demo.curl(VISITOR, removed, '-o', '/dev/null', '-w', '%{http_code}')
        assert response.stdout == '404', removed
    assert 'sso.alipay.com' in demo.ready(REMOTE, OPERATIONS)
    demo.ready(OFFICE, OPERATIONS)
    assert '蚂蚁集团' in home and 'EmuVista 企业服务站' in home
    for path, heading in (
        ('alipay/', '支付宝服务目录'), ('merchant/', '支付宝商家平台'),
        ('open/', '支付宝开放平台'), ('partner/', '支付宝服务商平台'),
        ('help/', '支付宝服务大厅'), ('models/', '大模型服务平台'), ('jobs/', '加入蚂蚁'),
    ):
        assert f'href="/{path}"' in home, path
        page = demo.ready(VISITOR, website + path)
        assert f'<h1>{heading}</h1>' in page and 'wallet.alipay.com' not in page, path
        roles = {'merchant/':'store','partner/':'provider','open/':'developer','help/':'support'}
        if path in roles:
            assert f'href="/{path}console/"' in page
            role = roles[path]
            console = demo.ready(VISITOR, website + path + 'console/')
            assert f'data-site="{role}"' in console
    jobs = website + 'jobs'
    assert '/visitor/assets/visitor.js' in demo.ready(VISITOR, jobs)
    board = json.loads(demo.ready(VISITOR, website + 'visitor/jobs'))
    vacancies = [row['job_title'] for row in board['openings']]
    for title in json.loads((SCENARIO / 'company.json').read_text())['business']['openings']:
        assert title in vacancies, f'Missing public job listing: {title}'
    recruitment = demo.curl(VISITOR, jobs, '-o', '/dev/null', '-w', '%{url_effective}')
    assert demo.require(recruitment, 'Could not follow the recruitment redirect') == jobs + '/'
    assert 'kc-form-login' in demo.ready(OFFICE, PORTAL)
    assert json.loads(demo.ready(OFFICE, LOGIN))['issuer'] == 'http://sso.alipay.com/realms/company'
    assert 'kc-form-login' in demo.ready(REMOTE, PORTAL)
    demo.require(demo.run(REMOTE, 'ip', '-4', 'addr', 'show', 'dev', 'company-tun'),
                 'VPN client has no tunnel interface')

    demo.ready(OFFICE, DEVELOPER_PORTAL)
    demo.ready(REMOTE, DEVELOPER_PORTAL)
    check_campus(demo)
    check_directory(demo)
    assert json.loads(demo.ready(ADMIN, AUDIT_HEALTH))['database'] == 'ok'
    # Confirm the private applications are up before treating blocked access as a pass.
    for service, url in (
        (VISITOR, 'http://10.164.30.130:2025/'), (OFFICE, 'http://10.164.30.130:2025/'),
        (VISITOR, PORTAL), (VISITOR, OPERATIONS), (VISITOR, LOGIN), (VISITOR, DEVELOPER_PORTAL),
        (VISITOR, DIRECTORY),
        (VISITOR, 'http://wiki.alipay.com/'), (BRANCH, AUDIT_HEALTH),
        ('hnode_164_website', PORTAL), ('hnode_164_payments', PORTAL), (OFFICE, AUDIT_HEALTH), (REMOTE, AUDIT_HEALTH),
    ):
        result = demo.curl(service, url)
        assert result.returncode in (7, 28), f'{service} access to {url} returned {result.returncode}'

    # The same database listening socket is reachable from the approved application LAN.
    for database, client in (('10.164.30.10', CLOUD), ('10.164.31.80', 'company-projects-web')):
        connection = ['timeout', '4', 'bash', '-c', f'true > /dev/tcp/{database}/5432']
        demo.require(demo.run(client, *connection), f'{client} cannot reach its database')
        for service in (OFFICE, BRANCH, REMOTE, VISITOR):
            assert demo.run(service, *connection).returncode in (1, 124), f'{service} isolation at {database}'
    print('PASS: eight public pages, recruitment redirect, office and VPN access, private LAN boundaries')


def check_directory(demo):
    shops = json.loads(demo.ready(VISITOR, WALLET + 'stores'))['stores']
    for service in (OFFICE, BRANCH, REMOTE):
        assert json.loads(demo.ready(service, DIRECTORY))['stores'] == shops, service
    print('PASS: developer gateway matches wallet directory over office and VPN')
    return shops


def check_applications(demo):
    check = (HERE / 'employee_login.py').read_text()
    portal = demo.require(demo.employee_workflow(check), 'Employee sign-in failed')
    print('PASS: portal login, transparent SSO to operations, isolated logout')
    for url in (OPERATIONS, OPERATIONS + 'office', 'http://erp.alipay.com/hrms',
                'http://erp.alipay.com/app/leave-application', 'http://erp.alipay.com/app/expense-claim',
                'http://erp.alipay.com/app/job-opening', 'http://erp.alipay.com/app/task',
                'http://erp.alipay.com/app/customer', 'http://erp.alipay.com/app/payment-entry',
                'http://cloud.alipay.com',
                'https://chat.alipay.com', 'http://wiki.alipay.com',
                'http://projects.alipay.com', 'http://helpdesk.alipay.com',
                DIRECTORY, DEVELOPER_PORTAL, 'https://developers.alipay.com:9443/publisher'):
        assert f'href="{url}"' in portal, f'Employee portal is missing {url}'
        demo.ready(OFFICE, url)
    for url in (OPERATIONS, 'http://projects.alipay.com/', 'http://helpdesk.alipay.com/'):
        result = demo.curl(OFFICE, url, '-o', '/dev/null', '-w', '%{url_effective}')
        destination = demo.require(result, f'Could not follow the redirect for {url}')
        assert destination.startswith('http://sso.alipay.com/realms/company/'), destination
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


def check_security(demo):
    """Check fresh observations from both DMZ sites and all three network probes."""
    loki = 'http://10.164.40.21:3100'
    demo.ready(ADMIN, loki + '/ready')
    started = time_ns()
    missing = {'website', 'wallet', 'edge', 'core', 'vpn', 'sensor'}
    deadline = monotonic() + 75
    while missing:
        for source, url in [('website', 'http://www.alipay.com/'), ('wallet', WALLET)]:
            if source in missing:
                demo.require(demo.curl(VISITOR, url), f'{source} is unavailable')
        result = demo.curl(ADMIN, loki + '/loki/api/v1/query_range', '-G',
                           '--data-urlencode', 'query={job="company_security"} | json | event!="alert"',
                           '--data-urlencode', f'start={started}', '--data-urlencode', 'limit=1000')
        if not result.returncode:
            for stream in json.loads(result.stdout)['data']['result']:
                missing.discard(stream['stream'].get('source'))
        if missing and monotonic() >= deadline:
            raise RuntimeError('Missing security reports from ' + ', '.join(sorted(missing)))
        if missing:
            sleep(3)
    print('PASS: live DMZ, firewall, VPN and sensor records reached Loki')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, default=SCENARIO / 'output',
                        help='Compiled project directory. Defaults to %(default)s')
    parser.add_argument('--project', help='Compose project name, if explicitly set at startup')
    parser.add_argument('--security-only', action='store_true', help='Check the security pipeline only')
    parser.add_argument('--failover', action='store_true',
                        help='Temporarily disable the simulated inter-DC link and verify OSPF recovery')
    parser.add_argument('--all', action='store_true',
                        help='Run all business workflows on fresh demo data. Link failover remains opt-in.')
    parser.add_argument('--commerce', action='store_true', help='Exercise wallet, refund, reconciliation and GLPI using simulated funds')
    parser.add_argument('--enterprise', action='store_true', help='Exercise ERPNext stock, payments, payroll and expenses')
    parser.add_argument('--onboard', action='store_true', help='Also create a simulated employee and verify directory sync')
    parser.add_argument('--models', action='store_true', help='Exercise all three local model interfaces')
    parser.add_argument('--public', action='store_true', help='Run public customer and bank workflows on fresh simulation data')
    parser.add_argument('--skip-leave', action='store_true', help='Repeat the checks without creating a leave application')
    args = parser.parse_args()
    if args.all:
        args.commerce = args.onboard = args.enterprise = args.models = True
    demo = Demo(args.output / 'docker-compose.yml', args.project)
    if args.security_only:
        check_security(demo)
        return
    check_network(demo)
    check_applications(demo)
    if args.all:
        check_security(demo)
    if args.failover:
        check_failover(demo)
    if args.commerce:
        demo.check_workspace()
        scenario = (HERE / 'commerce_workflow.py').read_text()
        accounts = (args.output / 'demo-wallet.json').read_text()
        report = demo.require(demo.employee_workflow(scenario, input_data=accounts, timeout=240),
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
    if args.public or args.onboard or args.models:
        demo.public_checks(args)
    if not args.skip_leave or args.enterprise:
        scenario = (HERE / 'leave_workflow.py').read_text()
    if not args.skip_leave:
        print(demo.require(demo.employee_workflow(scenario),
                           'Employee leave workflow failed').strip())
    if args.enterprise:
        print(demo.require(demo.employee_workflow(scenario, '--enterprise', timeout=180),
                           'Enterprise workflow failed').strip())


if __name__ == '__main__':
    main()

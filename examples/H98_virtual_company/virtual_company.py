#!/usr/bin/env python3
"""Deploy company applications on the shared company network."""

import argparse
import csv
import io
import json
import os
from pathlib import Path
import re
import sys
import secrets
from zipfile import ZipFile
from tempfile import NamedTemporaryFile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT))

from seedemu.compiler import Docker, Platform
from seedemu.containerBundle import InternetMap
from seedemu.core import Binding, Filter
from examples.H00_mini_internet import DNS_RESOLVER, host_zone
from examples.H01_mini_internet_with_company import COMPANY_ASN, COMPANY_DOMAIN, build_emulator
from examples.H01_mini_internet_with_company.campus import PRIMARY, SECONDARY
from examples.H01_mini_internet_with_company.mini_internet_with_company import VPN_NETWORK, address, subnet
from emuvista.bundles.AuditBundle import AuditBundle
from emuvista.bundles.CommerceBundle import CommerceBundle
from emuvista.bundles.PaymentBundle import PaymentBundle
from emuvista.bundles.ERPBundle import ERPBundle
from emuvista.bundles.HelpdeskBundle import HelpdeskBundle
from emuvista.bundles.IdentityBundle import IdentityBundle
from emuvista.bundles.KnowledgeBundle import KnowledgeBundle
from emuvista.bundles.OpenPlatformBundle import OpenPlatformBundle
from emuvista.bundles.ProjectBundle import ProjectBundle
from emuvista.bundles.WorkChatBundle import WorkChatBundle
from emuvista.services.CloudDriveService import CloudDriveService
from examples.H98_virtual_company.deployment.compose import prepare_compose, write_compose
from examples.H98_virtual_company.deployment.portal import AUDIT_COLLECTOR_IP, PORTAL_IP, install_portal
from examples.H98_virtual_company.security import SENSOR_IP, install_security


COMMERCE_IP = address('applications', 120)
DEVELOPER_IP = address('applications', 19)
# Application bundle, host offset, application and database counts, campus networks.
APPLICATIONS = {
    'chat': (WorkChatBundle, 110, 2, 4, PRIMARY),
    'erp': (ERPBundle, 60, 6, 2, PRIMARY),
    'projects': (ProjectBundle, 80, 4, 1, SECONDARY),
    'knowledge': (KnowledgeBundle, 90, 2, 1, SECONDARY),
    'helpdesk': (HelpdeskBundle, 100, 3, 1, PRIMARY),
}


def configure_wallet_accounts(wallets, state):
    saved = state / 'wallet-passwords.json' if state else None
    if saved and saved.exists():
        passwords = json.loads(saved.read_text())
    else:
        demo = json.loads(Path(__file__).with_name('wallet-logins.json').read_text())
        passwords = {}
        for wallet in wallets:
            key = wallet['key']
            passwords[key] = secrets.token_hex(12) if wallet['type'] == 'internal' else demo[key]
        if saved:
            passwords = save_initial_logins(saved, passwords)
    if saved and 'provider' not in passwords:
        raise ValueError('This state predates separate wallets. Use a new --state directory.')
    if saved and 'clearing' not in passwords:
        # Preserve the native ledger's initialization fingerprint for older state.
        wallets = [wallet for wallet in wallets if wallet['type'] != 'internal']
    return [{**wallet, 'password': passwords[wallet['key']]} for wallet in wallets]


def wallet_labels(state, code):
    """Keep the original names when reopening an already-imported ledger."""
    def names(data):
        values = []
        for table in ('community.csv', 'currency.csv'):
            with data.open(table) as stream, io.TextIOWrapper(stream, encoding='utf-8') as reader:
                values.append(next(csv.DictReader(reader))['name'])
        return tuple(values)

    for filename in ('initial-data.zip', 'h20-initial-data.zip'):
        if state and (archive := state / 'payment' / filename).is_file():
            with ZipFile(archive) as saved:
                if 'community.csv' in saved.namelist():
                    return names(saved)
                with saved.open(f'group-{code}.zip') as group, ZipFile(group) as data:
                    return names(data)
    return '支付宝', 'Yuan'


def admin_password():
    while True:
        value = secrets.token_urlsafe(24)
        if all(re.search(pattern, value) for pattern in ('[A-Z]', '[a-z]', '[0-9]', '[-_]')):
            return value


def initial_logins(state):
    """Keep the credentials used when a persistent site's native accounts were created."""
    saved = state / 'initial-logins.json' if state else None
    if saved and saved.exists():
        return json.loads(saved.read_text())
    company = json.loads(Path(__file__).with_name('company.json').read_text())
    administrators = {
        'identity': 'IdentityAdminDemo123!', 'erp': 'ERPAdminDemo123!',
        'projects': 'ProjectAdminDemo123!', 'helpdesk': 'HelpdeskAdminDemo123!',
        'chat': 'WorkChatAdminDemo123!', 'audit': 'CompanyAuditDemo123!',
    }
    legacy = state and (state / 'wallet-passwords.json').is_file()
    logins = {
        'employees': {person['id']: 'EmployeeDemo123!' if legacy else person['password']
                      for person in company['employees']},
        'onboardingPassword': 'EmployeeDemo123!' if legacy else company['onboardingPassword'],
        'administrators': administrators if legacy else {key: admin_password() for key in administrators},
    }
    return save_initial_logins(saved, logins) if saved else logins


def save_initial_logins(path, values):
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        write_logins(path, values)
    except FileExistsError:
        return json.loads(path.read_text())
    return values


def write_logins(path, logins):
    # Publish only a fully written 0600 file, without replacing another builder's credentials.
    with NamedTemporaryFile('w', dir=path.parent) as staging:
        json.dump(logins, staging, indent=2)
        staging.write('\n')
        staging.flush()
        os.link(staging.name, path)


def createworld(state=None, logins=None, *, application_rules=()):
    """Build the company before render, leaving room for experiment-specific layers."""
    state = Path(state).resolve() if state else None
    logins = initial_logins(state) if logins is None else logins
    emu = build_emulator(wallet=COMMERCE_IP, multisite=True, security_sensor=SENSOR_IP, application_rules=[
        *application_rules,
        f'-s {COMMERCE_IP} -d {AUDIT_COLLECTOR_IP} -p udp --dport 1515',
        f'-s {PORTAL_IP} -d {AUDIT_COLLECTOR_IP} -p udp --dport 1514',
        *(f'-s {source} -d {DEVELOPER_IP} -p tcp -m multiport --dports 9443,8243'
          for source in (subnet('office'), subnet('branch'), VPN_NETWORK)),
        # DC A provisions the collaboration apps. DC B uses central SSO and LDAP.
        *(f'-s {address("applications", offset)} -d {subnet("collaboration")} '
          '-p tcp -m multiport --dports 80,443,8080' for offset in (70, 71, 72, 122)),
        *(f'-s {COMMERCE_IP} -d {address("collaboration", offset)} -p tcp --dport 80'
          for offset in (80, 90)),
        f'-s {subnet("collaboration")} -d {address("applications", 70)} -p tcp --dport 80',
        f'-s {subnet("collaboration")} -d {address("data", 71)} -p tcp --dport 389',
    ])
    install_security(emu, AUDIT_COLLECTOR_IP)
    configuration = json.loads(Path(__file__).with_name('company.json').read_text())
    for person in configuration['employees']:
        person['password'] = logins['employees'].get(person['id'], person['password'])
    identity = IdentityBundle(emu, name='company-identity', resolver=DNS_RESOLVER)
    identity.setHostname('sso.' + COMPANY_DOMAIN)
    identity.setInitialConfiguration({**configuration, 'adminPassword': logins['administrators']['identity'],
        'onboardingPassword': logins['onboardingPassword'], 'staff_apps': {
        'company-portal': '员工门户', 'company-commerce': '业务运营与员工工作台',
        'company-projects': '项目管理', 'company-helpdesk': '工单与资产',
    }})
    if state:
        identity.setSavePath(state / 'identity')
    identity.registerClient('company-portal', [f'http://portal.{COMPANY_DOMAIN}/sso/callback'])
    cloud = CloudDriveService(saveState=bool(state), savePath=str(Path(state or '.') / 'cloud'))
    cloud.createDatabase('company_cloud_db')
    cloud.createObjectStorage('company_cloud_storage')
    drive = cloud.createDrive('company_cloud')
    drive.setDatabase('company_cloud_db')
    drive.setObjectStorage('company_cloud_storage')
    drive.setServerNames(['cloud.' + COMPANY_DOMAIN])
    drive.setAdminCredentials('admin', 'CompanyDrive123!')
    drive.connectIdentity(identity)
    emu.addLayer(cloud)
    for vnode, host in [
        ('company_cloud', 'cloud'),
        ('company_cloud_db', 'database1'),
        ('company_cloud_storage', 'storage'),
    ]:
        emu.addBinding(Binding(f'^{vnode}$', filter=Filter(asn=COMPANY_ASN, nodeName=f'^{host}$')))
    host_zone(emu, COMPANY_DOMAIN).addRecord(f'cloud A 10.{COMPANY_ASN}.20.16')

    bundles = {}
    for name, (bundle_class, offset, _, _, networks) in APPLICATIONS.items():
        bundle = bundle_class(emu, name='company-' + name, resolver=DNS_RESOLVER)
        label = 'wiki' if name == 'knowledge' else name
        bundle.setHostname(label + '.' + COMPANY_DOMAIN)
        settings = dict(configuration)
        if name in logins['administrators']:
            settings['adminPassword'] = logins['administrators'][name]
        bundle.setInitialConfiguration(settings).connectIdentity(identity)
        if state:
            bundle.setSavePath(state / name)
        host_zone(emu, COMPANY_DOMAIN).addRecord(f'{label} A {address(networks[0], offset)}')
        bundles[name] = bundle
    bundles['erp'].connectChat(bundles['chat'])
    host_zone(emu, COMPANY_DOMAIN).addRecord(f'sso A 10.{COMPANY_ASN}.20.70')
    host_zone(emu, COMPANY_DOMAIN).addRecord(f'audit A {address("management", 20)}')
    host_zone(emu, COMPANY_DOMAIN).addRecord(f'developers A {DEVELOPER_IP}')
    platform = OpenPlatformBundle(emu, f'developers.{COMPANY_DOMAIN}',
                                  state=state / 'open-platform' if state else None)
    settings = json.loads(Path(__file__).with_name('commerce.json').read_text())
    settings['audit'] = AUDIT_COLLECTOR_IP
    settings['employees'] = [{key: person[key] for key in ('id', 'firstName', 'lastName', 'email', 'department')}
                             for person in configuration['employees']]
    settings['services'] = {
        title: {'host': address(lan, offset), 'port': 80, 'owner': 'emp0001'}
        for title, lan, offset in [('统一身份', 'applications', 70), ('人事与财务', 'applications', 60),
                                   ('员工门户', 'applications', 17), ('知识库', 'collaboration', 90),
                                   ('项目管理', 'collaboration', 80), ('服务台', 'applications', 100)]
    }
    settings['services']['商家目录'] = {'host': DEVELOPER_IP, 'port': 8243, 'owner': 'emp0001'}
    settings['recruiters'] = [p['id'].lower() for p in configuration['employees'] if 'HR Manager' in p['roles']]
    settings['workspace'] = {
        'tasks': configuration['business']['tasks'],
        'employees': [person['id'] for person in configuration['employees']],
        'publisher': platform.getURL(),
        'consumers': {'cloud': 'cloud-cloud-' + COMPANY_DOMAIN.replace('.', '-'),
                      'projects': 'company-projects', 'knowledge': 'company-knowledge'},
        'dependencies': {f'hnode_{COMPANY_ASN}_cloud': {'condition': 'service_healthy'},
                         'company-erp-frontend': {'condition': 'service_healthy'},
                         'company-knowledge-initialize': {'condition': 'service_completed_successfully'},
                         'company-projects-web': {'condition': 'service_healthy'}},
    }
    settings['wallets'] = configure_wallet_accounts(settings['wallets'], state)
    payment = PaymentBundle(emu, name='company-payment', resolver=DNS_RESOLVER,
                            images={'app': 'emuvista/ant-wallet-ui:1.0'})
    wallet_name, currency_name = wallet_labels(state, settings['code'])
    payment.setInitialConfiguration({'groups': [{
        'code': settings['code'], 'name': wallet_name,
        'currency': {'name': currency_name, 'symbol': 'CNY', 'rate': 1},
        'users': [{k: w[k] for k in ('name', 'email', 'password', 'balance')} for w in settings['wallets']],
    }]})
    if state:
        payment.setSavePath(state / 'payment')
    commerce = CommerceBundle(emu, identity, payment, bundles['helpdesk'], bundles['erp'], bundles['chat'],
                              DNS_RESOLVER, 'ops.' + COMPANY_DOMAIN, settings,
                              state=state / 'commerce' if state else None)
    host_zone(emu, COMPANY_DOMAIN).addRecord(f'ops A {address("applications", 121)}')
    erp = bundles['erp'].getURL()
    install_portal(emu, {
        '员工服务': {
            '我的待办与权限': commerce.getURL() + '/office',
            '业务交接': commerce.getURL() + '/office#handover',
            '内部邮箱与会议': commerce.getURL() + '/office#mail',
            '设备与服务申请': commerce.getURL() + '/office#asset',
            '人事与审批': erp + '/hrms',
            '请假申请': erp + '/app/leave-application',
            '费用报销': erp + '/app/expense-claim',
            '招聘岗位': erp + '/app/job-opening',
        },
        '支付宝商家与开放平台运营': {
            '账户与授权管理': commerce.getURL() + '/office#account',
            '内容、会员与营销': commerce.getURL() + '/office#campaign',
            '金融与生活服务': commerce.getURL() + '/office#catalog',
            '历史订单查询': commerce.getURL() + '/office#history',
            '业务数据报表': commerce.getURL() + '/office#reports',
            '业务运营中心': commerce.getURL() + '/',
            '商户签约与授权': commerce.getURL() + '/#stores',
            '小程序审核': commerce.getURL() + '/#apps',
            '支付与退款': commerce.getURL() + '/#payments',
            '交易风控': commerce.getURL() + '/#risk',
            '清算对账': commerce.getURL() + '/#settlement',
            '客户服务': commerce.getURL() + '/#support',
            '商户档案': erp + '/app/customer',
            '接入与审核任务': erp + '/app/task',
            '收付款凭证': erp + '/app/payment-entry',
            '客服与工单': bundles['helpdesk'].getURL(),
            '商家目录 API': f'https://developers.{COMPANY_DOMAIN}:8243/merchant-directory/1.0.0/stores',
            '开发者入口': platform.getURL() + '/devportal',
            'API 发布管理': platform.getURL() + '/publisher',
        },
        '团队协作': {
            '研发变更与发布': commerce.getURL() + '/office#release',
            '应用监控与值班': commerce.getURL() + '/office#health',
            '企业网盘': 'http://cloud.' + COMPANY_DOMAIN,
            '内部知识库': bundles['knowledge'].getURL(),
            '工作聊天': bundles['chat'].getURL(),
            '项目管理': bundles['projects'].getURL(),
        },
    }, gateway=address('applications', 121))
    audit = AuditBundle(emu, hostname='audit.' + COMPANY_DOMAIN, state=state / 'audit' if state else None,
                        admin_password=logins['administrators']['audit'], security=True)
    # All application clients must be registered before the directory is installed.
    bundles.update(payment=payment, commerce=commerce, identity=identity, audit=audit, platform=platform)
    return emu, bundles


def createcompiler(emu, bundles, platform=Platform.AMD64):
    """Attach company containers to the rendered campus networks."""
    asn = str(COMPANY_ASN)
    bundles['payment'].addInternalNetwork(asn, 'data', [address('data', i) for i in range(130, 144)],
                                          default_route=address('data', 254))
    bundles['commerce'].addInternalNetwork(asn, 'applications',
                                           [COMMERCE_IP, address('applications', 121), address('applications', 122)])
    bundles['platform'].addInternalNetwork(asn, 'applications', [DEVELOPER_IP])
    bundles['audit'].addInternalNetwork(asn, 'management', [address('management', i) for i in (20, 21, 22)])
    for name, (_, offset, app_count, data_count, networks) in APPLICATIONS.items():
        for lan, count in zip(networks, (app_count, data_count)):
            bundles[name].addInternalNetwork(asn, lan, [address(lan, offset + n) for n in range(count)])
    for lan, count in (('applications', 3), ('data', 2)):
        bundles['identity'].addInternalNetwork(asn, lan, [address(lan, 70 + n) for n in range(count)])

    compiler = Docker(platform=platform)
    internet_map = InternetMap(emu)
    internet_map.setPorts([8080, 8084])
    compiler.addContainerBundle(internet_map)
    for bundle in bundles.values():
        compiler.addContainerBundle(bundle)
    return compiler


def parse_args(description):
    parser = argparse.ArgumentParser(description=description)
    parser.add_argument('--output', type=Path, default=Path('output'))
    parser.add_argument('--platform', choices=['amd', 'arm'], default='amd')
    parser.add_argument('--state', type=Path)
    args = parser.parse_args()
    args.output = args.output.resolve()
    if args.state:
        args.state = args.state.resolve()
        if args.state.is_relative_to(args.output):
            parser.error('state must be outside output')
    return args


def compile_company(emu, bundles, args, logins):
    """Compile once and return the Compose project for the selected scenario."""
    emu.render()
    platform = Platform.AMD64 if args.platform == 'amd' else Platform.ARM64
    emu.compile(createcompiler(emu, bundles, platform), str(args.output), override=True)
    write_logins(args.output / 'initial-logins.json', logins)
    return prepare_compose(args.output)


def main():
    args = parse_args(__doc__)
    logins = initial_logins(args.state)
    emu, bundles = createworld(args.state, logins)
    project = compile_company(emu, bundles, args, logins)
    write_compose(args.output, project, 'h98')


if __name__ == '__main__':
    main()

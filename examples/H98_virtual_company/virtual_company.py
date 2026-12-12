#!/usr/bin/env python3
"""Deploy company applications on the shared company network."""

import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from seedemu.compiler import Docker, Platform
from seedemu.containerBundle import InternetMap
from seedemu.core import Binding, Filter
from examples.H00_mini_internet import DNS_RESOLVER, host_zone
from examples.H01_mini_internet_with_company import COMPANY_ASN, COMPANY_DOMAIN, build_emulator
from examples.H01_mini_internet_with_company.mini_internet_with_company import VPN_NETWORK, ZONES, address
from bundles.AuditBundle import AuditBundle
from bundles.ERPBundle import ERPBundle
from bundles.HelpdeskBundle import HelpdeskBundle
from bundles.IdentityBundle import IdentityBundle
from bundles.KnowledgeBundle import KnowledgeBundle
from bundles.OpenPlatformBundle import OpenPlatformBundle
from bundles.ProjectBundle import ProjectBundle
from bundles.WorkChatBundle import WorkChatBundle
from services.CloudDriveService import CloudDriveService
from examples.H98_virtual_company.compose import prepare_compose
from examples.H98_virtual_company.portal import AUDIT_COLLECTOR_IP, PORTAL_IP, install_portal


def createworld(state=None):
    state = Path(state).resolve() if state else None
    developer_ip = address('applications', 19)
    emu = build_emulator(public_port=8094, application_rules=[
        f'-i office -o applications -s {ZONES["office"]} -d {developer_ip} -p tcp --dport 9443',
        f'-i edge_link -o applications -s {VPN_NETWORK} -d {developer_ip} -p tcp --dport 9443',
        f'-i applications -o management -s {PORTAL_IP} -d {AUDIT_COLLECTOR_IP} -p udp --dport 1514',
    ])
    configuration = json.loads(Path(__file__).with_name('company.json').read_text())
    identity = IdentityBundle(emu, name='company-identity', resolver=DNS_RESOLVER)
    identity.setHostname('login.' + COMPANY_DOMAIN)
    identity.setInitialConfiguration(configuration)
    if state:
        identity.setSavePath(state / 'identity')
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

    applications = {
        'chat': (WorkChatBundle, 110, 2, 4),
        'erp': (ERPBundle, 60, 6, 2),
        'projects': (ProjectBundle, 80, 4, 1),
        'knowledge': (KnowledgeBundle, 90, 2, 1),
        'helpdesk': (HelpdeskBundle, 100, 3, 1),
    }
    bundles = {}
    for name, (bundle_class, offset, app_count, data_count) in applications.items():
        bundle = bundle_class(emu, name='company-' + name, resolver=DNS_RESOLVER)
        bundle.setHostname(name + '.' + COMPANY_DOMAIN)
        bundle.setInitialConfiguration(configuration).connectIdentity(identity)
        if state:
            bundle.setSavePath(state / name)
        host_zone(emu, COMPANY_DOMAIN).addRecord(f'{name} A 10.{COMPANY_ASN}.20.{offset}')
        bundles[name] = bundle
    bundles['erp'].connectChat(bundles['chat'])
    host_zone(emu, COMPANY_DOMAIN).addRecord(f'login A 10.{COMPANY_ASN}.20.70')
    host_zone(emu, COMPANY_DOMAIN).addRecord(f'audit A {address("management", 20)}')
    host_zone(emu, COMPANY_DOMAIN).addRecord(f'developers A {developer_ip}')
    platform = OpenPlatformBundle(emu, f'developers.{COMPANY_DOMAIN}',
                                  state=state / 'open-platform' if state else None)
    erp = bundles['erp'].getURL()
    install_portal(emu, {
        '员工服务': {
            '统一身份': identity.getURL() + '/realms/company/account/',
            '人事与审批': erp + '/hrms',
            '请假申请': erp + '/app/leave-application',
            '费用报销': erp + '/app/expense-claim',
            '招聘岗位': erp + '/app/job-opening',
        },
        '支付宝商家与开放平台运营': {
            '商户档案': erp + '/app/customer',
            '接入与审核任务': erp + '/app/task',
            '收付款凭证': erp + '/app/payment-entry',
            '客服与工单': bundles['helpdesk'].getURL(),
            '开发者入口': platform.getURL() + '/devportal',
            'API 发布管理': platform.getURL() + '/publisher',
        },
        '团队协作': {
            '企业网盘': 'http://cloud.' + COMPANY_DOMAIN,
            '内部知识库': bundles['knowledge'].getURL(),
            '工作聊天': bundles['chat'].getURL(),
            '项目管理': bundles['projects'].getURL(),
        },
    })
    audit = AuditBundle(emu, state=state / 'audit' if state else None)
    emu.render()
    platform.addInternalNetwork(str(COMPANY_ASN), 'applications', [developer_ip])
    audit.addInternalNetwork(str(COMPANY_ASN), 'management',
                             [f'10.{COMPANY_ASN}.40.{index}' for index in (20, 21, 22)])
    for bundle, (_, offset, app_count, data_count) in zip(bundles.values(), applications.values()):
        bundle.addInternalNetwork(str(COMPANY_ASN), 'applications',
                                  [f'10.{COMPANY_ASN}.20.{index}' for index in range(offset, offset + app_count)])
        bundle.addInternalNetwork(str(COMPANY_ASN), 'data',
                                  [f'10.{COMPANY_ASN}.30.{index}' for index in range(offset, offset + data_count)])
    identity.addInternalNetwork(str(COMPANY_ASN), 'applications',
                                [f'10.{COMPANY_ASN}.20.{index}' for index in range(70, 73)])
    identity.addInternalNetwork(str(COMPANY_ASN), 'data', [f'10.{COMPANY_ASN}.30.70', f'10.{COMPANY_ASN}.30.71'])
    # Install the directory last, after applications have registered their clients.
    return emu, [*bundles.values(), identity, audit, platform]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, default=Path('output'))
    parser.add_argument('--platform', choices=['amd', 'arm'], default='amd')
    parser.add_argument('--state', type=Path)
    args = parser.parse_args()
    if args.state and (args.state.resolve() == args.output.resolve()
                       or args.output.resolve() in args.state.resolve().parents):
        parser.error('state must be outside output')
    emu, bundles = createworld(args.state)
    platform = Platform.AMD64 if args.platform == 'amd' else Platform.ARM64
    compiler = Docker(platform=platform)
    internet_map = InternetMap(emu)
    internet_map.setPorts([8080, 8084])
    compiler.addContainerBundle(internet_map)
    for bundle in bundles:
        compiler.addContainerBundle(bundle)
    emu.compile(compiler, str(args.output.resolve()), override=True)
    prepare_compose(args.output.resolve())


if __name__ == '__main__':
    main()

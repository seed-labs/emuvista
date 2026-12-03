#!/usr/bin/env python3
"""Build the shared Internet with all non-company application systems."""

import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from seedemu.compiler import Docker, Platform
from seedemu.core import Binding, Filter, Emulator
from seedemu.containerBundle import ContainerBundle, InternetMap
from examples.H00_mini_internet import DNS_RESOLVER, build_emulator as build_mini_internet, host_zone
from bundles.BankBundle import BankBundle
from bundles.EmailBundle import EmailBundle
from bundles.PaymentBundle import PaymentBundle
from bundles.StockBundle import StockBundle
from services.ChatService import ChatService
from services.CloudDriveService import CloudDriveService
from services.ShopService import ShopService
from services.DomainService import DnsService, DnsServiceMerger, NamingoRegistryService, FossBillingRegistrarService

HERE = Path(__file__).resolve().parent
BUNDLE_TYPES = {
    'email': EmailBundle,
    'payment': PaymentBundle,
    'south-bank': BankBundle,
    'north-bank': BankBundle,
    'stock': StockBundle,
}
_CONFIGURATION = json.loads((HERE / 'world.json').read_text())


def create_cloud(emu, settings, state=None):
    cloud = CloudDriveService(saveState=bool(state), savePath=str((state or HERE) / 'cloud'))
    cloud.createDatabase('cloud_db')
    cloud.createObjectStorage('cloud_storage')
    drive = cloud.createDrive('cloud')
    drive.setDatabase('cloud_db').setObjectStorage('cloud_storage')
    drive.setServerNames([settings['hostname'], 'localhost', '127.0.0.1'])
    drive.setAdminCredentials('admin', 'CloudAdminDemo123!')
    emu.addLayer(cloud)
    for vnode, address in [('cloud', 20), ('cloud_db', 21), ('cloud_storage', 22)]:
        node = emu.getLayer('Base').getAutonomousSystem(settings['asn']).createHost(vnode)
        node.joinNetwork('net0', address=f'10.{settings["asn"]}.0.{address}')
        emu.addBinding(Binding(vnode, filter=Filter(asn=settings['asn'], nodeName='^' + vnode + '$')))
    node = emu.getLayer('Base').getAutonomousSystem(settings['asn']).getHost('cloud')
    node.addPort(f'127.0.0.1:{settings["port"]}', 80)
    host_zone(emu, settings['hostname']).addRecord(f'@ A 10.{settings["asn"]}.0.20')
    return cloud


def create_chat(emu, settings, state=None):
    chat = ChatService()
    chat.setHostname(settings['hostname'])
    server = chat.installServer('chat')
    emu.addLayer(chat)
    node = emu.getLayer('Base').getAutonomousSystem(settings['asn']).createHost('chat')
    node.joinNetwork('net0', address=f'10.{settings["asn"]}.0.10')
    node.addPort(f'127.0.0.1:{settings["port"]}', chat.getHttpPort())
    emu.addBinding(Binding('chat', filter=Filter(asn=settings['asn'], nodeName='^chat$')))
    host_zone(emu, settings['hostname']).addRecord(f'@ A 10.{settings["asn"]}.0.10')
    if state:
        server.setSavePath(state / 'chat')
    return chat


def create_domains(emu, settings, state=None):
    """Declare domain businesses and their network placement on the shared Internet."""
    base = emu.getLayer('Base')
    registry_settings = settings['registry']
    hosting_settings = settings['hosting']
    for name, asn in [('domains', settings['asn']), ('registry', registry_settings['asn']),
                      ('domain_dns_primary', hosting_settings['primaryAsn']),
                      ('domain_dns_secondary', hosting_settings['secondaryAsn'])]:
        base.getAutonomousSystem(asn).createHost(name).joinNetwork('net0', address=f'10.{asn}.0.10')
        emu.addBinding(Binding(name, filter=Filter(asn=asn, nodeName='^' + name + '$')))

    dns = emu.getLayer('DomainNameService')
    tlds = settings['configuration']['tlds']
    registry_service = NamingoRegistryService()
    registry = registry_service.install('registry')
    registry.setTlds(tlds).setPortForwarding(None)
    base.getAutonomousSystem(registry_settings['asn']).getHost('registry').addPort(
        f'127.0.0.1:{registry_settings["port"]}', 8080)
    registry.setDnsAuthorization(dns.authorizeZoneUpdates(tlds)).enableDnsPublication(tlds)
    emu.addLayer(registry_service)
    registrar_service = FossBillingRegistrarService()
    registrar = registrar_service.install('domains').setRegistry('registry')
    registrar.setReservedDomains([value['hostname'] for value in _CONFIGURATION.values()]
                                 + ['dns.com', hosting_settings['hostname']])
    emu.addLayer(registrar_service)
    dns.install('domain_dns_primary').addZone(hosting_settings['hostname'] + '.').setMaster()
    dns.install('domain_dns_secondary').addZone(hosting_settings['hostname'] + '.')
    hosting = dns.addHosting('domain_dns_primary', 'domain_dns_secondary', domain=hosting_settings['hostname'])
    hosting.addRegistrarToRateLimitWhitelist('domains')
    registry.addNameServers(hosting, epp_username=registrar.getEppUsername())
    registrar.setDnsHostings(hosting)
    if state:
        registry.setSavePath(state / 'domains' / 'registry')
        hosting.setSavePath(state / 'domains' / 'hosting')
    return registrar


def createworld(state=None):
    """Return the native emulator and its separately held application systems."""
    state = Path(state).resolve() if state else None
    emu = build_mini_internet()
    dns_extension = Emulator()
    dns_extension.addLayer(DnsService())
    emu = emu.merge(dns_extension, [DnsServiceMerger()])
    systems = {name: bundle(emu, name=name, resolver=DNS_RESOLVER)
               for name, bundle in BUNDLE_TYPES.items()}
    systems['domains'] = create_domains(emu, _CONFIGURATION['domains'], state)
    shop = ShopService(resolver=DNS_RESOLVER)
    systems['shop'] = shop.install('shop')
    emu.addLayer(shop)
    asn = _CONFIGURATION['shop']['asn']
    emu.getLayer('Base').getAutonomousSystem(asn).createHost('shop').joinNetwork(
        'net0', address=f'10.{asn}.0.10')
    emu.addBinding(Binding('shop', filter=Filter(asn=asn, nodeName='shop')))

    for name, system in systems.items():
        settings = _CONFIGURATION[name]
        system.setHostname(settings['hostname'])
        system.setInitialConfiguration(settings['configuration'])
        zone = host_zone(emu, settings['hostname'])
        zone.addRecord(f'@ A 10.{settings["asn"]}.0.10')
        if isinstance(system, BankBundle):
            system.setDisplayName(settings['name'])
            system.enableHostAccess(settings['port'], staff_port=settings['staffPort'])
            zone.addRecord(f'staff A 10.{settings["asn"]}.0.18')
        else:
            system.enableHostAccess(settings['port'])
        if isinstance(system, EmailBundle):
            for domain in settings['configuration']['domains']:
                host_zone(emu, domain).addRecord(f'@ MX 10 {settings["hostname"]}.')
        if state:
            system.setSavePath(state / name)

    systems['cloud'] = create_cloud(emu, _CONFIGURATION['cloud'], state)
    systems['chat'] = create_chat(emu, _CONFIGURATION['chat'], state)

    for name, settings in _CONFIGURATION.items():
        for email in settings.get('connections', {}).get('email', []):
            systems[name].connectEmail(systems[email])
    for name, settings in _CONFIGURATION.items():
        for bank in settings.get('connections', {}).get('bank', []):
            systems[name].connectBank(systems[bank])
    for name, settings in _CONFIGURATION.items():
        for payment in settings.get('connections', {}).get('payment', []):
            systems[name].connectPayment(systems[payment])
    return emu, systems


def createcompiler(emu, systems):
    """Attach application containers to rendered networks using the native compiler."""
    compiler = Docker(platform=Platform.AMD64)
    internet_map = InternetMap(emu)
    internet_map.setPorts([8080, 8084])
    compiler.addContainerBundle(internet_map)
    for name, bundle in systems.items():
        if not isinstance(bundle, ContainerBundle):
            continue
        asn = _CONFIGURATION[name]['asn']
        bundle.addInternalNetwork(str(asn), 'net0',
                                  [f'10.{asn}.0.{i}' for i in range(10, 10 + len(bundle.getContainers()))])
        compiler.addContainerBundle(bundle)
    return compiler


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, default=Path('output'))
    parser.add_argument('--state', type=Path)
    args = parser.parse_args()
    if args.state and (args.state.resolve() == args.output.resolve() or args.output.resolve() in args.state.resolve().parents):
        parser.error('state must be outside output')
    emu, systems = createworld(args.state)
    emu.render()
    emu.compile(createcompiler(emu, systems), str(args.output.resolve()), override=True)


if __name__ == '__main__':
    main()

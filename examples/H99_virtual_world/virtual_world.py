#!/usr/bin/env python3
"""Build the shared Internet with selected non-company application systems."""

import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from seedemu.compiler import Docker, Platform
from seedemu.core import Action, Binding, Filter, Emulator
from seedemu.containerBundle import ContainerBundle, InternetMap
from examples.H00_mini_internet import DNS_RESOLVER, TOPOLOGIES, build_emulator, host_zone
from emuvista.bundles.BankBundle import BankBundle
from emuvista.bundles.EmailBundle import EmailBundle
from emuvista.bundles.PaymentBundle import PaymentBundle
from emuvista.bundles.SocialNetworkBundle import SocialNetworkBundle
from emuvista.bundles.StockBundle import StockBundle
from emuvista.services.ChatService import ChatService
from emuvista.services.ClockService import ClockService
from emuvista.services.CloudDriveService import CloudDriveService
from emuvista.services.ShopService import ShopService
from emuvista.services.DomainService import DnsService, DnsServiceMerger, NamingoRegistryService, FossBillingRegistrarService

HERE = Path(__file__).resolve().parent
BUNDLE_TYPES = {
    'email': EmailBundle,
    'payment': PaymentBundle,
    'south-bank': BankBundle,
    'north-bank': BankBundle,
    'stock': StockBundle,
    'social': SocialNetworkBundle,
}
_SERVICES = json.loads((HERE / 'world.json').read_text())
_CONFIGURATION = {name: settings for name, settings in _SERVICES.items() if name != 'emuvistasim'}
_REQUIRED_CONNECTIONS = {
    'south-bank': ('email',),
    'north-bank': ('email',),
    'stock': ('email',),
    'shop': ('payment',),
    'emuvistasim': ('shop',),
    'domains': ('payment',),
}


def add_world_arguments(parser, *, choices=tuple(_SERVICES)):
    parser.add_argument('--topology', choices=TOPOLOGIES, default='full')
    parser.add_argument('--services', nargs='*', choices=choices,
                        type=lambda name: 'emuvistasim' if name == 'emuvista' else name,
                        help='Application systems to install (default: all)')
    parser.add_argument('--social-strategy', metavar='NAME',
                        help='Override the social recommendation strategy in world.json')


def parse_world_arguments(parser, *, choices=tuple(_SERVICES), with_map=False):
    """Share deployment options between H99 and experiments built on it."""
    if with_map:
        from map.prepare_world_map import add_map_arguments

        add_map_arguments(parser)
    parser.add_argument('--output', type=Path, default=Path('output'))
    parser.add_argument('--state', type=Path, help='Preserve state in this directory')
    add_world_arguments(parser, choices=choices)
    args = parser.parse_args()
    if args.state and args.state.resolve().is_relative_to(args.output.resolve()):
        parser.error('state must be outside output')
    if args.social_strategy and args.services is not None and 'social' not in args.services:
        parser.error('--social-strategy requires the social system')
    return args, dict(topology=args.topology, services=args.services, social_strategy=args.social_strategy)


def _select_configuration(services):
    if services is None:
        return _SERVICES
    selected = set(services)
    pending = list(selected)
    while pending:
        name = pending.pop()
        for kind in _REQUIRED_CONNECTIONS.get(name, ()):
            for partner in _SERVICES[name]['connections'][kind]:
                if partner not in selected:
                    selected.add(partner)
                    pending.append(partner)
    return {name: _SERVICES[name] for name in _SERVICES if name in selected}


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


def createworld(state=None, *, topology='full', services=None, extra_asns=(), social_strategy=None, map_path=None):
    """Return the native emulator and its installed application systems."""
    state = Path(state).resolve() if state else None
    if services is None and map_path is None:
        services = _CONFIGURATION
    configuration = _select_configuration(services)
    service_asns = {*extra_asns, *(settings['asn'] for settings in configuration.values())}
    if 'domains' in configuration:
        domains = configuration['domains']
        service_asns.update((domains['registry']['asn'], domains['hosting']['primaryAsn'],
                             domains['hosting']['secondaryAsn']))
    emu = build_emulator(topology=topology, service_asns=service_asns)
    if 'domains' in configuration:
        dns_extension = Emulator()
        dns_extension.addLayer(DnsService())
        emu = emu.merge(dns_extension, [DnsServiceMerger()])

    clock = ClockService()
    clock.install('clock')
    emu.addLayer(clock)
    emu.addBinding(Binding('clock', action=Action.NEW,
                           filter=Filter(asn=150, nodeName='clock', ip='10.150.0.55')))

    systems = {name: bundle(emu, name=name, resolver=DNS_RESOLVER)
               for name, bundle in BUNDLE_TYPES.items() if name in configuration}
    if 'domains' in configuration:
        systems['domains'] = create_domains(emu, domains, state)
    if 'shop' in configuration:
        shop = ShopService(resolver=DNS_RESOLVER)
        systems['shop'] = shop.install('shop')
        emu.addLayer(shop)
        asn = configuration['shop']['asn']
        shop_host = emu.getLayer('Base').getAutonomousSystem(asn).createHost('shop').joinNetwork(
            'net0', address=f'10.{asn}.0.10')
        emu.addBinding(Binding('shop', filter=Filter(asn=asn, nodeName='shop')))

    for name, system in systems.items():
        settings = configuration[name]
        system.setHostname(settings['hostname'])
        system.setInitialConfiguration(settings['configuration'])
        if isinstance(system, SocialNetworkBundle):
            system.setRecommendationStrategy(social_strategy or settings['recommendationStrategy'])
        zone = host_zone(emu, settings['hostname'])
        zone.addRecord(f'@ A 10.{settings["asn"]}.0.{settings.get("address", 10)}')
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

    if 'cloud' in configuration:
        systems['cloud'] = create_cloud(emu, configuration['cloud'], state)
    if 'chat' in configuration:
        systems['chat'] = create_chat(emu, configuration['chat'], state)
    if 'emuvistasim' in configuration:
        from emuvista.services.EmuVistaSim.plugins.physical_world import PhysicalWorld

        systems['emuvistasim'] = PhysicalWorld(emu, systems, map_path, shop_host)

    for name, settings in configuration.items():
        for email in settings.get('connections', {}).get('email', []):
            if email in systems:
                systems[name].connectEmail(systems[email])
    for name, settings in configuration.items():
        for bank in settings.get('connections', {}).get('bank', []):
            if bank in systems:
                systems[name].connectBank(systems[bank])
    for name, settings in configuration.items():
        for payment in settings.get('connections', {}).get('payment', []):
            if payment in systems:
                systems[name].connectPayment(systems[payment])
    return emu, systems


def create_experiment_world(args, *, experiment, directory, scenario, validate_scenario=None, **world_options):
    """Prepare the selected systems and the Play account before resident initialization."""
    services = world_options.get('services')
    if services is None or 'emuvistasim' in services:
        from map.prepare_world_map import prepare_world_map

        map_path = prepare_world_map(directory, scenario, args, validate_scenario=validate_scenario)
        print(f'EmuVistaSim map: {map_path}', flush=True)
        world_options['map_path'] = map_path

    emu, systems = createworld(args.state, **world_options)
    if 'emuvistasim' in systems:
        systems['emuvistasim'].enable_play(directory / '.runtime', experiment)
    return emu, systems


def bind_resident(emu, systems, persona, vnode, *, asn, host_id, state=None):
    """Place a resident on the network and register the same host with the physical world."""
    network = emu.getLayer('Base').getAutonomousSystem(asn)
    node = network.createHost(vnode).joinNetwork('net0', address=f'10.{asn}.0.{host_id}')
    if 'emuvistasim' in systems:
        systems['emuvistasim'].register(persona, node)
    if state:
        node.setLabel('org.emuvista.agent.state-root', str(Path(state).resolve()))
    emu.addBinding(Binding(vnode, filter=Filter(asn=asn, nodeName=vnode)))
    return node


def createcompiler(emu, systems):
    """Attach application containers to rendered networks using the native compiler."""
    compiler = Docker(platform=Platform.AMD64)
    internet_map = InternetMap(emu)
    internet_map.setPorts([8080, 8084])
    compiler.addContainerBundle(internet_map)
    for name, bundle in systems.items():
        if not isinstance(bundle, ContainerBundle):
            continue
        asn, first = _CONFIGURATION[name]['asn'], _CONFIGURATION[name].get('address', 10)
        bundle.addInternalNetwork(str(asn), 'net0',
                                  [f'10.{asn}.0.{i}' for i in range(first, first + len(bundle.getContainers()))])
        compiler.addContainerBundle(bundle)
    return compiler


def compile_world(emu, systems, output):
    """Render once, then install Play files in the newly compiled output directory."""
    output = Path(output).resolve()
    emu.render()
    emu.compile(createcompiler(emu, systems), str(output), override=True)
    if 'emuvistasim' in systems:
        (output / 'sim').mkdir(mode=0o700)
        systems['emuvistasim'].install_play(output)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    args, world_options = parse_world_arguments(parser, choices=tuple(_CONFIGURATION))
    emu, systems = createworld(args.state, **world_options)
    compile_world(emu, systems, args.output)


if __name__ == '__main__':
    main()

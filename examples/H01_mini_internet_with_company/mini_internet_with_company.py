#!/usr/bin/env python3
"""Build a segmented company AS on the emulated Internet."""

import argparse
from ipaddress import IPv4Network
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
if not __package__:
    sys.path.insert(0, str(HERE.parents[1]))

from seedemu.compiler import Docker, Platform
from seedemu.containerBundle import InternetMap

from examples.H00_mini_internet import DNS_RESOLVER, build_emulator as build_internet, host_zone
from examples.H01_mini_internet_with_company.sites import COMPANY_DOMAIN, install_sites
from examples.H01_mini_internet_with_company.vpn import install_vpn
from examples.H01_mini_internet_with_company.campus import EXTRA_LANS, connect_sites

COMPANY_ASN = 164
EXTERNAL_ASN = 163
ZONES = {
    'edge_link': IPv4Network('10.164.2.0/29'),
    'dmz': IPv4Network('10.164.10.0/24'),
    'remote_access': IPv4Network('10.164.11.0/24'),
    'applications': IPv4Network('10.164.20.0/24'),
    'data': IPv4Network('10.164.30.0/24'),
    'management': IPv4Network('10.164.40.0/24'),
    'office': IPv4Network('10.164.50.0/24'),
}
VPN_NETWORK = IPv4Network('10.164.120.0/24')
ZONE_NAMES = {
    'edge_link': 'Firewall Transit',
    'dmz': 'Public Services',
    'remote_access': 'Remote Access',
    'applications': 'Business Applications',
    'data': 'Data and Storage',
    'management': 'Operations and Audit',
    'office': 'Employee Offices',
}


def subnet(zone):
    return ZONES[zone] if zone in ZONES else IPv4Network(EXTRA_LANS[zone][1])


def address(zone, offset):
    return str(subnet(zone)[offset])


def _firewall(node, rules, local_rules=(), source_nat=(), sources=None):
    node.addSoftware('iptables')
    firewall = [
        '*filter',
        ':INPUT DROP [0:0]',
        ':FORWARD DROP [0:0]',
        ':OUTPUT ACCEPT [0:0]',
        '-A INPUT -i lo -j ACCEPT',
        '-A INPUT -m conntrack --ctstate ESTABLISHED,RELATED -j ACCEPT',
        *(f'-A INPUT {rule} -j ACCEPT' for rule in local_rules),
        *(f'-A FORWARD -i {lan} ! -s {net} -j DROP' for lan, net in (sources or {}).items()),
        '-A FORWARD -m conntrack --ctstate INVALID -j DROP',
        '-A FORWARD -m conntrack --ctstate ESTABLISHED,RELATED -j ACCEPT',
        *(f'-A FORWARD {rule} -j ACCEPT' for rule in rules),
        'COMMIT',
    ]
    if source_nat:
        firewall.extend([
            '*nat',
            ':POSTROUTING ACCEPT [0:0]',
            *(f'-A POSTROUTING {rule}' for rule in source_nat),
            'COMMIT',
        ])
    node.setFile('/etc/company-forwarding.rules', '\n'.join(firewall) + '\n')
    node.appendStartCommand(
        'iptables-restore /etc/company-forwarding.rules && '
        'sysctl -w net.ipv4.ip_forward=1 net.ipv6.conf.all.forwarding=0 || exit 1',
        isPostConfigCommand=True,
    )


def _dns_traffic(source):
    return [f'-s {source} -d {DNS_RESOLVER} -p {protocol} --dport 53'
            for protocol in ('udp', 'tcp')]


def build_emulator(*, public_port=None, application_rules=(), wallet=None, multisite=False,
                   security_sensor=None):
    """Return H00 with a company AS and optional service-specific core rules."""
    emu = build_internet(internet_egress=False)
    base = emu.getLayer('Base')
    company = base.getAutonomousSystem(COMPANY_ASN)
    external = base.getAutonomousSystem(EXTERNAL_ASN)
    ospf = emu.getLayer('Ospf')
    zones = ZONES.copy()
    labels = ZONE_NAMES.copy()
    apps = ['applications']
    offices = ['office']
    if multisite:
        for lan, (title, prefix) in EXTRA_LANS.items():
            zones[lan] = IPv4Network(prefix)
            labels[lan] = title
        apps.append('collaboration')
        offices.append('branch')
    else:
        ospf.maskAsn(COMPANY_ASN)
    clients = apps + offices + ['management']
    emu.getLayer('Ibgp').maskAsn(COMPANY_ASN)

    edge = company.getRouter('router0').setDisplayName('Company Boundary Firewall')
    core = company.createRouter('core').setDisplayName('Company Zone Firewall')
    for name, subnet in zones.items():
        company.createNetwork(name, prefix=str(subnet)).setDisplayName(labels[name])
    edge.joinNetwork('edge_link', address=address('edge_link', 2))
    core.joinNetwork('edge_link', address=address('edge_link', 3))
    for zone in ('dmz', 'remote_access'):
        edge.joinNetwork(zone, address=address(zone, 254))
    for zone in clients + ['data'] + (['records'] if multisite else []):
        if not multisite:
            core.joinNetwork(zone, address=address(zone, 254))
        edge.appendStartCommand(f'ip route replace {zones[zone]} via {address("edge_link", 3)}',
                                isPostConfigCommand=True)
    edge.appendStartCommand(f'ip route replace {VPN_NETWORK} via {address("remote_access", 10)}',
                            isPostConfigCommand=True)
    core.appendStartCommand(f'ip route replace default via {address("edge_link", 2)}',
                            isPostConfigCommand=True)

    website = company.createHost('website').joinNetwork('dmz', address=address('dmz', 10))
    payments = None
    public_hosts = address('dmz', 10)
    if wallet:
        payments = company.createHost('payments').joinNetwork('dmz', address=address('dmz', 11))
        public_hosts += '/31'  # Only the two adjacent public hosts.
    vpn = company.createHost('vpn').joinNetwork('remote_access', address=address('remote_access', 10))
    for name, zone, offset in (
        ('office_employee', 'office', 10), ('admin', 'management', 10),
        ('cloud', 'applications', 16), ('database1', 'data', 10), ('storage', 'data', 12),
    ):
        company.createHost(name).joinNetwork(zone, address=address(zone, offset))
    company.getHost('office_employee').addSoftware('python3')
    external.createHost('visitor').joinNetwork('net0', address=f'10.{EXTERNAL_ASN}.0.30')
    remote = external.createHost('remote_employee').joinNetwork('net0', address=f'10.{EXTERNAL_ASN}.0.31')
    install_vpn(vpn, remote, endpoint=address('remote_access', 10),
                network=VPN_NETWORK, office_services=[zones[lan] for lan in apps],
                report_status=bool(security_sensor))

    # Use the advertised DMZ address for replies from the emulated DNS resolver.
    dns_nat = [
        f'-o ix104 {rule} -j SNAT --to-source {address("dmz", 254)}'
        for zone in clients
        for rule in _dns_traffic(zones[zone])
    ]
    commerce_routes = []
    if wallet:
        wallet = str(IPv4Network(wallet).network_address)
        commerce_routes = [f'-s {public_hosts} -d {wallet} -p tcp --dport 8090']
    # Log delivery is one-way and independent of access to the management UI.
    telemetry = []
    if security_sensor:
        telemetry = [
            (lan, f'-s {source} -d {security_sensor} -p udp --dport 1516')
            for lan, source in [('dmz', public_hosts), ('remote_access', address('remote_access', 10)),
                                ('edge_link', address('edge_link', 2))]
        ]
    _firewall(edge, [
        *(f'-i dmz -o edge_link {rule}' for rule in commerce_routes),
        *(f'-i {lan} -o edge_link {rule}' for lan, rule in telemetry if lan != 'edge_link'),
        f'-i ix104 -o dmz -d {public_hosts} -p tcp --dport 80',
        f'-i ix104 -o remote_access -d {address("remote_access", 10)} -p udp --dport 1194',
        *(f'-i remote_access -o edge_link -s {VPN_NETWORK} -d {zones[lan]}' for lan in apps),
        *_dns_traffic(f'{zones["dmz"]} -i dmz -o ix104'),
        *(rule for lan in clients for rule in _dns_traffic(f'{zones[lan]} -i edge_link -o ix104')),
        *(f'-i edge_link -o dmz -s {zones[lan]} -d {public_hosts} -p tcp --dport 80' for lan in offices),
    ], local_rules=['-i ix104 -s 10.104.0.12 -p tcp --dport 179'], source_nat=dns_nat)
    # Forwarding policy is expressed by endpoints, independent of the transit
    # interface OSPF selects. Only service LANs are reachable through the VPN.
    rules = [
        *commerce_routes,
        *(f'-i edge_link -o management {rule}' for _, rule in telemetry),
        *(f'-s {source} -d {zones[lan]} -p tcp -m multiport --dports 80,443'
          for source in [VPN_NETWORK, *(zones[name] for name in offices)] for lan in apps),
        *(f'-s {zones[name]} -d {public_hosts} -p tcp --dport 80' for name in offices),
        *(f'-s {zones["management"]} -d {zones[lan]}' for lan in apps + ['data']),
        *(rule for lan in clients for rule in _dns_traffic(zones[lan])),
        f'-s {zones["applications"]} -d {zones["data"]}',
        *application_rules,
    ]
    if multisite:
        rules.extend([
            f'-s {zones["management"]} -d {zones["records"]}',
            f'-s {zones["collaboration"]} -d {zones["records"]}',
        ])
        connect_sites(company, core, ospf, zones, rules, _firewall)
    else:
        _firewall(core, rules, sources={name: zones[name] for name in clients + ['data']})
    _firewall(vpn, [
        *(f'-i company-tun -o remote_access -s {VPN_NETWORK} -d {zones[lan]}' for lan in apps),
    ], local_rules=[f'-i remote_access -d {address("remote_access", 10)} -p udp --dport 1194'])
    sites = install_sites(website, payments, public_port, wallet, security_sensor=security_sensor)
    zone = host_zone(emu, COMPANY_DOMAIN)
    zone.addRecord('@ A ' + address('dmz', 10))
    zone.addRecord('vpn A ' + address('remote_access', 10))
    for host, node in sites.items():
        zone.addRecord(f'{host} A ' + address('dmz', 11 if node is payments else 10))
    return emu


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, default=Path('output'))
    parser.add_argument('--platform', choices=['amd', 'arm'], default='amd')
    args = parser.parse_args()
    emu = build_emulator(public_port=8094)
    emu.render()
    compiler = Docker(platform=Platform.AMD64 if args.platform == 'amd' else Platform.ARM64)
    internet_map = InternetMap(emu)
    internet_map.setPorts([8080, 8084])
    compiler.addContainerBundle(internet_map)
    emu.compile(compiler, str(args.output.resolve()), override=True)


if __name__ == '__main__':
    main()

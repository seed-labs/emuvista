#!/usr/bin/env python3
"""Build a segmented company AS on the emulated Internet."""

import argparse
from ipaddress import IPv4Network
from pathlib import Path
from string import Template
import sys

HERE = Path(__file__).resolve().parent
if not __package__:
    sys.path.insert(0, str(HERE.parents[1]))

from seedemu.compiler import Docker, Platform
from seedemu.containerBundle import InternetMap

from examples.H00_mini_internet import DNS_RESOLVER, build_emulator as build_internet, host_zone
from examples.H01_mini_internet_with_company.vpn import install_vpn

COMPANY_ASN = 164
COMPANY_DOMAIN = 'company.com'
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


def address(zone, offset):
    return str(ZONES[zone][offset])


def _firewall(node, rules, local_rules=(), source_nat=()):
    node.addSoftware('iptables')
    firewall = [
        '*filter',
        ':INPUT DROP [0:0]',
        ':FORWARD DROP [0:0]',
        ':OUTPUT ACCEPT [0:0]',
        '-A INPUT -i lo -j ACCEPT',
        '-A INPUT -m conntrack --ctstate ESTABLISHED,RELATED -j ACCEPT',
        *(f'-A INPUT {rule} -j ACCEPT' for rule in local_rules),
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


def _site(website, host_port, wallet):
    website.addSoftware('nginx')
    wallet_proxy = ''
    if wallet:
        wallet_proxy = f"""
    location = /wallet {{ return 302 /wallet/; }}
    location /wallet/ {{
        proxy_pass http://{wallet}:8090/;
        proxy_read_timeout 90s;
        client_max_body_size 16k;
    }}
"""
    config = """server {
    listen 80 default_server;
    server_name _;
    absolute_redirect off;
    root /srv/company-public;
    index index.html;
    location = /jobs { return 302 /jobs/; }
    location / { try_files $uri $uri/ =404; }
""" + wallet_proxy + "}\n"
    website.setFile('/etc/nginx/sites-enabled/default', config)
    public = HERE / 'public'
    layout = Template((public / 'layout.html').read_text())
    pages = {'/': '集团首页', '/alipay/': '个人服务', '/merchant/': '商家平台',
             '/open/': '开放平台', '/partner/': '服务商', '/help/': '服务大厅',
             '/models/': '蚂蚁数科', '/jobs/': '招聘'}
    for path, title in pages.items():
        navigation = ''.join(
            f'<a href="{url}"' + (' aria-current="page"' if url == path else '') + f'>{label}</a>'
            for url, label in pages.items())
        content = (public / path.strip('/') / 'index.html').read_text()
        if wallet:
            navigation += '<a href="/wallet/">体验钱包</a>'
        website.setFile(f'/srv/company-public{path}index.html',
                        layout.substitute(title=title, navigation=navigation, content=content))
    website.setFile('/srv/company-public/site.css', (public / 'site.css').read_text())
    website.appendStartCommand('nginx', isPostConfigCommand=True)
    if host_port is not None:
        website.addPort(f'127.0.0.1:{host_port}', 80)


def build_emulator(*, public_port=None, application_rules=(), wallet=None):
    """Return H00 with a company AS and optional service-specific core rules."""
    emu = build_internet(internet_egress=False)
    base = emu.getLayer('Base')
    company = base.getAutonomousSystem(COMPANY_ASN)
    external = base.getAutonomousSystem(EXTERNAL_ASN)
    ospf = emu.getLayer('Ospf')
    ospf.maskAsn(COMPANY_ASN)
    emu.getLayer('Ibgp').maskAsn(COMPANY_ASN)

    edge = company.getRouter('router0').setDisplayName('Company Boundary Firewall')
    core = company.createRouter('core').setDisplayName('Company Zone Firewall')
    for name, subnet in ZONES.items():
        company.createNetwork(name, prefix=str(subnet)).setDisplayName(ZONE_NAMES[name])
    edge.joinNetwork('edge_link', address=address('edge_link', 2))
    core.joinNetwork('edge_link', address=address('edge_link', 3))
    for zone in ('dmz', 'remote_access'):
        edge.joinNetwork(zone, address=address(zone, 254))
    for zone in ('applications', 'data', 'management', 'office'):
        core.joinNetwork(zone, address=address(zone, 254))
        edge.appendStartCommand(f'ip route replace {ZONES[zone]} via {address("edge_link", 3)}',
                                isPostConfigCommand=True)
    edge.appendStartCommand(f'ip route replace {VPN_NETWORK} via {address("remote_access", 10)}',
                            isPostConfigCommand=True)
    core.appendStartCommand(f'ip route replace default via {address("edge_link", 2)}',
                            isPostConfigCommand=True)

    website = company.createHost('website').joinNetwork('dmz', address=address('dmz', 10))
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
                network=VPN_NETWORK, office_services=ZONES['applications'])

    # Use the advertised DMZ address for replies from the emulated DNS resolver.
    dns_nat = [
        f'-o ix104 {rule} -j SNAT --to-source {address("dmz", 254)}'
        for zone in ('applications', 'office', 'management')
        for rule in _dns_traffic(ZONES[zone])
    ]
    wallet_route = []
    if wallet:
        wallet = str(IPv4Network(wallet).network_address)
        wallet_route = [f'-s {address("dmz", 10)} -d {wallet} -p tcp --dport 8090']
    _firewall(edge, [
        *(f'-i dmz -o edge_link {rule}' for rule in wallet_route),
        f'-i ix104 -o dmz -d {address("dmz", 10)} -p tcp --dport 80',
        f'-i ix104 -o remote_access -d {address("remote_access", 10)} -p udp --dport 1194',
        f'-i remote_access -o edge_link -s {VPN_NETWORK} -d {ZONES["applications"]}',
        *_dns_traffic(f'{ZONES["dmz"]} -i dmz -o ix104'),
        *_dns_traffic(f'{ZONES["applications"]} -i edge_link -o ix104'),
        *_dns_traffic(f'{ZONES["office"]} -i edge_link -o ix104'),
        *_dns_traffic(f'{ZONES["management"]} -i edge_link -o ix104'),
        f'-i edge_link -o dmz -s {ZONES["office"]} -d {address("dmz", 10)} -p tcp --dport 80',
    ], local_rules=['-i ix104 -s 10.104.0.12 -p tcp --dport 179'], source_nat=dns_nat)
    _firewall(core, [
        *(f'-i edge_link -o applications {rule}' for rule in wallet_route),
        f'-i office -o applications -s {ZONES["office"]} -p tcp -m multiport --dports 80,443',
        f'-i edge_link -o applications -s {VPN_NETWORK} -p tcp -m multiport --dports 80,443',
        f'-i applications -o data -s {ZONES["applications"]} -d {ZONES["data"]}',
        f'-i management -s {ZONES["management"]} -d {ZONES["applications"]}',
        f'-i management -s {ZONES["management"]} -d {ZONES["data"]}',
        f'-i office -o edge_link -d {address("dmz", 10)} -p tcp --dport 80',
        *_dns_traffic(f'{ZONES["applications"]} -i applications -o edge_link'),
        *_dns_traffic(f'{ZONES["office"]} -i office -o edge_link'),
        *_dns_traffic(f'{ZONES["management"]} -i management -o edge_link'),
        *application_rules,
    ])
    _firewall(vpn, [
        f'-i company-tun -o remote_access -s {VPN_NETWORK} -d {ZONES["applications"]}',
    ], local_rules=[f'-i remote_access -d {address("remote_access", 10)} -p udp --dport 1194'])
    _site(website, public_port, wallet)
    zone = host_zone(emu, COMPANY_DOMAIN)
    for host, ip in (('@', address('dmz', 10)), ('www', address('dmz', 10)),
                     ('jobs', address('dmz', 10)), ('vpn', address('remote_access', 10))):
        zone.addRecord(f'{host} A {ip}')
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

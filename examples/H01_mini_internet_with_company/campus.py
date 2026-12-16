"""Optional multi-site company interior. No public AS boundaries are inferred."""

from ipaddress import IPv4Network

# The first network in each pair is the service LAN, the second the storage LAN.
PRIMARY = ('applications', 'data')
SECONDARY = ('collaboration', 'records')
EXTRA_LANS = {
    'collaboration': ('DC B · Collaboration', '10.164.21.0/24'),
    'records': ('DC B · Databases', '10.164.31.0/24'),
    'branch': ('Branch office', '10.164.51.0/24'),
}
# A triangle between the two DCs and HQ, with a dual-attached branch.
LINKS = {
    'hq_a': ('core', 'dc_a', '10.164.3.0/29'),
    'hq_b': ('core', 'dc_b', '10.164.3.8/29'),
    'dc_link': ('dc_a', 'dc_b', '10.164.3.16/29'),
    'hq_branch': ('core', 'regional', '10.164.3.24/29'),
    'branch_b': ('regional', 'dc_b', '10.164.3.32/29'),
}


def connect_sites(company, core, ospf, zones, rules, firewall):
    """Run OSPF only on transit links. Enforce the same zone policy on every path."""
    asn = company.getAsn()
    routers = {'core': core}
    attachments = {'core': ('management', 'office'), 'dc_a': PRIMARY,
                   'dc_b': SECONDARY, 'regional': ('branch',)}
    for name, title in [('dc_a', 'DC A · Transactions'), ('dc_b', 'DC B · Collaboration'),
                        ('regional', 'Branch router')]:
        routers[name] = company.createRouter(name).setDisplayName(title)
    for name in ('net0', 'dmz', 'remote_access', 'edge_link'):
        ospf.maskNetwork(asn, name)
    for name, lans in attachments.items():
        for lan in lans:
            ospf.markAsStub(asn, lan)
            routers[name].joinNetwork(lan, address=str(zones[lan][254]))
    neighbors = {name: [] for name in routers}
    for link, (left, right, prefix) in LINKS.items():
        net = IPv4Network(prefix)
        company.createNetwork(link, prefix=prefix).setDisplayName(f'{left} ↔ {right}')
        for name, local, peer in ((left, 2, 3), (right, 3, 2)):
            router = routers[name]
            router.joinNetwork(link, address=str(net[local]))
            neighbors[name].append(f'-i {link} -s {net[peer]} -p 89')
            if peer == 2 and left == 'core':
                # Only external destinations (e.g. the simulated DNS resolver)
                # need a default. Internal prefixes follow OSPF.
                router.appendStartCommand(f'ip route replace default via {net[peer]}',
                                          isPostConfigCommand=True)
    for name, router in routers.items():
        firewall(router, rules, local_rules=neighbors[name],
                 sources={lan: zones[lan] for lan in attachments[name]})
    company.createHost('branch_employee').joinNetwork(
        'branch', address=str(zones['branch'][10])).addSoftware('python3')

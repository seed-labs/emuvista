# Mini Internet

The default `full` topology has six Internet exchanges, five transit ASes,
and twelve stub ASes. Each stub AS has two generic hosts by default.
Use `--hosts-per-as` to change that count in the full topology.

```sh
python3 mini_internet.py
cd output
docker compose build
docker compose up -d
```

Internet Map: http://localhost:8080.

For a smaller network, run `python3 mini_internet.py --topology compact`.
It uses IX100 and one transit router. It keeps the DNS servers and IPv4
egress. Imported examples can add stub ASes by passing
`build_emulator(topology='compact', service_asns=[160, 171])`. Application
subnets and addresses are the same in both topologies.

On the Docker host, routed examples require
`sudo sysctl -w net.bridge.bridge-nf-call-iptables=0`. Load `br_netfilter` first
if that setting is unavailable.
Use `BUILDX_BUILDER=default docker compose build` for generated images so the
builder can access locally built base images.

[H01](../H01_mini_internet_with_company/) extends this topology with a segmented
company AS, a public site and remote access. To run the full company, start
[H98](../H98_virtual_company/) directly. Each example includes its own network.

## DNS

| DNS component | Address |
| --- | --- |
| Root authority | `10.150.0.53` |
| Recursive resolver | `10.150.0.54` |
| `.com` authority | `10.151.0.53` |
| `.net` authority | `10.152.0.53` |
| `.org` authority | `10.153.0.53` |
| Shared hosting: `ns1.dns.com` | `10.154.0.53` |

SEED nodes use the recursive resolver by default. The root delegates `.com`,
`.net` and `.org` to separate servers. These delegate application zones to
`ns1.dns.com`, which hosts each zone independently. The provider's `dns.com` zone
contains its nameserver A record; `.com` also holds the glue address needed to
find it. Application A, MX and other records belong in the hosted zones.
DNS does not forward to public Internet DNS.

Import the unrendered emulator with the repository root on the Python import path,
as the other example scripts do:

```python
from examples.H00_mini_internet import DNS_RESOLVER, build_emulator, host_zone

emu = build_emulator()
zone = host_zone(emu, 'app.com')
zone.addRecord('@ A 10.151.0.10')
zone.addRecord('www A 10.151.0.11')
# Configure application services before rendering.
emu.render()
```

`host_zone()` registers the zone and its parent NS delegation, returning SEED's
native `Zone`. Repeated calls return the same zone. Use a domain under one of the
configured TLDs; register its parent zone first when delegating a nested zone.
H20–H22 and H99 use this function for their application domains. Container bundles
continue to use `DNS_RESOLVER`.

From an emulated host in H99:

```sh
dig @10.150.0.54 payment.com A
dig @10.150.0.53 payment.com A +norecurse
dig @10.151.0.53 payment.com A +norecurse
dig @10.154.0.53 payment.com A +norecurse
dig @10.150.0.53 payment.com A +trace
```

The root and `.com` return referrals; the hosting server returns the application
address. Standalone H00 has only the infrastructure and provider zone, so use
`ns1.dns.com` instead of `payment.com` until an application zone is registered.

DNSSEC signing and resolver validation are disabled. No signing keys are generated.

An external IPv4 gateway using SEED's real-world router is always included.
DNS continues to resolve the private simulation namespace.

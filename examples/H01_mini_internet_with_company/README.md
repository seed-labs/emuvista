# Mini Internet with a company

H01 builds on H00 and uses AS164 for the company. Other ASes act as the
emulated Internet. The company edge has an external BGP peer at IX104, and
the internal router separates the company LANs. The public site serves eight
static Ant Group simulation pages. [H98 coverage](../H98_virtual_company/README.md#demo-accounts-and-sites)
lists their paths and the employee applications and audit stack added by H98.

Choose H01 to inspect the network and static pages. For interactive job
applications, wallet payments and staff workflows, [start H98](../H98_virtual_company/)
directly. H98 calls the H01 builder with `multisite=True` to add a branch,
two data centers and five OSPF links. Run one example at a time because they
share network ranges, container names and preview ports.

| Segment | Range | Purpose |
| --- | --- | --- |
| Firewall transit | `10.164.2.0/29` | Link from the boundary firewall to the zone firewall |
| Public services | `10.164.10.0/24` | Website and recruitment pages |
| Remote access | `10.164.11.0/24` | OpenVPN gateway on UDP 1194 |
| Applications | `10.164.20.0/24` | Employee portal and business applications |
| Data | `10.164.30.0/24` | Application databases and storage |
| Management | `10.164.40.0/24` | Management workstation and audit services |
| Office | `10.164.50.0/24` | On-site employee access |
| VPN clients | `10.164.120.0/24` | Certificate-authenticated remote employees |

The edge accepts HTTP to the website and VPN traffic to the gateway
from other ASes. The office and VPN clients can reach employee web
services. Applications can reach the data LAN. The management LAN
has its own access rules. Firewall policies run inside the emulated
routers with `iptables-restore`. The VPN uses a fresh demo CA and
client certificate at compile time.

For office, application and management traffic to the emulated DNS resolver,
the edge uses its advertised DMZ address as the source so replies can return
while the private networks stay behind the firewalls.

Compile with OpenSSL and the repository's Python environment available.

```sh
python3 mini_internet_with_company.py
cd output
for dockerfile in dummies/*; do
    BUILDX_BUILDER=default docker compose build "${dockerfile##*/}"
done
BUILDX_BUILDER=default docker compose build
docker compose up -d --no-build
```

Build the generated base images before the emulated nodes so that the node
Dockerfiles can resolve their local images. See the
[H00 host prerequisites](../H00_mini_internet/README.md) for the Docker
bridge forwarding setting.

From the host, visit [the website](http://127.0.0.1:8094/) or
[the network map](http://127.0.0.1:8080/). An outside visitor and an
enrolled remote employee are on AS163. Use the simulated DNS from containers.

```sh
docker compose exec -T hnode_163_visitor curl -fsSL http://www.alipay.com/jobs
docker compose exec -T hnode_163_remote_employee ip -4 addr show company-tun
```

[H98](../H98_virtual_company/) exercises the full access matrix with live
application and data endpoints.

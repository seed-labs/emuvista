"""Install the management-LAN security sensor and its read-only probes."""

import json
from pathlib import Path

from examples.H01_mini_internet_with_company import COMPANY_ASN
from examples.H01_mini_internet_with_company.mini_internet_with_company import address


HERE = Path(__file__).parent
SENSOR_IP = address('management', 23)


def install_security(emu, collector):
    company = emu.getLayer('Base').getAutonomousSystem(COMPANY_ASN)
    # Routers originate packets on the interface facing the management LAN.
    sources = {
        address('dmz', 10): 'website', address('dmz', 11): 'wallet',
        address('edge_link', 2): 'edge', address('management', 254): 'core',
        address('remote_access', 10): 'vpn',
    }
    for role, node in [('edge', company.getRouter('router0')), ('core', company.getRouter('core')),
                       ('vpn', company.getHost('vpn'))]:
        node.addSoftware('python3')
        node.setFile('/opt/company/telemetry.py', (HERE / 'telemetry.py').read_text())
        node.appendStartCommand(f'python3 -u /opt/company/telemetry.py {role} {SENSOR_IP}',
                                fork=True, isPostConfigCommand=True)

    sensor = company.createHost('security_sensor').joinNetwork('management', address=SENSOR_IP)
    sensor.setDisplayName('Security Monitoring')
    sensor.addSoftware('python3')
    sensor.setFile('/opt/company/sensor.py', (HERE / 'sensor.py').read_text())
    sensor.setFile('/etc/company-sensor.json', json.dumps({
        'listen': SENSOR_IP, 'collector': collector, 'sources': sources,
    }))
    sensor.appendStartCommand('runuser -u nobody -- python3 -Iu /opt/company/sensor.py',
                              fork=True, isPostConfigCommand=True)

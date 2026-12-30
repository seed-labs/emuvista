"""Private log collection and search for the company demo."""

import yaml
from seedemu.containerBundle import ContainerBundle
from seedemu.containerBundle.ContainerBundle import PreparedContainer

from emuvista.bundles import company
from .security import provision_dashboard


def _syslog(name, port, job):
    return f"""
loki.source.syslog "{name}" {{
  listener {{
    address = "0.0.0.0:{port}"
    protocol = "udp"
    syslog_format = "rfc3164"
    labels = {{ job = "{job}" }}
  }}
  forward_to = [loki.write.company.receiver]
}}
"""


class AuditBundle(ContainerBundle):
    """Deploy Grafana, Loki and Alloy on the operations LAN."""

    def __init__(self, emulator, name='company-audit', state=None, hostname='audit.company.com',
                 admin_password='CompanyAuditDemo123!', security=False):
        super().__init__(emulator=emulator)
        self._name = name
        self._hostname = hostname
        self._state = state
        self._admin_password = admin_password
        self._security = security
        self._containers = {
            role: PreparedContainer(name=f'{name}-{role}', emulator=emulator)
            for role in ('grafana', 'loki', 'alloy')
        }

    def configure(self):
        super().configure()
        self._addresses = company.assign_networks(self, tuple(self._containers), ())

    def install(self):
        state = company.state_directory(self._name, self._state, ('grafana', 'loki'))
        collector = self.getContainer('alloy')
        loki = self.getContainer('loki')
        grafana = self.getContainer('grafana')
        loki_url = f'http://{self._addresses["loki"]}:3100'
        listeners = _syslog('company', 1514, 'company_portal') + _syslog('operations', 1515, 'company_operations')
        if self._security:
            listeners += _syslog('security', 1516, 'company_security')
        collector.setFile('/etc/alloy/company.alloy', listeners + f"""
loki.write "company" {{
  endpoint {{
    url = "{loki_url}/loki/api/v1/push"
  }}
}}
""")
        company.prepare_container(collector, {
            'image': 'grafana/alloy:v1.8.3',
            'command': ['/bin/alloy', 'run', '/etc/alloy/company.alloy'],
            'restart': 'unless-stopped',
        })
        loki.setFile('/etc/loki/company.yaml', yaml.safe_dump({
            'auth_enabled': False,
            'server': {'http_listen_port': 3100},
            'common': {
                'instance_addr': '127.0.0.1', 'path_prefix': '/loki', 'replication_factor': 1,
                'storage': {'filesystem': {'chunks_directory': '/loki/chunks',
                                           'rules_directory': '/loki/rules'}},
                'ring': {'kvstore': {'store': 'inmemory'}},
            },
            'schema_config': {'configs': [{
                'from': '2024-01-01', 'store': 'tsdb', 'object_store': 'filesystem',
                'schema': 'v13', 'index': {'prefix': 'index_', 'period': '24h'},
            }]},
            'analytics': {'reporting_enabled': False},
        }))
        # Run the upstream Loki binary with SEED's shell and networking tools.
        company.prepare_container(loki, {
            'image': 'handsonsecurity/seedemu-base:2.0',
            'command': ['/usr/bin/loki', '-config.file=/etc/loki/company.yaml'],
            'volumes': [f'{state / "loki"}:/loki'],
            'restart': 'unless-stopped',
        }, dockerfile_lines=[
            'COPY --from=grafana/loki:3.7.0 /usr/bin/loki /usr/bin/loki',
        ])
        grafana.setFile('/etc/grafana/provisioning/datasources/company.yaml', yaml.safe_dump({
            'apiVersion': 1,
            'datasources': [{'name': 'Company Audit', 'type': 'loki', 'uid': 'company-audit',
                             'access': 'proxy', 'url': loki_url, 'isDefault': True}],
        }))
        startup = '#!/bin/sh\n'
        if self._security:
            files = provision_dashboard(grafana)
            # Allow the Grafana process to read files built with a restrictive umask.
            startup += 'chmod 644 ' + ' '.join(files) + '\n'
        company.prepare_container(grafana, {
            'image': 'grafana/grafana:12.3.1',
            'environment': {
                'GF_SERVER_ROOT_URL': f'http://{self._hostname}:3000/',
                'GF_SECURITY_ADMIN_PASSWORD': self._admin_password,
                'GF_ANALYTICS_REPORTING_ENABLED': 'false',
                'GF_ANALYTICS_CHECK_FOR_UPDATES': 'false',
                'GF_ANALYTICS_CHECK_FOR_PLUGIN_UPDATES': 'false',
            },
            'volumes': [f'{state / "grafana"}:/var/lib/grafana'],
            'restart': 'unless-stopped',
        }, script=startup + 'exec /run.sh "$@"\n')
        return super().install()

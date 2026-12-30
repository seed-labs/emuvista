"""Certificate-authenticated remote access for the company demo."""

from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory


def install_vpn(gateway, employee, *, endpoint, network, office_services, report_status=False):
    """Enroll one simulated remote employee and route only the specified service LANs."""
    with TemporaryDirectory(prefix='emuvista-vpn-') as directory:
        root = Path(directory)

        def openssl(*arguments):
            subprocess.run(['openssl', *arguments], cwd=root, check=True, capture_output=True)

        openssl('req', '-x509', '-newkey', 'rsa:2048', '-nodes', '-days', '365',
                '-subj', '/CN=Office Remote Access CA', '-keyout', 'ca.key', '-out', 'ca.crt')
        for name, purpose in (('gateway', 'serverAuth'), ('remote-employee', 'clientAuth')):
            openssl('req', '-newkey', 'rsa:2048', '-nodes', '-subj', '/CN=' + name,
                    '-keyout', name + '.key', '-out', name + '.csr')
            extensions = root / (name + '.ext')
            extensions.write_text(f'basicConstraints=CA:FALSE\n'
                                  f'keyUsage=digitalSignature,keyEncipherment\n'
                                  f'extendedKeyUsage={purpose}\n')
            openssl('x509', '-req', '-in', name + '.csr', '-CA', 'ca.crt', '-CAkey', 'ca.key',
                    '-CAcreateserial', '-days', '365', '-extfile', extensions.name,
                    '-out', name + '.crt')

        common = ('dev company-tun\ndev-type tun\nproto udp4\ntls-version-min 1.2\n'
                  'auth SHA256\nkeepalive 5 30\n')
        routes = ''.join(f'push "route {net.network_address} {net.netmask}"\n'
                         for net in office_services)
        server = (common + f'local {endpoint}\nport 1194\ntopology subnet\n'
                  f'server {network.network_address} {network.netmask}\n'
                  f'{routes}'
                  'remote-cert-tls client\ndh none\n')
        if report_status:
            server += 'status /run/company-vpn.status 10\nstatus-version 2\n'
        client = common + f'client\nremote {endpoint} 1194\nremote-cert-tls server\nnobind\n'
        for node, name, config in ((gateway, 'gateway', server), (employee, 'remote-employee', client)):
            for tag, source in (('ca', 'ca.crt'), ('cert', name + '.crt'), ('key', name + '.key')):
                config += f'<{tag}>\n{(root / source).read_text()}</{tag}>\n'
            node.addSoftware('openvpn')
            node.setFile('/etc/openvpn/company.conf', config)
            node.appendStartCommand(
                'install -d -m 755 /dev/net && '
                '(test -c /dev/net/tun || mknod /dev/net/tun c 10 200) && '
                'chmod 600 /etc/openvpn/company.conf && '
                'openvpn --config /etc/openvpn/company.conf --daemon --log /var/log/company-vpn.log',
                isPostConfigCommand=True,
            )

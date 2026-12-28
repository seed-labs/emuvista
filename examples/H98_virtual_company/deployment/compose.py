"""Prepare the generated H98 project for a single Compose build."""

from hashlib import sha256
from pathlib import Path
import os
import shutil
from string import Template
import subprocess
from uuid import uuid4

import yaml


ROOT = Path(__file__).resolve().parents[3]


def _local_images():
    for group in ('identity', 'workchat', 'ant-wallet', 'payment'):
        folder = ROOT / 'docker_images' / group
        manifest = yaml.safe_load((folder / 'compose.yml').read_text())
        for service in manifest['services'].values():
            if group == 'payment':
                # Reuse H20's packaged backends when available. A clean machine
                # can build them from the same recipes in a single Compose build.
                if service['build'] == './payment-app' or _cached_image(service['image']):
                    continue
            yield service['image'], folder / service['build']


def _cached_image(reference):
    try:
        return subprocess.run(['docker', 'image', 'inspect', reference], timeout=8,
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def _use_base_image(service, image, body):
    """Plain hosts and routers only differ in their generated config files."""
    commands = []
    for line in body.strip().splitlines():
        if line.startswith('COPY '):
            _, source, target = line.split()
            commands.append(f'cp /node-files/{source} {target}')
        elif line.startswith(('RUN chmod +x /', 'RUN mkdir -p /usr/share/doc/bird2/',
                              'RUN touch /usr/share/doc/bird2/')):
            commands.append(line[4:])
        elif line not in ('ARG DEBIAN_FRONTEND=noninteractive', 'CMD ["/start.sh"]'):
            return  # Extra software or custom build instructions need their own image.
    if not body.strip().endswith('CMD ["/start.sh"]'):
        return
    service['image'] = image
    service.setdefault('volumes', []).append(service.pop('build') + ':/node-files:ro')
    service['command'] = ['sh', '-ec', '\n'.join([*commands, 'exec /start.sh'])]


def _cached_downloads(context, recipe):
    # Reuse release archives only if they match the service's pinned checksum.
    for name in ('nextcloud.tar.bz2', 'user-oidc.tar.gz', 'llama.zip', 'model.gguf'):
        if f'  /tmp/{name}' not in recipe:
            continue
        archive = Path(os.environ.get('EMUVISTA_CACHE', Path.home() / '.cache' / 'emuvista')) / name
        if not archive.is_file():
            continue
        digest = sha256()
        with archive.open('rb') as stream:
            for chunk in iter(lambda: stream.read(1024 * 1024), b''):
                digest.update(chunk)
        if f'{digest.hexdigest()}  /tmp/{name}' not in recipe:
            continue
        shutil.copyfile(archive, context / name)
        recipe = ''.join(
            f'COPY {name} /tmp/{name}\n'
            if (line.startswith('RUN curl ') and line.endswith(f' -o /tmp/{name}\n'))
            or line.startswith(f'RUN sh fetch.sh {name} ') else line
            for line in recipe.splitlines(keepends=True)
        )
    return recipe


def _install_public_gateway(output, project):
    services = project['services']
    visitor_network = 'net_163_net0'

    def node_address(name, network):
        return services[name]['networks'][network]['ipv4_address']

    endpoints = {
        'website': node_address('hnode_164_website', 'net_164_dmz'),
        'wallet': node_address('hnode_164_payments', 'net_164_dmz'),
        'vpn': node_address('hnode_164_vpn', 'net_164_remote_access'),
    }
    template = Template(Path(__file__).with_name('public-gateway.conf').read_text())
    (output / 'public-gateway.conf').write_text(template.substitute(endpoints))
    # Preserve Docker's default route for replies to real clients. Send only
    # the three simulation destinations through the external visitor's router.
    router = node_address('brdnode_163_router0', visitor_network)
    routes = [f'ip route replace {ip}/32 via {router}' for ip in endpoints.values()]
    services['company-public-gateway'] = {
        'image': 'nginx:stable-alpine',
        'cap_add': ['NET_ADMIN'],
        'networks': [visitor_network],
        'ports': ['8094:8094/tcp', '8095:8095/tcp', '1194:1194/udp'],
        'volumes': ['./public-gateway.conf:/etc/nginx/nginx.conf:ro'],
        'command': ['sh', '-ec', '\n'.join([*routes, "exec nginx -g 'daemon off;'"])],
    }


def prepare_compose(output):
    manifest = output / 'docker-compose.yml'
    project = yaml.safe_load(manifest.read_text())
    services = project['services']
    from examples.H98_virtual_company.deployment.staff_access import install_staff_access, native_logins
    install_staff_access(output, services)
    native_logins(output, services)
    # SEED's aliases are single FROM instructions. Use those bases directly so
    # parallel builds never have to pull an intermediate image by its hash.
    dummies = output / 'dummies'
    aliases = {p.name: p.read_text().strip() for p in dummies.iterdir()}
    for name in aliases:
        del services[name]
    # The H98 frontend only serves built assets. It needs no payment import files.
    services['company-payment-app'].pop('volumes', None)
    local = dict(_local_images())
    _install_public_gateway(output, project)
    for name, service in services.items():
        if 'build' not in service:
            continue
        context = output / service['build']
        dockerfile = context / 'Dockerfile'
        first, body = dockerfile.read_text().split('\n', 1)
        base = first.removeprefix('FROM ')
        if base in aliases:
            first = aliases[base]
            service['depends_on'].remove(base)
            if not service['depends_on']:
                del service['depends_on']
            _use_base_image(service, first.removeprefix('FROM '), body)
            if 'build' not in service:
                dockerfile.unlink()
                continue
        elif base in local:
            # Build the repository's local base as part of the final image.
            source = local[base]
            shutil.copytree(source, context, dirs_exist_ok=True, ignore=shutil.ignore_patterns('Dockerfile', 'dist', 'node_modules'))
            first = (source / 'Dockerfile').read_text().rstrip()
            # Keep network-tool installation in the nginx base layer. Otherwise
            # every desk UI edit downloads the Debian package index again.
            if name == 'company-payment-app':
                base_recipe, marker, assets = first.partition('COPY --from=build ')
                if marker:
                    first = base_recipe.rstrip()
                    body = body.rstrip() + '\n' + marker + assets + '\n'
        else:
            continue
        recipe = first + '\n' + body
        # The app and gateway use identical nginx networking layers. Preserve
        # the gateway's original commands so the classic builder shares them.
        if name != 'company-payment-app':
            for operation in ('update', 'install'):
                recipe = recipe.replace('apt-get ' + operation, 'apt-get -o Acquire::Retries=5 ' + operation)
        if name == 'hnode_164_cloud':
            recipe = _cached_downloads(context, recipe)
        dockerfile.write_text(recipe)

    from examples.H98_virtual_company.deployment.banking import install_bank
    install_bank(output, project)

    # No model port is published. The internal network survives API restarts.
    project['networks']['inference'] = {'internal':True,'ipam':{'config':[{'subnet':'172.30.26.8/29'}]}}
    services['company-commerce-api']['networks']['inference'] = {'ipv4_address':'172.30.26.10'}
    model = output / 'company-local-model'
    shutil.copytree(ROOT / 'docker_images/ant-wallet/model', model)
    recipe = model / 'Dockerfile'
    recipe.write_text(_cached_downloads(model, recipe.read_text()))
    services['company-local-model'] = {
        'build': './company-local-model', 'networks': {'inference':{'ipv4_address':'172.30.26.11'}},
        'restart': 'unless-stopped',
    }

    # Only the external visitor LAN needs a Docker bridge for published ports.
    for name, network in project['networks'].items():
        if name.startswith('net_') and name != 'net_163_net0':
            network.pop('driver_opts', None)
            network['driver'] = 'macvlan'
    for name in ('internetmap_toplogy.map.seed', 'internetmap_geo.map.seed'):
        services[name]['ports'] = ['127.0.0.1:' + port for port in services[name]['ports']]
    services['traffic_observer.system.seed']['environment']['TRAFFIC_CONTROL_ADDR'] = '172.30.0.1:19090'
    services['internetmap_geo.map.seed']['extra_hosts'] = ['host.docker.internal:172.30.0.1']
    from examples.H98_virtual_company.history.install import install_history
    install_history(output)
    for name in aliases:
        (dummies / name).unlink()
    dummies.rmdir()
    return project


def write_compose(output, project, name):
    """Recreate all consumers of replaced bind mounts when recompiling a scenario."""
    generation = uuid4().hex
    project['name'] = name
    for service in project['services'].values():
        service.setdefault('labels', {})[f'org.emuvista.{name}.generation'] = generation
    (output / 'docker-compose.yml').write_text(yaml.safe_dump(project, sort_keys=False, width=120))

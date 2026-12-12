"""Prepare the generated H98 project for a single Compose build."""

from hashlib import sha256
from pathlib import Path
import shutil
from uuid import uuid4

import yaml


ROOT = Path(__file__).resolve().parents[2]


def _local_images():
    for group in ('identity', 'workchat'):
        folder = ROOT / 'docker_images' / group
        manifest = yaml.safe_load((folder / 'compose.yml').read_text())
        for service in manifest['services'].values():
            yield service['image'], folder / service['build']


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
    for name in ('nextcloud.tar.bz2', 'user-oidc.tar.gz'):
        archive = Path.home() / '.cache' / 'emuvista' / name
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
            if line.startswith('RUN curl ') and line.endswith(f' -o /tmp/{name}\n') else line
            for line in recipe.splitlines(keepends=True)
        )
    return recipe


def prepare_compose(output):
    manifest = output / 'docker-compose.yml'
    project = yaml.safe_load(manifest.read_text())
    services = project['services']
    # SEED's aliases are single FROM instructions. Use those bases directly so
    # parallel builds never have to pull an intermediate image by its hash.
    dummies = output / 'dummies'
    aliases = {p.name: p.read_text().strip() for p in dummies.iterdir()}
    for name in aliases:
        del services[name]
    local = dict(_local_images())
    # Recompiling replaces bind-mounted files and may allocate new databases.
    # Recreate their consumers too, even if their own compose fields are unchanged.
    generation = uuid4().hex
    for name, service in services.items():
        service.setdefault('labels', {})['org.emuvista.h98.generation'] = generation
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
            shutil.copytree(source, context, dirs_exist_ok=True, ignore=shutil.ignore_patterns('Dockerfile'))
            first = (source / 'Dockerfile').read_text().rstrip()
        else:
            continue
        recipe = first + '\n' + body
        # A transient mirror error should not abort all parallel node builds.
        recipe = recipe.replace('apt-get ', 'apt-get -o Acquire::Retries=5 ')
        if name == 'hnode_164_cloud':
            recipe = _cached_downloads(context, recipe)
        dockerfile.write_text(recipe)

    # Parentless macvlan LANs keep simulated routing off the host's bridge
    # firewall. Keep the public website on a bridge for its loopback port.
    for name, network in project['networks'].items():
        if name.startswith('net_') and name != 'net_164_dmz':
            network.pop('driver_opts', None)
            network['driver'] = 'macvlan'
    for name in ('internetmap_toplogy.map.seed', 'internetmap_geo.map.seed'):
        services[name]['ports'] = ['127.0.0.1:' + port for port in services[name]['ports']]
    services['traffic_observer.system.seed']['environment']['TRAFFIC_CONTROL_ADDR'] = '172.30.0.1:19090'
    services['internetmap_geo.map.seed']['extra_hosts'] = ['host.docker.internal:172.30.0.1']
    project['name'] = 'h98'
    manifest.write_text(yaml.safe_dump(project, sort_keys=False, width=120))
    for name in aliases:
        (dummies / name).unlink()
    dummies.rmdir()

"""Native developer portal and API publisher for the company demo."""

from seedemu.containerBundle import ContainerBundle
from seedemu.containerBundle.ContainerBundle import PreparedContainer

from emuvista.bundles import company, urls


class OpenPlatformBundle(ContainerBundle):
    """Use WSO2 API Manager's single-node distribution and embedded database."""

    def __init__(self, emulator, hostname, name='company-open-platform', state=None):
        super().__init__(emulator=emulator)
        self._name = name
        self._hostname = urls.hostname(hostname)
        self._state = state
        self._containers = {'server': PreparedContainer(name=name, emulator=emulator)}

    def getURL(self):
        return f'https://{self._hostname}:9443'

    def configure(self):
        super().configure()
        company.assign_networks(self, ('server',), ())

    def install(self):
        state = company.state_directory(self._name, self._state, ('database', 'deployment'))
        node = self.getContainer('server')
        script = """#!/bin/sh
set -eu
for name in database deployment; do
    native="$WSO2_SERVER_HOME/repository/$name"
    saved="/var/lib/company-open-platform/$name"
    if [ ! -f "$saved/.company-initialized" ]; then
        cp -a "$native/." "$saved/"
        chown -R 10001:10001 "$saved"
        touch "$saved/.company-initialized"
    fi
    if [ -d "$native" ] && [ ! -L "$native" ]; then
        mv "$native" "$native.image"
    fi
    if [ ! -L "$native" ]; then
        ln -s "$saved" "$native"
    fi
done
exec su -s /bin/bash wso2carbon /home/wso2carbon/docker-entrypoint.sh "$@"
"""
        company.prepare_container(node, {
            'image': 'wso2/wso2am:4.5.0-alpine',
            'command': [],
            # The temporary parent is private to the compiling user (0700).
            # Mount only the directories owned by the WSO2 runtime account.
            'volumes': [f'{state / name}:/var/lib/company-open-platform/{name}'
                        for name in ('database', 'deployment')],
            'restart': 'unless-stopped',
        }, script=script, dockerfile_lines=[
            f'RUN sed -i \'s/^hostname = "localhost"$/hostname = "{self._hostname}"/\' '
            '"$WSO2_SERVER_HOME/repository/conf/deployment.toml" '
            f'&& grep -Fx \'hostname = "{self._hostname}"\' "$WSO2_SERVER_HOME/repository/conf/deployment.toml"',
        ])
        return super().install()

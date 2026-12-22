"""Install a multiplayer Python world on a SEED host."""

import json
import secrets
from pathlib import Path

from seedemu.core import Server

HERE = Path(__file__).resolve().parent


class EmuVistaSimServer(Server):
    def __init__(self):
        super().__init__()
        self._world_dir = None
        self._map = None
        self._mount_map = False
        self._actions = None
        self._entry = "server.py"
        self._residents = []
        self._resident_hosts = []
        self._host_port = None
        self._play = False
        self._speech_key = None
        self._hostname = None
        self._payment = None

    def setResidents(self, residents):
        """Set the roster of residents identified by their emulator network address."""
        self._residents = [dict(resident) for resident in residents]
        return self

    def addResidentHost(self, resident, host):
        """SEED assigns the host's interface address during rendering."""
        self._resident_hosts.append((dict(resident), host))
        return self

    def setMap(self, path, *, mount=False):
        """Copy the map into the image or bind-mount the host file read-only."""
        map_file = Path(path).expanduser().resolve()
        if not map_file.is_file():
            raise ValueError(f'Map file does not exist: {map_file}')
        self._map = map_file
        self._mount_map = mount
        return self

    def setActions(self, path):
        """Install trusted experiment-specific setup(world) alongside the built-in server."""
        actions = Path(path).expanduser().resolve()
        if not actions.is_file():
            raise ValueError(f'Actions file does not exist: {actions}')
        self._actions = actions
        return self

    def setWorldDirectory(self, path):
        """Mount a custom server and its assets at /opt/world."""
        world = Path(path).expanduser().resolve()
        for entry in ('server.py', 'example/play.py'):
            if (world / entry).is_file():
                self._world_dir = world
                self._entry = entry
                return self
        raise ValueError(f'Missing server.py or example/play.py in {world}')

    def enableHostAccess(self, port=8088):
        if type(port) is not int or not 1 <= port <= 65535:
            raise ValueError('Host port must be between 1 and 65535')
        self._host_port = port
        return self

    def enablePlay(self):
        """Connect host Play through a private bind mount in the deployment."""
        self._play = True
        return self

    def enableSpeechOverlay(self):
        """Return the read-only key for adding nearby speech bubbles to avatar snapshots."""
        if self._speech_key is None:
            self._speech_key = secrets.token_hex(32)
        return self._speech_key

    def setHostname(self, hostname):
        """Set the DNS name or IPv4 address reachable by the resident nodes."""
        self._hostname = hostname
        return self

    def getAgentTools(self):
        if not self._hostname:
            raise ValueError('Set the game hostname or address before exporting agent tools')
        config = {'url': f'http://{self._hostname}:8088'}
        if self._payment:
            if 'shop' in self._payment:
                config['shop'] = self._payment['shop']['building']
            else:
                config['purchase_token'] = self._payment['purchase_token']
        return {'name': 'game', 'source': HERE / 'tools/game', 'configuration': {'game': config}}

    def connectPayment(self, payment, wallets, group='SEED'):
        """Resolve public wallet IDs to the recipient emails used by payment.transfer."""
        providers = payment.getAgentTools()['configuration']
        directory = next(iter(providers.values()))['wallets'][group]
        emails = {account: email for email, account in directory.items()}
        self._payment = {
            'wallets': wallets, 'emails': {account: emails[account] for account in wallets.values()},
            'purchase_token': secrets.token_urlsafe(32),
        }
        return self

    def connectShop(self, shop, building, delivery_key):
        """Use Shop checkout and accept fulfillment only from its server."""
        if not self._payment or not building or not delivery_key:
            raise ValueError('Shop needs connectPayment(), a building ID and a delivery key')
        self._payment['shop'] = {
            'building': building, 'key': delivery_key, 'catalog': shop.getURL() + '/wp-json/emuvista/v1/catalog',
        }
        return self

    def install(self, node):
        node.addSoftware('python3')
        residents = [{**person, 'address': str(host.getInterfaces()[0].getAddress())}
                     for person, host in self._resident_hosts]
        node.setFile('/etc/game-agents.json', json.dumps(residents + self._residents))
        if self._world_dir is None:
            world = HERE / 'world'
            if self._map is None:
                raise ValueError('Supply a map with setMap() or a custom server with setWorldDirectory()')
            if self._mount_map:
                node.addSharedFolder('/opt/world/map.json', str(self._map), read_only=True,
                                     bind={'create_host_path': False})
            else:
                node.importFile(str(self._map), '/opt/world/map.json')
            objects = world / 'map_objects'
            files = [world / 'server.py', world / 'world_map.py', world / 'navigation.py',
                     *sorted(objects.rglob('*.py')), *sorted(objects.rglob('*.json'))]
            for path in files:
                node.importFile(str(path), '/opt/world/' + path.relative_to(world).as_posix())
        else:
            node.addSharedFolder('/opt/world', str(self._world_dir), read_only=True,
                                 bind={'create_host_path': False})
        if self._host_port is not None:
            node.addPortForwarding(f'127.0.0.1:{self._host_port}', 8088)
        env = ''
        if self._play:
            node.addSharedFolder('/run/emuvistasim', './sim', bind={'create_host_path': False})
            env += 'EMUVISTA_PLAY_SOCKET=/run/emuvistasim/api.sock '
        if self._payment:
            node.setFile('/etc/game-payment.json', json.dumps(self._payment))
            node.addBuildCommandAtEnd('chmod 600 /etc/game-payment.json')
            env += 'EMUVISTA_PAYMENT_FILE=/etc/game-payment.json '
        if self._speech_key is not None:
            node.setFile('/etc/game-speech.key', self._speech_key)
            node.addBuildCommandAtEnd('chmod 600 /etc/game-speech.key')
            env += 'EMUVISTA_SPEECH_KEY_FILE=/etc/game-speech.key '
        if self._actions:
            if self._world_dir is not None:
                raise ValueError('setActions() requires the built-in server')
            node.importFile(str(self._actions), '/opt/world/experiment_actions.py')
            env += 'EMUVISTA_ACTIONS=/opt/world/experiment_actions.py '
        node.appendStartCommand(env + f'python3 -B -u /opt/world/{self._entry} --bind 0.0.0.0 '
                                '--agents /etc/game-agents.json > /var/log/emuvistasim.log 2>&1', fork=True)
        node.addDockerCommand('HEALTHCHECK CMD curl -fsS http://127.0.0.1:8088/health >/dev/null || exit 1')

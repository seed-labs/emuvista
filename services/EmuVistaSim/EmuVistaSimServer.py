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
        self._actions = None
        self._entry = "server.py"
        self._residents = []
        self._state_port = None
        self._bridge_key = None
        self._hostname = None
        self._payment = None

    def setResidents(self, residents):
        """Set the roster of residents identified by their emulator network address."""
        self._residents = [dict(resident) for resident in residents]
        return self

    def setMap(self, path):
        """Install this map alongside the built-in server."""
        map_file = Path(path).expanduser().resolve()
        if not map_file.is_file():
            raise ValueError(f'Map file does not exist: {map_file}')
        self._map = map_file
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

    def enableHostAccess(self, port=8090):
        if type(port) is not int or not 1 <= port <= 65535:
            raise ValueError('State port must be between 1 and 65535')
        self._state_port = port
        return self

    def enableUEBridge(self):
        """Require UE for spatial commands and return the key for the host bridge."""
        if self._bridge_key is None:
            self._bridge_key = secrets.token_hex(32)
        return self._bridge_key

    def setHostname(self, hostname):
        """Set the DNS name or IPv4 address reachable by the resident nodes."""
        self._hostname = hostname
        return self

    def getAgentTools(self):
        if not self._hostname:
            raise ValueError('Set the game hostname or address before exporting agent tools')
        config = {'url': f'http://{self._hostname}:8088'}
        if self._payment:
            config['purchase_token'] = self._payment['purchase_token']
        return {'name': 'game', 'source': HERE / 'tools/game', 'configuration': config}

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

    def install(self, node):
        node.addSoftware('python3')
        node.setFile('/etc/game-agents.json', json.dumps(self._residents))
        if self._world_dir is None:
            world = HERE / 'world'
            if self._map is None:
                raise ValueError('Supply a map with setMap() or a custom server with setWorldDirectory()')
            node.importFile(str(self._map), '/opt/world/map.json')
            if self._bridge_key is not None:
                for module in ['__init__.py', 'ue/__init__.py', 'ue/positions.py', 'ue/server.py']:
                    node.importFile(str(HERE / 'plugins' / module), '/opt/plugins/' + module)
            objects = world / 'map_objects'
            files = [world / 'server.py', world / 'world_map.py',
                     *sorted(objects.rglob('*.py')), *sorted(objects.rglob('*.json'))]
            for path in files:
                node.importFile(str(path), '/opt/world/' + path.relative_to(world).as_posix())
        else:
            node.addSharedFolder('/opt/world', str(self._world_dir), read_only=True,
                                 bind={'create_host_path': False})
        if self._state_port is not None:
            node.addPortForwarding(f'127.0.0.1:{self._state_port}', 8090)
        env = ''
        if self._payment:
            node.setFile('/etc/game-payment.json', json.dumps(self._payment))
            node.addBuildCommandAtEnd('chmod 600 /etc/game-payment.json')
            env += 'E20_PAYMENT_FILE=/etc/game-payment.json '
        if self._bridge_key is not None:
            node.setFile('/etc/e20-bridge.key', self._bridge_key)
            env += 'E20_UE_KEY_FILE=/etc/e20-bridge.key '
        if self._actions:
            if self._world_dir is not None:
                raise ValueError('setActions() requires the built-in server')
            node.importFile(str(self._actions), '/opt/world/experiment_actions.py')
            env += 'EMUVISTA_ACTIONS=/opt/world/experiment_actions.py '
        node.appendStartCommand(env + f'python3 -B -u /opt/world/{self._entry} --bind 0.0.0.0 '
                                '--agents /etc/game-agents.json > /var/log/emuvistasim.log 2>&1', fork=True)
        node.addDockerCommand('HEALTHCHECK CMD curl -fsS http://127.0.0.1:8090/api/state >/dev/null || exit 1')

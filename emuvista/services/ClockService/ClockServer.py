"""Serve the simulation time and periodic ticks on a SEED host."""

from seedemu.core import Server

from .ClockTemplates import ClockFileTemplates


class ClockServer(Server):
    def __init__(self):
        super().__init__()
        self.setDisplayName('World Clock')
        self.appendClassName('ClockServer')
        self._origin = None

    def setTimeOrigin(self, directory):
        """Read origin.json from a host directory once the experiment starts."""
        self._origin = str(directory)
        return self

    def install(self, node):
        node.addSoftware('python3')
        if self._origin:
            node.addSharedFolder('/run/world-clock', self._origin, read_only=True,
                                 bind={'create_host_path': False})
        node.setFile('/opt/emuvista-clock/server.py', ClockFileTemplates['server.py'])
        node.appendStartCommand(
            'python3 -u /opt/emuvista-clock/server.py > /var/log/world-clock.log 2>&1',
            fork=True,
        )
        node.addDockerCommand(
            'HEALTHCHECK --interval=2s --timeout=2s --start-period=5s --retries=15 '
            'CMD python3 -c "import urllib.request; '
            "urllib.request.urlopen('http://127.0.0.1:8080/time', timeout=1).read()\""
        )

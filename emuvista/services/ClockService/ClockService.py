"""One time source shared by the world."""

from seedemu.core import Service

from .ClockServer import ClockServer


class ClockService(Service):
    def __init__(self):
        super().__init__()
        self.addDependency('Base', False, False)
        self.addDependency('Routing', False, False)

    def _createServer(self):
        return ClockServer()

    def getURL(self):
        """Resolve the world's single clock from its SEED binding."""
        (_, node), = self.getTargets()
        return f'http://{node.getInterfaces()[0].getAddress()}:8080'

    def getName(self):
        return 'ClockService'

    def print(self, indent):
        return ' ' * indent + 'ClockService\n'

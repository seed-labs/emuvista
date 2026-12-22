"""Register the EmuVistaSim service and its SEED layer dependencies."""

from seedemu.core import Service

from .EmuVistaSimServer import EmuVistaSimServer


class EmuVistaSim(Service):
    def __init__(self):
        super().__init__()
        self.addDependency('Base', False, False)
        self.addDependency('Routing', False, False)

    def _createServer(self):
        return EmuVistaSimServer()

    def getName(self):
        return 'EmuVistaSim'

    def print(self, indent):
        return ' ' * indent + 'EmuVistaSim\n'

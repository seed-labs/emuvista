"""SEED service and standalone Python clients for a shared game world."""

try:
    from .EmuVistaSimServer import EmuVistaSimServer
    from .EmuVistaSimService import EmuVistaSim
except ModuleNotFoundError as exc:
    # Play and map utilities also run without SEED.
    if exc.name != 'seedemu':
        raise
    __all__ = []
else:
    __all__ = ['EmuVistaSim', 'EmuVistaSimServer']

"""SEED service and standalone Python clients for a shared game world."""

try:
    from .EmuVistaSimService import EmuVistaSim
    from .EmuVistaSimServer import EmuVistaSimServer
except ModuleNotFoundError as exc:
    # The UE bridge and map utilities also run without SEED.
    if exc.name != 'seedemu':
        raise
    __all__ = []
else:
    __all__ = ['EmuVistaSimServer', 'EmuVistaSim']

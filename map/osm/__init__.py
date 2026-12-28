"""Import an OpenStreetMap neighborhood from a local Overpass JSON file."""

from pathlib import Path

from emuvista.services.EmuVistaSim.world.world_map import WorldMap

from .base_map import MapBase, read_overpass
from .converter import build_map
from .geometry import LocalMap

__all__ = ["LocalMap", "MapBase", "build_map", "load_map", "read_overpass"]


def load_map(center: tuple[float, float], radius: int, name: str, *,
             source: str | Path) -> WorldMap:
    """Project local data around (latitude, longitude) with a radius in metres."""
    area = LocalMap(*center, radius)
    return build_map(read_overpass(source)["elements"], area, name)

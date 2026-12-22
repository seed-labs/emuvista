"""Import an OpenStreetMap neighborhood from a local Overpass JSON file."""

import json
from pathlib import Path

from emuvista.services.EmuVistaSim.world.world_map import WorldMap

from .converter import build_map
from .geometry import LocalMap


def read_overpass(source: str | Path) -> dict:
    """Read and validate the original Overpass document without projecting it."""
    data = json.loads(Path(source).expanduser().read_bytes())
    if not isinstance(data, dict) or not isinstance(data.get("elements"), list):
        raise TypeError("需要 Overpass JSON（out geom），不支持 GeoJSON。")
    if data.get("remark"):
        raise ValueError(f"Overpass 返回不完整数据：{data['remark']}")
    for element in data["elements"]:
        if not isinstance(element, dict) or "type" not in element or "id" not in element:
            raise ValueError("elements 中的每个地物都需要 type 和 id。")
        if element["type"] == "way" and not element.get("geometry"):
            raise ValueError(f"way {element['id']} 缺少几何坐标，请使用 out geom; 导出原始 JSON。")
    return data


def load_map(center: tuple[float, float], radius: int, name: str, *,
             source: str | Path) -> WorldMap:
    """Project local data around (latitude, longitude) with a radius in metres."""
    area = LocalMap(*center, radius)
    return build_map(read_overpass(source)["elements"], area, name)

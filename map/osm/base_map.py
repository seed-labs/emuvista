"""Reusable projected geography, independent of simulation rooms, players and inventory."""

import json
from copy import deepcopy
from dataclasses import asdict, dataclass
from itertools import chain
from pathlib import Path
from tempfile import TemporaryDirectory

from emuvista.services.EmuVistaSim.world.map_format import (
    expand_layers,
    format_map,
    pack_layers,
)

from .converter import Geometry, project
from .enrichment import known_fields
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


def first_coordinate(elements):
    """按输入顺序取第一个可用于地图投影的坐标。"""
    for element in elements:
        for part in chain((element,), element.get("members", ())):
            for point in chain((part,), part.get("geometry", ())):
                if not point:
                    continue
                lat, lon = point.get("lat"), point.get("lon")
                if (type(lat) in (int, float) and -90 < lat < 90
                        and type(lon) in (int, float) and -180 <= lon <= 180):
                    return lat, lon
    raise ValueError("找不到有效的地图坐标，请检查 Overpass 数据是否使用 out geom; 导出。")


def write_atomic(path, content):
    path.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=path.parent) as directory:
        temp = Path(directory) / path.name
        temp.write_text(content, encoding="utf-8")
        if path.exists():
            temp.chmod(path.stat().st_mode & 0o777)
        temp.replace(path)


@dataclass(frozen=True)
class MapBase:
    name: str
    center: tuple[float, float]
    radius: float | None
    geometry: Geometry
    osm3s: dict | None = None

    @property
    def area(self):
        return LocalMap(*self.center, radius=float("inf") if self.radius is None else self.radius)

    @classmethod
    def from_overpass(cls, source, *, name=None, center=None, radius=None, enrichment=None):
        """Project relative to a fixed origin when supplied. Network use is opt-in."""
        data = read_overpass(source)
        if data.get("format") == "emuvista.osm.v1":
            raise ValueError("已有基础文件请用 MapBase.load 或 --base。")
        elements = data["elements"]
        lat, lon = center if center is not None else first_coordinate(elements)
        area = LocalMap(lat, lon, radius=float("inf") if radius is None else radius)
        if enrichment is not None:
            enrichment.buildings(elements, name or "")
        # Even without a model, honour explicit OSM types and floor counts.
        for element in elements:
            tags = element.get("tags", {})
            if tags.get("building") not in (None, "no"):
                profile = {**element.get("building_profile", {}), **known_fields(tags)}
                if profile:
                    element["building_profile"] = profile
        geometry = project(elements, area)
        if enrichment is not None:
            descriptions = enrichment.surfaces(geometry.ground_surfaces, elements, name or "")
            for surface in geometry.ground_surfaces:
                if surface.id in descriptions:
                    surface.description = descriptions[surface.id]
        return cls(name or f"街区 {lat}, {lon}", (lat, lon), radius, geometry, data.get("osm3s"))

    def instantiate(self, **scenario):
        """Instantiate a fresh playable map without reprojecting or changing the base."""
        from ..world_generator import generate_world

        return generate_world(self, **scenario)

    def _new_world(self, premises=None):
        return deepcopy(self.geometry).into_world(self.name, self.area.radius, premises)

    def save(self, path):
        data = asdict(self, dict_factory=lambda pairs: {k: v for k, v in pairs if v is not None})
        pack_layers(data["geometry"])
        write_atomic(Path(path).expanduser(), format_map({"format": "emuvista.osm.v3", **data}) + "\n")

    @classmethod
    def load(cls, path):
        data = json.loads(Path(path).expanduser().read_bytes())
        version = data.pop("format", None) if isinstance(data, dict) else None
        if version == "emuvista.osm.v1":
            # Older snapshots stored enriched Overpass data and surface labels.
            area = LocalMap(*data["center"], radius=float("inf") if data["radius"] is None else data["radius"])
            geometry = project(data.pop("elements"), area)
            descriptions = data.pop("surface_descriptions")
            for surface in geometry.ground_surfaces:
                surface.description = descriptions.get(surface.id, surface.description)
        elif version in ("emuvista.osm.v2", "emuvista.osm.v3"):
            layers = data.pop("geometry")
            if version == "emuvista.osm.v3":
                layers = expand_layers(layers)
                data.setdefault("radius", None)
            geometry = Geometry.from_dict(layers)
        else:
            raise ValueError("需要 MapBase 基础文件。原始 Overpass 数据请用 from_overpass。")
        data["center"] = tuple(data["center"])
        return cls(geometry=geometry, **data)

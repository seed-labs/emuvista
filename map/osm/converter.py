"""Convert OSM roads, buildings and points of interest to EmuVistaSim objects."""

from copy import deepcopy
from dataclasses import dataclass
from itertools import pairwise
from math import hypot, isfinite

from emuvista.services.EmuVistaSim.world.map_objects import (
    Building,
    Item,
    Player,
    Road,
    Surface,
    Transform,
)
from emuvista.services.EmuVistaSim.world.map_objects.places.surface import (
    contains_point,
)
from emuvista.services.EmuVistaSim.world.navigation import obstacles
from emuvista.services.EmuVistaSim.world.world_map import WorldMap

from .geometry import LocalMap, center, outlines
from .surfaces import polygons_for, surfaces_for

WIDTHS = {
    "motorway": 20, "trunk": 16, "primary": 16, "secondary": 12, "tertiary": 10,
    "residential": 8, "unclassified": 8, "living_street": 6, "service": 5,
    "pedestrian": 5, "track": 4, "cycleway": 3, "footway": 2, "path": 2, "steps": 2,
}
AMENITIES = {
    "cafe": "咖啡馆", "restaurant": "餐馆", "fast_food": "快餐店", "bar": "酒吧",
    "bank": "银行", "pharmacy": "药店", "post_office": "邮局", "cinema": "电影院",
    "theatre": "剧场", "library": "图书馆", "hospital": "医院", "clinic": "诊所",
    "school": "学校", "kindergarten": "幼儿园", "university": "大学", "police": "警察局",
    "fire_station": "消防站", "community_centre": "社区中心", "place_of_worship": "宗教场所",
}
SHOPS = {
    "supermarket": "超市", "convenience": "便利店", "books": "书店", "bakery": "面包店",
    "florist": "花店", "deli": "熟食店", "mall": "商场", "clothes": "服装店",
}
TOURISM = {"hotel": "酒店", "hostel": "旅舍", "museum": "博物馆", "guest_house": "民宿"}


def label(tags):
    return tags.get("name:zh") or tags.get("name")


def use(tags):
    if tags.get("shop") not in (None, "no", "vacant"):
        return SHOPS.get(tags["shop"], "商店")
    if tags.get("office") not in (None, "no"):
        return "办公楼"
    return AMENITIES.get(tags.get("amenity")) or TOURISM.get(tags.get("tourism"))


def building_kind(tags, profile=None):
    """Use a recorded purpose or a concrete building type without guessing a use."""
    purpose = use(tags) or tags.get("building:use")
    kind = purpose or (profile or {}).get("building_type") or tags.get("building")
    if kind in (None, "yes", "no", "generic"):
        return None
    return AMENITIES.get(kind) or TOURISM.get(kind) or kind


def roads_for(element, area):
    tags = element["tags"]
    kind = tags["highway"].removesuffix("_link")
    if kind not in WIDTHS or tags.get("area") == "yes" or tags.get("tunnel") == "yes":
        return
    try:
        width = float(str(tags.get("width", "")).removesuffix("m").strip())
    except ValueError:
        width = 0
    if not isfinite(width) or width <= 0:
        width = WIDTHS[kind]
    points = map(area.xy, element["geometry"])
    for index, (a, b) in enumerate(pairwise(points)):
        segment = area.clip(a, b)
        if segment:
            start, end = segment
            yield Road(f"road_{element['id']}_{index}", label(tags) or kind, start, end, width)


def sites_for(elements, area):
    # A campus or clinic boundary can enclose many buildings, or none at all.
    # Its center is neither a building location nor a tenant of a nearby building.
    candidates = []
    for element in elements:
        tags = element.get("tags", {})
        if (element["type"] in ("way", "relation") and tags.get("building") in (None, "no")
                and tags.get("area") != "no" and (kind := use(tags))):
            candidates.append((element, kind))
    return sorted(polygons_for(candidates, area, "osm"), key=lambda site: site.area, reverse=True)


def buildings_for(elements, area):
    # A relation may also include tagged ways. Emit its outer rings only once.
    members = {m["ref"] for e in elements if e["type"] == "relation" and "building" in e.get("tags", {})
               for m in e.get("members", []) if m["type"] == "way" and m.get("role", "") in ("outer", "")}
    blocks, places = [], []
    for element in elements:
        tags = element.get("tags", {})
        key = f"osm_{element['type']}_{element['id']}"
        building = tags.get("building") not in (None, "no")
        if element["type"] == "node":
            if building or use(tags):
                places.append((key, tags, area.xy(element)))
        elif element["type"] == "way" and element["id"] in members:
            continue
        elif building:
            for index, ring in enumerate(outlines(element, area)):
                if hypot(*center(ring)) <= area.radius:
                    blocks.append((key if not index else f"{key}_{index}", element, ring, []))

    # Prefer the smallest containing building for nested outlines.
    def size(block):
        return abs(sum(a * d - b * c for (a, b), (c, d) in pairwise(block[2])))

    blocks.sort(key=size)
    standalone = []
    for key, tags, point in places:
        if hypot(*point) > area.radius:
            continue
        for _, _, ring, tenants in blocks:
            if contains_point(ring, point):
                tenants.append(tags)
                break
        else:
            standalone.append((key, tags, point))

    for key, element, ring, tenants in blocks:
        tags = element["tags"]
        x, y = center(ring)
        profile = element.get("building_profile")
        kind = building_kind(tags, profile)
        tenant_name = label(tenants[0]) if len(tenants) == 1 else None
        name = label(tags) or tenant_name or element.get("display_name") or kind or key
        details = []
        for tenant in tenants:
            title, category = label(tenant), building_kind(tenant)
            if title and title != name:
                details.append(f"{title}（{category}）" if category else title)
            elif category:
                details.append(category)
        description = element.get("description")
        if not description:
            if kind and kind not in details:
                details.insert(0, kind)
            description = "，".join(details) or None
        elif details:
            # Keep mapped places separate from the model's description of the exterior.
            description += " 地图标注了" + "、".join(details) + "。"
        footprint = [[round(a - x, 3), round(b - y, 3)] for a, b in ring[:-1]]
        yield Building(id=key, name=name, description=description, building_profile=deepcopy(profile),
                       transform=Transform((x, y, 0)), footprint=footprint)

    # A standalone POI has a known location but no reliable dimensions.
    for key, tags, (x, y) in standalone:
        kind = building_kind(tags)
        yield Building(id=key, name=label(tags) or kind or key, description=f"{kind or ''}（位置标记，占地为估计值）",
                       transform=Transform((x, y, 0)), footprint=[[-2, -2], [2, -2], [2, 2], [-2, 2]])


def spawn(roads, buildings, radius):
    boxes = list(obstacles(buildings, []))
    candidates = [road.midpoint for road in roads]
    candidates.sort(key=lambda p: hypot(*p[:2]))
    candidates.append((0, 0, 0))
    # Maps containing only buildings still need an outdoor spawn.
    for x1, y1, x2, y2 in boxes:
        candidates.extend([(x1 - 1, y1 - 1, 0), (x2 + 1, y2 + 1, 0)])
    for x, y, z in candidates:
        x, y = round(x, 3), round(y, 3)
        if hypot(x, y) <= radius and not any(left < x < right and b < y < t for left, b, right, t in boxes):
            return x, y, z
    raise ValueError("没有找到室外出生点，请调整中心或增大范围。")


@dataclass
class Geometry:
    """Projected, static layers. No player, furnishings or navigation graph."""

    roads: list[Road]
    buildings: list[Building]
    items: list[Item]
    ground_surfaces: list[Surface]
    sites: list[Surface]

    @classmethod
    def from_dict(cls, data):
        return cls(
            roads=[Road.from_dict(r) for r in data["roads"]],
            buildings=[Building.from_dict(b) for b in data["buildings"]],
            items=[Item.from_dict(i) for i in data["items"]],
            ground_surfaces=[Surface.from_dict(s) for s in data["ground_surfaces"]],
            sites=[Surface.from_dict(s) for s in data["sites"]],
        )

    def into_world(self, name, radius, premises=None):
        """Consume fresh layers, placing scenario buildings before spawn and ID binding."""
        if premises:
            from ..building_placement import place_premises

            place_premises(premises, self.sites, self.buildings, self.roads, self.ground_surfaces)
        player = Player("玩家", position=spawn(self.roads, self.buildings, radius))
        return WorldMap(name, roads=self.roads, round_road_caps=True, buildings=self.buildings,
                        items=self.items, player=player, default_ground="concrete",
                        ground_surfaces=self.ground_surfaces, sites=self.sites or None)


def project(elements: list[dict], area: LocalMap) -> Geometry:
    roads = [road for e in elements if e["type"] == "way" and "highway" in e.get("tags", {})
             for road in roads_for(e, area)]
    buildings = list(buildings_for(elements, area))
    sites = sites_for(elements, area)
    if not roads and not buildings and not sites:
        raise ValueError("区域内没有可用的道路、建筑或场所，请检查坐标、范围和输入数据。")
    # Gate nodes lie on the road. A building footprint would block that entrance.
    gates = []
    for node in elements:
        tags = node.get("tags", {})
        if node["type"] == "node" and tags.get("barrier") == "gate" and label(tags):
            point = area.xy(node)
            if hypot(*point) <= area.radius:
                gates.append(Item(id=f"gate_{node['id']}", name=label(tags), type="gate",
                                  transform=Transform((*point, 0))))
    return Geometry(roads, buildings, gates, surfaces_for(elements, area), sites)


def build_map(elements: list[dict], area: LocalMap, name: str, *, premises=None) -> WorldMap:
    """Convert decoded Overpass elements into a walkable neighborhood."""
    return project(elements, area).into_world(name, area.radius, premises)

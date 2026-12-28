"""Place simulated buildings inside mapped premises before computing spawn or navigation."""

from math import ceil, isfinite

from emuvista.services.EmuVistaSim.world.map_objects import (
    Building,
    Item,
    Room,
    Transform,
)
from emuvista.services.EmuVistaSim.world.map_objects.prefabs import (
    INTERIOR_PREFABS,
    SITE_PREFABS,
)
from emuvista.services.EmuVistaSim.world.navigation import obstacles

from .osm.geometry import center


def intersects(a, b, box):
    """Segment vs closed rectangle, including a segment entirely inside the box."""
    x, y = a[:2]
    u, v = b[:2]
    left, bottom, right, top = box
    if max(x, u) < left or min(x, u) > right or max(y, v) < bottom or min(y, v) > top:
        return False
    # The only remaining separating axis is normal to the segment.
    return abs((v - y) * (left + right - 2 * x) - (u - x) * (bottom + top - 2 * y)) <= (
        abs(v - y) * (right - left) + abs(u - x) * (top - bottom)
    )


def fits(site, box, blocked, roads, water):
    left, bottom, right, top = box
    if any(left < r and right > l and bottom < t and top > b for l, b, r, t in blocked):
        return False
    # Checking corners alone misses concave boundaries and enclosed holes.
    if not site.contains((left, bottom)) or any(s.contains((left, bottom)) for s in water):
        return False
    for polygon in (site, *water):
        for ring in (polygon.footprint, *polygon.holes):
            if any(intersects(ring[i - 1], point, box) for i, point in enumerate(ring)):
                return False
    for road in roads:
        d = road.width / 2
        if intersects(road.start, road.end, (left - d, bottom - d, right + d, top + d)):
            return False
    return True


def positions(site):
    """Search outwards on a two-metre grid, with deterministic tie breaking."""
    x, y = center(site.footprint)
    limit = ceil(max(max(abs(u - x), abs(v - y)) for u, v in site.footprint))
    yield x, y
    for d in range(2, limit + 1, 2):
        for delta in range(-d, d, 2):
            yield x + delta, y + d
            yield x + d, y - delta
            yield x - delta, y - d
            yield x - d, y + delta


def local_id(value):
    if not isinstance(value, str) or not value or "." in value or any(c.isspace() for c in value):
        raise ValueError(f"场所内的楼栋、房间和物品需要不含空格或句点的局部 ID：{value!r}")
    return value


def make_room(prefix, number, *, name, description=None, items=None):
    local_id(number)
    if items is not None and not isinstance(items, dict):
        raise TypeError(f"{prefix}.{number} 的 items 应按物品 ID 保存。")
    fixtures = [
        Item.create(id=f"{prefix}.{number}.{local_id(code)}", **spec) for code, spec in (items or {}).items()
    ]
    return Room(id=number, name=name, description=description, items=fixtures)


def furnish(building, rooms):
    """Apply an interior prefab or the explicit room descriptions of a scenario."""
    if not isinstance(rooms, dict) or not rooms:
        raise ValueError(f"{building.name} 需要预制件或按房间 ID 指定的室内空间。")
    if isinstance(rooms.get("prefab"), str):
        options = rooms.copy()
        key = options.pop("prefab")
        if key not in INTERIOR_PREFABS:
            raise ValueError(f"未知的室内预制件 {key!r}。")
        INTERIOR_PREFABS[key](building).generate_rooms(**options)
        return
    for number, spec in rooms.items():
        building.add_room(make_room(building.id, number, **spec))


def place(
    site, code, blocked, roads, water, *, name, size, rooms, levels=1, description=None, building_type="generic"
):
    if not isinstance(name, str) or not name.strip():
        raise ValueError(f"{site.id}.{code} 需要楼名。")
    if (
        not isinstance(size, (list, tuple))
        or len(size) != 2
        or any(type(v) not in (int, float) or not isfinite(v) or v <= 0 for v in size)
        or type(levels) is not int
        or levels < 1
    ):
        raise ValueError(f"{name} 需要正的宽度、进深和整数层数。")
    w, h = (v / 2 for v in size)
    for x, y in positions(site):
        # Leave space for an entrance, avatar clearance and paths between buildings.
        box = (x - w - 2, y - h - 2, x + w + 2, y + h + 2)
        if fits(site, box, blocked, roads, water):
            break
    else:
        raise ValueError(f"{site.label} 内找不到可放置 {name} 的空地，请调整尺寸或楼栋顺序。")
    key = f"{site.id}.{code}"
    building = Building(
        id=key,
        name=name,
        description=description,
        transform=Transform((round(x, 3), round(y, 3), 0)),
        footprint=[[-w, -h], [w, -h], [w, h], [-w, h]],
        building_profile={
            "building_type": building_type,
            "levels": levels,
            "height": levels * 3.6,
            "inferred_fields": ["building_type", "levels", "height"],
        },
    )
    furnish(building, rooms)
    return building


def place_premises(plans, sites, buildings, roads, surfaces):
    if not isinstance(plans, dict):
        raise TypeError("premises 应按场所 ID 保存。")
    by_id = {site.id: site for site in sites}
    blocked = list(obstacles(buildings, []))
    water = [s for s in surfaces if s.type == "water"]
    for key, plan in plans.items():
        if key not in by_id:
            raise ValueError(f"找不到场所 {key}。")
        if isinstance(plan, dict) and "prefab" in plan:
            options = plan.copy()
            prefab = options.pop("prefab")
            if not isinstance(prefab, str) or prefab not in SITE_PREFABS:
                raise ValueError(f"未知的场所预制件 {prefab!r}。")
            plan = SITE_PREFABS[prefab].site_plan(**options)
        if (
            not isinstance(plan, dict)
            or plan.keys() - {"type", "buildings"}
            or not isinstance(plan.get("buildings"), dict)
            or not plan["buildings"]
        ):
            raise ValueError(f"{key} 需要 buildings，可选 type。")
        site = by_id[key]
        if "type" in plan:
            if not isinstance(plan["type"], str) or not plan["type"].strip():
                raise ValueError(f"{key} 的场所类型不能为空。")
            site.type = plan["type"]
        for code, spec in plan["buildings"].items():
            building = place(site, local_id(code), blocked, roads, water, **spec)
            buildings.append(building)
            blocked.extend(obstacles([building], []))

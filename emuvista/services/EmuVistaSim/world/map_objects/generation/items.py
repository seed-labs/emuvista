import random
from collections.abc import Sequence
from math import atan2, degrees, dist, hypot

from ..assets.item_asset import ItemAsset
from ..models.building import Building
from ..models.item import Item
from ..models.road import Road
from ..models.transform import Rotation, Transform


def _distance_to_outline(x, y, outline):
    """XY distance to a filled polygon (or a single anchor on legacy maps)."""
    inside = False
    distance = float("inf")
    ax, ay = outline[-1]
    for bx, by in outline:
        dx, dy = bx - ax, by - ay
        squared = dx * dx + dy * dy
        t = min(1, max(0, ((x - ax) * dx + (y - ay) * dy) / squared)) if squared else 0
        distance = min(distance, hypot(x - ax - t * dx, y - ay - t * dy))
        if (ay > y) != (by > y) and x < ax + (y - ay) * dx / dy:
            inside = not inside
        ax, ay = bx, by
    return 0 if inside else distance


def place_items(
    item_type: type[Item],
    roads: list[Road],
    buildings: list[Building],
    assets: list[ItemAsset],
    *,
    existing: Sequence[Item],
    seed: int | None,
) -> list[Item]:
    rng = random.Random(seed)
    segments = []
    outlines = [b.outline_xy() or [b.transform.base_center[:2]] for b in buildings]
    for road in roads:
        x, y, _ = road.start
        ex, ey, _ = road.end
        length = hypot(ex - x, ey - y)
        if not length:
            continue
        ux, uy = (ex - x) / length, (ey - y) / length
        nx, ny = -uy * road.width / 2, ux * road.width / 2
        outlines.append([(x + nx, y + ny), (ex + nx, ey + ny), (ex - nx, ey - ny), (x - nx, y - ny)])
        segments.append((road, length, ux, uy))
    if not segments:
        return []

    occupied = [(item.transform.base_center[:2], 1.0) for item in existing]
    used_ids = {obj.id for group in (roads, buildings, existing) for obj in group}
    pending = [asset for asset in assets for _ in range(asset.count)]
    rng.shuffle(pending)
    items = []
    number = 1
    for asset in pending:
        for _ in range(64):  # Keep crowded maps bounded when a type cannot fit.
            road, length, ux, uy = rng.choice(segments)
            if length < 2 * asset.radius:
                continue
            along = rng.uniform(asset.radius, length - asset.radius)
            side = rng.choice((-1, 1))
            offset = side * (road.width / 2 + asset.radius + rng.uniform(0.2, 2))
            x = road.start[0] + ux * along - uy * offset
            y = road.start[1] + uy * along + ux * offset
            if any(_distance_to_outline(x, y, poly) < asset.radius for poly in outlines):
                continue
            if any(dist((x, y), center) < asset.radius + radius for center, radius in occupied):
                continue
            z = road.start[2] + along / length * (road.end[2] - road.start[2])
            facing = degrees(atan2(-side * ux, side * uy))
            pose = Transform((x, y, z), Rotation(yaw=facing))
            while f"item_{number}" in used_ids:
                number += 1
            item_id = f"item_{number}"
            if item_type is Item:
                item = asset.create(id=item_id, transform=pose)
            else:
                item = item_type(item_id, asset.name, pose, asset.asset_path, asset.description,
                                 pickable=asset.pickable, seats=asset.seats, type=asset.type)
            items.append(item)
            number += 1
            occupied.append(((x, y), asset.radius))
            break
    return items

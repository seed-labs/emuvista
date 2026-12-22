import random
from collections import Counter
from dataclasses import dataclass
from math import atan2, degrees, hypot, isfinite

from ..assets.building_asset import BuildingAsset
from ..models.building import Building
from ..models.identifiers import available_id
from ..models.road import Road
from ..models.transform import Rotation, Transform


class BuildingCapacityError(ValueError):
    """The current street layout could not accommodate all required buildings."""


@dataclass(frozen=True)
class _Footprint:
    """Rectangle in the XY plane with a unit axis (ux, uy) along its length."""

    x: float
    y: float
    ux: float
    uy: float
    half_length: float
    half_width: float

    def projected_radius(self, ax: float, ay: float) -> float:
        return self.half_length * abs(self.ux * ax + self.uy * ay) + self.half_width * abs(
            -self.uy * ax + self.ux * ay
        )

    def conflicts(self, other: "_Footprint", clearance: float) -> bool:
        # A separating axis with sufficient clearance permits this placement.
        dx, dy = other.x - self.x, other.y - self.y
        for ax, ay in ((self.ux, self.uy), (-self.uy, self.ux), (other.ux, other.uy), (-other.uy, other.ux)):
            separation = abs(dx * ax + dy * ay)
            required = self.projected_radius(ax, ay) + other.projected_radius(ax, ay) + clearance
            if separation + 1e-9 >= required:
                return False
        return True

    @classmethod
    def from_road(cls, road: Road) -> "_Footprint":
        dx, dy = road.end[0] - road.start[0], road.end[1] - road.start[1]
        length = hypot(dx, dy)
        if not isfinite(length) or length == 0 or not isfinite(road.width) or road.width <= 0:
            raise ValueError(f"道路 {road.id} 需要有效的水平长度和路宽。")
        x, y, _ = road.midpoint
        return cls(x, y, dx / length, dy / length, length / 2, road.width / 2)


def place_buildings(
    building_type: type[Building],
    roads: list[Road],
    assets: list[BuildingAsset],
    *,
    setback: float,
    gap: float,
    junction_margin: float,
    seed: int | None,
    interior_seed: int | None,
) -> list[Building]:
    if not all(isfinite(v) and v >= 0 for v in (setback, gap, junction_margin)):
        raise ValueError("建筑退距、楼间距和路口预留距离必须是非负的有限数值。")
    if not assets:
        return []
    rng = random.Random(seed)
    # A change in furniture must not consume the street layout's random stream.
    interior_rng = random.Random(seed if interior_seed is None else interior_seed)
    surfaces = [_Footprint.from_road(road) for road in roads]
    occupied = []
    buildings = []
    placed_counts = Counter()
    used_ids = {road.id for road in roads}
    number = 1
    frontages = [(road, surface, side) for road, surface in zip(roads, surfaces) for side in (-1, 1)]

    def place(asset, road, surface, side, cursor):
        nonlocal number
        length = surface.half_length * 2
        nx, ny = -side * surface.uy, side * surface.ux
        facing = degrees(atan2(-ny, -nx))
        along = cursor + asset.width / 2
        offset = surface.half_width + setback + asset.depth / 2
        x = road.start[0] + surface.ux * along + nx * offset
        y = road.start[1] + surface.uy * along + ny * offset
        footprint = _Footprint(x, y, surface.ux, surface.uy, asset.width / 2, asset.depth / 2)
        if any(footprint.conflicts(r, setback) for r in surfaces):
            return False
        if any(footprint.conflicts(b, gap) for b in occupied):
            return False
        z = road.start[2] + (road.end[2] - road.start[2]) * along / length
        transform = Transform((x, y, z), Rotation(yaw=(facing - asset.front_yaw) % 360))
        if asset.id_prefix:
            building_id = available_id(asset.id_prefix, used_ids)
        else:
            while f"building_{number}" in used_ids:
                number += 1
            building_id = f"building_{number}"
            number += 1
        used_ids.add(building_id)
        rooms = asset.place_rooms(transform, interior_rng)
        # Place the doorway standing point outside the facade so a UE
        # character capsule can spawn with its feet on the pavement.
        door_offset = asset.depth / 2 + min(0.6, setback / 2)
        buildings.append(
            building_type(
                building_id,
                asset.name,
                transform,
                asset_path=asset.asset_path,
                description=asset.description,
                footprint=asset.footprint(),
                rooms=rooms,
                owner=asset.owner,
                entrance=(x - nx * door_offset, y - ny * door_offset, z) if rooms else None,
            )
        )
        occupied.append(footprint)
        placed_counts[asset] += 1
        return True

    # Reserve mandatory buildings first, with a seeded choice of street and side.
    # Use the same footprint checks for reserved and optional buildings.
    required = [a for a in assets if a.minimum]
    rng.shuffle(required)
    required.sort(key=lambda a: a.width * a.depth, reverse=True)
    for asset in required:
        choices = [(road, surface, side, junction_margin) for road, surface, side in frontages]
        while choices and placed_counts[asset] < asset.minimum:
            index = rng.randrange(len(choices))
            road, surface, side, cursor = choices.pop(index)
            while cursor + asset.width <= 2 * surface.half_length - junction_margin:
                if place(asset, road, surface, side, cursor):
                    choices.append((road, surface, side, cursor + asset.width + gap))
                    break
                cursor += asset.width / 2
        if placed_counts[asset] < asset.minimum:
            raise BuildingCapacityError(
                f"{asset.name} 至少需要 {asset.minimum} 栋，当前布局只能放置 {placed_counts[asset]} 栋。"
            )

    for road, surface, side in frontages:
        cursor = junction_margin
        while True:
            candidates = [
                asset
                for asset in assets
                if cursor + asset.width <= 2 * surface.half_length - junction_margin
                and (asset.maximum is None or placed_counts[asset] < asset.maximum)
            ]
            if not candidates:
                break
            rng.shuffle(candidates)
            for asset in candidates:
                if place(asset, road, surface, side, cursor):
                    cursor += asset.width + gap
                    break
            else:
                cursor += min(asset.width for asset in candidates) / 2
    return buildings

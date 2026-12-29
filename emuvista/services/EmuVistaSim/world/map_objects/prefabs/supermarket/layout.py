"""Arrange standard supermarket fixtures in the sales floor's local coordinates."""

import random
from dataclasses import replace

from ...places.room import Room, SpatialRoom


def _arrange(rooms: tuple[Room, ...], positions: dict[str, tuple[float, float]]) -> tuple[Room, ...]:
    floor = next((room for room in rooms if room.id == "sales_floor"), None)
    if not isinstance(floor, SpatialRoom):
        raise TypeError("超市布局需要 sales_floor 空间房间。")
    for item in list(floor.items):
        if item.id in positions:
            pose = item.transform
            center = (*positions[item.id], pose.base_center[2])
            item.transform = replace(pose, base_center=center)
        elif item.id in {"fridge_2", "shelf_2", "stock_2"}:
            floor.remove_item(item.id)
    return rooms


def compact(rooms: tuple[Room, ...], rng: random.Random) -> tuple[Room, ...]:
    """Keep a single fridge and one stocked shelf at their standard positions."""
    return _arrange(rooms, {})


def randomize(rooms: tuple[Room, ...], rng: random.Random) -> tuple[Room, ...]:
    # Separate zones leave the central aisle and doorway clear. Mesh widths are at most 2.05 m.
    produce = (rng.choice([-4.75, -3.5, -2.25]), rng.choice([2.5, 3.3]))
    back = rng.sample([-4.55, -1.95, 1.95, 4.55], rng.randint(2, 3))
    positions = {"produce": produce, "bread": (back.pop(), -4.05)}
    for i, x in enumerate(back, 1):
        positions[f"fridge_{i}"] = (x, -4.05)
    for i, side in enumerate(rng.sample([-1, 1], rng.randint(1, 2)), 1):
        x = side * rng.choice([2.2, 3.35, 4.55])
        y = rng.choice([-0.95, -0.35, 0.25])
        positions[f"shelf_{i}"] = (x, y)
        positions[f"stock_{i}"] = (x, y + 0.34)
    return _arrange(rooms, positions)

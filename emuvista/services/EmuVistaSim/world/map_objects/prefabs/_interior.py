"""Shared placement helpers for virtual rooms in building prefabs."""

from ..assets import BuildingAsset, Layout, read_object
from ..places.building import Building


class InteriorPrefab:
    def __init__(self, building: Building):
        self.building = building

    @staticmethod
    def _asset(template: dict, *, layout: str | Layout | None = None, **overrides) -> BuildingAsset:
        if layout == "standard":
            layout = None
        if layout is not None and not callable(layout):
            raise ValueError(f"不支持的室内布局：{layout!r}")
        return BuildingAsset.from_dict(template, layout=layout, **overrides)

    def _install(self, asset: BuildingAsset):
        """Keep the existing exterior and give fixtures stable world IDs before binding."""
        existing = {r.id for r in self.building.rooms}
        for room in asset.rooms:
            if room.id in existing:
                raise ValueError(f"{self.building.name} 已有房间 {room.id!r}。")
        for template in asset.rooms:
            room = template.clone()
            for item in room.items:
                item.id = f"{self.building.id}.{room.id}.{item.id}"
            self.building.add_room(room)


def dining_template(path, tables, seats):
    """Read fresh fixture records and expand the public dining hall's table count."""
    template = read_object(path)
    default_tables = template.pop("tables")
    default_seats = template.pop("seats")
    items = table_items(default_tables if tables is None else tables, default_seats if seats is None else seats)
    return template, {r["id"]: r for r in template["rooms"]}, items


def table_items(count, seats):
    """Each numbered table has one seating object with shared capacity."""
    if type(count) is not int or count < 1 or type(seats) is not int or seats < 1:
        raise ValueError("餐桌数和每桌座位数应为正整数。")
    items = []
    for n in range(1, count + 1):
        items.append({"id": f"table_{n}", "name": f"{n}号餐桌", "type": "table"})
        items.append({"id": f"seat_{n}", "name": f"{n}号桌座位", "type": "chair", "seats": seats})
    return items

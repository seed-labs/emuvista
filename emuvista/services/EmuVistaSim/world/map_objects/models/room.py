from copy import copy, deepcopy
from dataclasses import dataclass, field, replace
from math import isfinite
from typing import TYPE_CHECKING

from .identifiers import assign_ids, available_id, bind_items, name_id
from .item import Item
from .items.cash_register import CashRegister, Listing
from .transform import Transform, Vector3

if TYPE_CHECKING:
    from ..assets.item_asset import ItemAsset


@dataclass
class Room:
    """A named interior space. Its ID is local to the owning building."""

    id: str = ""
    name: str = ""
    description: str | None = None

    items: list[Item] = field(default_factory=list)
    owner: str | None = None

    kind: str = field(default="virtual", init=False)

    _building = None
    _item_ids = None

    @classmethod
    def from_dict(cls, record: dict) -> "Room":
        fields = record.copy()
        kind = fields.pop("kind", cls.kind)
        records = fields.get("items", ())
        items = [Item.from_dict(item) for item in records if item.get("price_minor") is None]
        # Older maps stored products alongside fixtures. Import only their catalog data.
        if len(items) != len(records):
            register = next((item for item in items if isinstance(item, CashRegister)), None)
            if register is None:
                raise ValueError("旧地图的商品需要同一房间内的收银台。")
            offers = set()
            for row in records:
                if row.get("price_minor") is None:
                    continue
                code = row.get("code") or row["id"].rsplit(".", 1)[-1]
                listing = Listing(row["name"], row["price_minor"], row.get("stock"), row.get("type"),
                                  row.get("description"), row.get("asset_path"))
                register.catalog[code] = listing
                offers.add(listing.offer(code))
            for fixture in items:
                if fixture.description:
                    parts = fixture.description.split("、")
                    fixture.description = "、".join(part for part in parts if part not in offers) or None
        fields["items"] = items
        if kind == cls.kind:
            return cls(**fields)
        if cls is Room and kind == "spatial":
            return SpatialRoom(**fields)
        raise ValueError(f"未知的房间类型：{kind}")

    def __post_init__(self):
        self._auto_base = None if self.id else name_id(self.name, "room")
        self.id = self.id or self._auto_base
        assign_ids(self.items, set(), strict=self.kind == "spatial")
        for item in self.items:
            item._room = self
        if not self.id or any(c.isspace() for c in self.id) or not self.name.strip():
            raise ValueError("房间需要有效的 ID 和名称。")

    def get_item(self, item_id: str) -> Item:
        for item in self.items:
            if item.id == item_id:
                return item
        for item in self.items:
            if item.local_code == item_id:
                return item
        raise KeyError(f"{self.name} 没有物品 {item_id!r}。")

    def get_items(self, *, type: str | None = None, owner: str | None = None) -> list[Item]:
        return [
            item
            for item in self.items
            if (type is None or item.category == type)
            and (owner is None or (item.owner if item.owner != "public" else self.default_owner) == owner)
        ]

    @property
    def default_owner(self):
        return self.owner or (self._building.owner if self._building else "public")

    def add_item(self, item: "Item | ItemAsset") -> Item:
        if not isinstance(item, Item):
            item = item.create()
        if item._room is not None:
            raise ValueError("物品已属于其他房间，请创建新实例。")
        self._validate_item(item)
        if self._item_ids is not None:
            bind_items([item], self._item_ids)
        elif item._item_ids is None:
            item.id = available_id(item.id, {other.id for other in self.items})
        elif any(other.id == item.id for other in self.items):
            raise ValueError(f"物品 {item.id!r} 已存在。")
        if item.owner == "public":
            item.owner = self.default_owner
        item._room = self
        self.items.append(item)
        return item

    def _validate_item(self, item: Item):
        if not item.id or any(c.isspace() for c in item.id):
            raise ValueError("物品需要有效的 ID。")

    def remove_item(self, item_id: str) -> Item:
        item = self.get_item(item_id)
        self.items.remove(item)
        item._room = None
        return item

    def _copy_items(self, *, placed=False) -> list[Item]:
        copies = []
        for item in self.items:
            obj = copy(item)
            obj._item_ids = None
            if placed and not item._auto_base:
                obj.code = item.local_code
            if isinstance(item, CashRegister):
                obj.catalog = deepcopy(item.catalog)
            copies.append(obj)
        return copies

    def clone(self) -> "Room":
        """Keep local coordinates when preparing a layout for a new building."""
        return replace(self, items=self._copy_items())

    def placed(self, building: Transform) -> "Room":
        """Keep template codes independent of the instance's map-wide identity."""
        return replace(self, items=self._copy_items(placed=True))


@dataclass(kw_only=True)
class SpatialRoom(Room):
    """An axis-aligned volume, local in an asset and world-space in a placed building."""

    bounds_min: Vector3
    bounds_max: Vector3
    entry_point: Vector3
    kind: str = field(default="spatial", init=False)

    def __post_init__(self):
        super().__post_init__()
        for key in ("bounds_min", "bounds_max", "entry_point"):
            point = getattr(self, key)
            if (
                not isinstance(point, (list, tuple))
                or len(point) != 3
                or not all(type(v) in (float, int) and isfinite(v) for v in point)
            ):
                raise ValueError(f"{self.id} 的 {key} 需要三个有限坐标。")
            setattr(self, key, tuple(point))
        if not all(lo < hi for lo, hi in zip(self.bounds_min, self.bounds_max)):
            raise ValueError(f"{self.id} 的空间范围无效。")
        if not self.contains(self.entry_point):
            raise ValueError(f"{self.id} 的进门落点必须在房间范围内。")
        for item in self.items:
            self._validate_item(item)

    def _validate_item(self, item):
        super()._validate_item(item)
        if item.transform is None or not self.contains(item.transform.base_center):
            raise ValueError(f"{self.id} 的室内物品需要位于房间范围内。")

    def placed(self, building: Transform) -> "SpatialRoom":
        """Convert a local template to the world-space coordinates consumed by the server."""
        yaw = building.rotation.yaw
        if yaw % 90 or building.rotation.pitch or building.rotation.roll or building.scale != (1, 1, 1):
            raise ValueError("轴对齐空间房间仅支持原始尺寸和 90 度的整数倍平面旋转。")
        turns = int(yaw / 90) % 4

        def point(local: Vector3) -> Vector3:
            x, y, z = local
            for _ in range(turns):
                x, y = -y, x
            bx, by, bz = building.base_center
            return bx + x, by + y, bz + z

        a, b = point(self.bounds_min), point(self.bounds_max)
        items = self._copy_items(placed=True)
        for item in items:
            pose = item.transform
            rotation = replace(pose.rotation, yaw=(pose.rotation.yaw + yaw) % 360)
            item.transform = replace(pose, base_center=point(pose.base_center), rotation=rotation)
        return replace(
            self,
            bounds_min=tuple(map(min, a, b)),
            bounds_max=tuple(map(max, a, b)),
            entry_point=point(self.entry_point),
            items=items,
        )

    def contains(self, position: Vector3) -> bool:
        return all(lo <= v < hi for lo, v, hi in zip(self.bounds_min, position, self.bounds_max))

from collections.abc import Sequence
from copy import copy
from dataclasses import dataclass
from typing import TYPE_CHECKING

from .actions import ActionResult, ItemActions
from .identifiers import available_id, name_id
from .places.road import Road
from .transform import Transform

if TYPE_CHECKING:
    from ..world_map import WorldMap
    from .assets import ItemAsset
    from .places.building import Building
    from .players.player import Player
    from .prefabs.items import Listing


def item_category(item_id: str, explicit_type: str | None) -> str:
    code = item_id.rsplit(".", 1)[-1]
    stem, _, number = code.rpartition("_")
    return explicit_type or (stem if number.isdigit() else code)


def validate_seats(seats: int):
    if type(seats) is not int or seats < 0:
        raise ValueError("座位数必须是非负整数。")


@dataclass
class Item(ItemActions):
    """A placed item with an optional reference to a UE asset."""

    id: str = ""
    name: str = ""
    transform: Transform | None = None
    asset_path: str | None = None
    description: str | None = None
    pickable: bool = False
    seats: int = 0
    owner: str = "public"
    type: str | None = None
    code: str | None = None  # Optional preset slot or store-local purchase code.

    # Authoring links are never loaded from map records.
    _room = None
    _item_ids = None

    @classmethod
    def create(cls, **fields) -> "Item":
        """Resolve the item type for placement templates and saved items."""
        if cls is Item and fields.get("type") == "workstation":
            from .prefabs.office import Workstation

            return Workstation(**fields)
        if cls is Item and fields.get("type") == "podium":
            from .prefabs.classroom import Podium

            return Podium(**fields)
        if cls is Item and fields.get("type") == "bed":
            from .prefabs.items import Bed

            return Bed(**fields)
        if cls is Item and fields.get("type") == "food":
            from .prefabs.items import Food

            return Food(**fields)
        if (
            cls is Item
            and item_category(fields.get("code") or fields.get("id") or "", fields.get("type")) == "checkout"
        ):
            from .prefabs.items import CashRegister

            return CashRegister(**fields)
        if cls is Item and (fields.get("type") in ("chair", "bench") or fields.get("seats")):
            from .prefabs.items import Chair

            # Preserve the category of legacy seating (e.g. a sofa with no explicit type).
            fields.setdefault("type", None)
            return Chair(**fields)
        return cls(**fields)

    @classmethod
    def from_dict(cls, record: dict) -> "Item":
        fields = record.copy()
        fields.pop("size", None)
        fields.pop("kind", None)  # Legacy item category.
        transform = Transform.pop_from(fields)
        return cls.create(**fields, transform=transform)

    def clone(self) -> "Item":
        """Copy a fixture for a new room, retaining its registered action handlers."""
        obj = copy(self)
        obj._room = None
        obj._item_ids = None
        return obj

    @property
    def local_code(self) -> str:
        return self.code or self.id.rsplit(".", 1)[-1]

    @property
    def category(self) -> str:
        return item_category(self.local_code, self.type)

    def add_item(self, asset: "ItemAsset | None" = None, *, price, count: int | None = None, **overrides) -> "Listing":
        """Support existing display-based scripts by registering catalog data only."""
        if self._room is None:
            raise ValueError("请先将陈列架放入房间。")
        register = self._room.get_item("checkout")
        details = {k: getattr(asset, k) for k in ("name", "type", "description", "asset_path")} if asset else {}
        details.update(overrides)
        code = details.pop("id", asset.id if asset else None)
        if not code:
            code = name_id(details.get("name", ""), "product")
        return register.add_product(available_id(code, register.catalog), price=price, stock=count, **details)

    def __post_init__(self):
        self._auto_base = None
        if not self.id:
            self.id = name_id(self.name, "item")
            if item_category(self.id, None) == "checkout" and not self.type:
                self.id = "item_" + self.id
            self._auto_base = self.id
        if not self.name.strip() or any(c.isspace() for c in self.id):
            raise ValueError("物品需要有效的 ID 和名称。")
        validate_seats(self.seats)
        if self.seats:
            # Also support legacy Python maps that construct Item(name=..., seats=N) directly.
            from .prefabs.items import Chair

            Chair.register(self)
        if type(self.pickable) is not bool:
            raise ValueError("pickable 必须是布尔值。")

    def pickup_obstacle(self, world: "WorldMap") -> ActionResult | None:
        if not self.pickable:
            return ActionResult("denied", f"{self.name}是固定物品，无法拾取。")
        if world.occupants(self):
            return ActionResult("denied", f"{self.name}有人在坐，无法拾取。")
        return None

    def pickup(self, player: "Player", world: "WorldMap") -> ActionResult:
        if self.type == "personal" and self.owner not in ("public", player.name):
            return ActionResult("denied", f"{self.name}是{self.owner}的私人物品。")
        obstacle = self.pickup_obstacle(world)
        if obstacle:
            return obstacle
        room = player.current_room(world)
        source = room.items if room else world.items
        source.remove(self)
        self._room = None
        player.inventory.append(self)
        return ActionResult("completed", f"已拾取 {self.name}。")

    def inventory_label(self, target=None) -> str:
        return target or self.name

    def label(self, world: "WorldMap", target=None) -> str:
        label = f"{target or self.name}（{'可拾取' if self.pickable else '固定'}）"
        if self.seats:
            names = world.occupants(self)
            label += f" 可坐，空位 {self.seats - len(names)}/{self.seats}"
            if names:
                label += "，在座：" + "、".join(names)
        return label + self.action_help(target)

    def inspect(self, player: "Player", world: "WorldMap", target=None) -> str:
        text = f"{target or self.name}：{self.description or '暂无描述。'}"
        if self.owner != "public":
            text += f"\n所有者：{self.owner}"
        if self.seats:
            if any(obj is self for obj in player.inventory):
                return text
            return text + f"\n{self.label(world, target)}。起身：stand。"
        return text + self.action_help(target)

    @classmethod
    def generate_items(
        cls,
        roads: list[Road],
        buildings: list["Building"],
        assets: list["ItemAsset"],
        *,
        existing: Sequence["Item"] = (),
        seed: int | None = None,
    ) -> list["Item"]:
        """Place new items along street edges, reserving space around existing anchors."""
        from .generation.items import place_items

        return place_items(cls, roads, buildings, assets, existing=existing, seed=seed)

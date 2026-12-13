from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from typing import TYPE_CHECKING

from .action import ActionResult, ItemActions
from .identifiers import available_id, name_id
from .road import Road
from .transform import Transform

if TYPE_CHECKING:
    from ...world_map import WorldMap
    from ..assets.item_asset import ItemAsset
    from .building import Building
    from .player import Player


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
    price_minor: int | None = None
    stock: int | None = None
    type: str | None = None
    code: str | None = None  # Optional preset slot or store-local purchase code.

    # Authoring links are never loaded from map records.
    _room = None
    _display_id = None
    _item_ids = None

    @classmethod
    def create(cls, **fields) -> "Item":
        """Resolve the item type for both catalog instances and saved items."""
        # A priced listing is merchandise even if its local ID is checkout.
        if (
            cls is Item
            and fields.get("price_minor") is None
            and item_category(fields.get("code") or fields.get("id") or "", fields.get("type")) == "checkout"
        ):
            from .items.cash_register import CashRegister

            return CashRegister(**fields)
        return cls(**fields)

    @classmethod
    def from_dict(cls, record: dict) -> "Item":
        fields = record.copy()
        fields.pop("size", None)
        fields.pop("kind", None)  # Legacy item category.
        transform = Transform.pop_from(fields)
        return cls.create(**fields, transform=transform)

    @property
    def local_code(self) -> str:
        return self.code or self.id.rsplit(".", 1)[-1]

    @property
    def category(self) -> str:
        return item_category(self.local_code, self.type)

    def add_item(self, asset: "ItemAsset | None" = None, *, price, count: int | None = None, **overrides) -> "Item":
        """List a product from a template or an inline id and name at this display."""
        room = self._room
        if room is None or self.price_minor is not None:
            raise ValueError("请先将陈列架放入房间。")
        try:
            cents = Decimal(str(price)) * 100
        except InvalidOperation as exc:
            raise ValueError("请输入美元价格。") from exc
        if not cents.is_finite() or not 1 <= cents <= 100_000_000 or cents != int(cents):
            raise ValueError("价格需要精确到美分且在支付限额内。")
        owner = self.owner if self.owner != "public" else room.default_owner
        code = overrides.pop("id", asset.id if asset is not None else None)
        if not code:
            code = name_id(overrides.get("name") or (asset.name if asset else ""), "product")
        taken = {key for item in room.items for key in (item.id, item.local_code)}
        code = available_id(code, taken)
        create = asset.create if asset is not None else Item.create
        product = create(
            id=code, code=code,
            owner=overrides.pop("owner", owner),
            transform=self.transform,
            price_minor=int(cents),
            stock=count,
            pickable=False,
            **overrides,
        )
        product._display_id = self.local_code
        room.add_item(product)
        return product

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
        if self.stock is not None and (type(self.stock) is not int or self.stock < 0 or self.price_minor is None):
            raise ValueError("库存必须为非负整数，且只能用于标价商品。")
        if type(self.pickable) is not bool:
            raise ValueError("pickable 必须是布尔值。")
        if self.price_minor is not None:
            if type(self.price_minor) is not int or not 1 <= self.price_minor <= 100_000_000:
                raise ValueError("商品价格必须为正整数美分且不超过支付限额。")
            if self.pickable or self.seats or self.owner == "public":
                raise ValueError("商品必须指定店主，不能同时设为可拾取物品或座位。")

    @property
    def offer(self) -> str:
        stock = "" if self.stock is None else f"（库存 {self.stock}）"
        return f"{self.name} USD {self.price_minor / 100:.2f}{stock} · buy {self.local_code}"

    def matches(self, code: str) -> bool:
        return self.id == code or (
            (self.price_minor is not None or bool(self._actions)) and self.local_code == code
        )

    def pickup_obstacle(self, world: "WorldMap") -> ActionResult | None:
        if self.price_minor is not None:
            return ActionResult("denied", f"请先购买。{self.offer}")
        if not self.pickable:
            return ActionResult("denied", f"{self.name}是固定物品，无法拾取。")
        if world.occupants(self):
            return ActionResult("denied", f"{self.name}有人在坐，无法拾取。")
        return None

    def pickup(self, player: "Player", world: "WorldMap") -> ActionResult:
        obstacle = self.pickup_obstacle(world)
        if obstacle:
            return obstacle
        room = player.current_room(world)
        source = room.items if room else world.items
        source.remove(self)
        self._room = None
        player.inventory.append(self)
        return ActionResult("completed", f"已拾取 {self.name}（{self.id}）。")

    def seat_obstacle(self, player: "Player", world: "WorldMap") -> ActionResult | None:
        if not self.seats:
            return ActionResult("denied", f"{self.name}无法坐下。")
        if world.seat_for(player) is self:
            return ActionResult("unchanged", f"你已经坐在{self.name}上。")
        if len(world.occupants(self)) >= self.seats:
            return ActionResult("denied", f"{self.name}的座位已满。")
        return None

    def sit(self, player: "Player", world: "WorldMap") -> ActionResult:
        obstacle = self.seat_obstacle(player, world)
        if obstacle:
            return obstacle
        if not world.try_take_seat(player, self):
            return ActionResult("denied", f"{self.name}的座位已满。")
        return ActionResult("completed", f"你在{self.name}上坐下了。可用 stand 起身。")

    def label(self, world: "WorldMap") -> str:
        if self.price_minor is not None:
            return f"{self.offer}（{self.id}，店主 {self.owner}）" + self.action_help()
        label = f"{self.name}（{self.id}，{'可拾取' if self.pickable else '固定'}）"
        if self.seats:
            names = world.occupants(self)
            label += f" 可坐，空位 {self.seats - len(names)}/{self.seats}"
            if names:
                label += "，在座：" + "、".join(names)
        return label + self.action_help()

    def inspect(self, player: "Player", world: "WorldMap") -> str:
        text = f"{self.name}：{self.description or '暂无描述。'}"
        if self.owner != "public":
            text += f"\n所有者：{self.owner}"
        if self.price_minor is not None:
            text += f"\n{self.offer}"
        if self.seats and not any(obj is self for obj in player.inventory):
            text += f"\n{self.label(world)}。坐下：sit {self.id}；起身：stand。"
        return text + self.action_help()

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
        from ..generation.items import place_items

        return place_items(cls, roads, buildings, assets, existing=existing, seed=seed)

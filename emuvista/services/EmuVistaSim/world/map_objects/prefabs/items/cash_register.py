"""Quote catalog entries and instantiate each purchased unit only on delivery."""

from copy import deepcopy
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from uuid import uuid4

from ...identifiers import bind_items, display_names, name_id
from ...item import Item
from .food import DEFAULT_SATIETY_HOURS, validate_satiety


@dataclass
class Listing:
    """Catalog data only. A listing has no world identity or interactions."""

    name: str
    price_minor: int
    stock: int | None = None
    type: str | None = None
    description: str | None = None
    asset_path: str | None = None
    satiety_hours: float | None = None

    def __post_init__(self):
        if not self.name.strip() or type(self.price_minor) is not int or not 1 <= self.price_minor <= 100_000_000:
            raise ValueError("商品需要名称和支付限额内的正整数美分价格。")
        if self.stock is not None and (type(self.stock) is not int or self.stock < 0):
            raise ValueError("库存必须为非负整数。")
        if self.type == "food":
            if self.satiety_hours is None:
                self.satiety_hours = DEFAULT_SATIETY_HOURS
            validate_satiety(self.satiety_hours)
        elif self.satiety_hours is not None:
            raise ValueError("只有食物可以设置饱食时长。")

    def offer(self, label):
        stock = "" if self.stock is None else f"（库存 {self.stock}）"
        food = f" · 饱食 {self.satiety_hours:g} 小时" if self.type == "food" else ""
        return f"{self.name} USD {self.price_minor / 100:.2f}{stock}{food} · buy {label}"


@dataclass
class Purchase:
    register: "CashRegister"
    code: str
    transfer_id: str

    def deliver(self, player, *, reduce_stock=True):
        listing = self.register.catalog[self.code]
        food = {"code": self.code, "satiety_hours": listing.satiety_hours} if listing.type == "food" else {}
        unit = Item.create(id=f"item_{self.transfer_id}", name=listing.name, type=listing.type,
                           description=listing.description, asset_path=listing.asset_path,
                           owner=player.name, pickable=True, **food)
        if self.register._item_ids is not None:
            bind_items([unit], self.register._item_ids)
        if reduce_stock and listing.stock is not None:
            listing.stock -= 1
        player.inventory.append(unit)
        return {
            "action_status": "completed", "item_id": unit.id, "owner": unit.owner,
            "transfer_id": self.transfer_id, "amountMinor": listing.price_minor,
            "result": f"已向 {self.register.owner} 支付 USD {listing.price_minor / 100:.2f}，{unit.name}已放入背包。",
        }


@dataclass
class CashRegister(Item):
    """The register quotes a single product. Only the buyer's tool can pay for it."""

    catalog: dict[str, Listing] = field(default_factory=dict)
    payment_enabled = False

    def __post_init__(self):
        super().__post_init__()
        if self.category != "checkout":
            self.type = "checkout"
        self.catalog = {code: Listing(**entry) if isinstance(entry, dict) else entry
                        for code, entry in self.catalog.items()}

    def clone(self) -> "CashRegister":
        """Each placed store has its own stock and prices."""
        obj = super().clone()
        obj.catalog = deepcopy(self.catalog)
        return obj

    def add_product(self, code, name, *, price, stock=None, **details) -> Listing:
        code = code if code is not None else name_id(name, "product")
        if not code or "." in code or any(c.isspace() for c in code) or code in self.catalog:
            raise ValueError(f"商品码无效或重复：{code!r}")
        try:
            cents = Decimal(str(price)) * 100
        except InvalidOperation as exc:
            raise ValueError("请输入美元价格。") from exc
        if not cents.is_finite() or not 1 <= cents <= 100_000_000 or cents != int(cents):
            raise ValueError("价格需要精确到美分且在支付限额内。")
        listing = Listing(name, int(cents), stock, **details)
        self.catalog[code] = listing
        return listing

    def shop_item(self, code):
        """Scope each local product code to its register."""
        return f"{self.id}.{code}"

    @classmethod
    def in_room(cls, room):
        """All named registers in a room must pay the same merchant."""
        registers = [item for item in room.items if isinstance(item, cls)]
        owners = {r.owner for r in registers if r.owner and r.owner != "public"}
        if len(owners) > 1:
            location = f"{room._building.name}的{room.name}" if room._building else room.name
            raise ValueError(f"{location}的收银台只能有一位店主，当前有{'、'.join(sorted(owners))}。")
        return registers

    @staticmethod
    def shop_store(name, registers):
        return {"name": name, "listings": [
            {"item": register.shop_item(code), "title": entry.name,
             "description": entry.description or "", "priceMinor": entry.price_minor, "stock": entry.stock}
            for register in registers for code, entry in register.catalog.items()
        ]}

    @staticmethod
    def product_names(registers):
        """Use the same room-wide labels for displayed offers and buy commands."""
        products = [(register, code) for register in registers for code in register.catalog]
        names = display_names(register.catalog[code] for register, code in products)
        return dict(zip(names, products))

    def action_commands(self, target=None) -> list[str]:
        commands = super().action_commands(target)
        if self.payment_enabled:
            commands.append("buy 商品名")
        return commands

    def action_help(self, target=None) -> str:
        text = super().action_help(target)
        if self.catalog:
            registers = self.in_room(self._room) if self._room else [self]
            products = self.product_names(r for r in registers if r.payment_enabled == self.payment_enabled)
            text += "\n在售商品：" + "、".join(
                self.catalog[code].offer(name) for name, (register, code) in products.items() if register is self
            )
        return text

    def buy(self, game, identity, code, balance):
        # The game holds its lock only for the quote, never during a wallet call.
        player = game.players[identity]
        room = player.current_room(game.world)

        def denied(reason):
            return {"action_status": "denied", "result": reason, **game.player_state(player)}

        if not room or not player.can_reach(self, room):
            return denied("尚未到达收银台，未购买。")
        listing = self.catalog.get(code)
        if listing is None:
            return denied("当前房间没有该商品。用 status 查看商品和价格。")
        payer = game.wallets.get(identity)
        payee = game.sellers.get(self.owner)
        if not payer or not payee:
            return denied("买家或店主没有绑定钱包。")
        if payer == payee:
            return denied("不能购买自己出售的商品。")
        if not game.shop and listing.price_minor > 10000:
            return denied("单件价格超过钱包转账上限 USD 100。")

        # Reservations and Shop callbacks share a store-specific product key.
        product = self.shop_item(code)
        key = identity, product
        purchase = game.pending.get(key)
        retry = purchase is not None
        if game.shop and (product not in game.shop_products or (not retry and listing.stock == 0)):
            return denied("商品已售罄。")
        if not retry:
            if balance is None or balance < listing.price_minor:
                return denied("钱包余额不足，未购买。")
            if listing.stock is not None and not game.shop:
                reserved = sum(p.register is self and p.code == code for p in game.pending.values())
                if reserved >= listing.stock:
                    return denied("商品已售罄。" if not listing.stock else "剩余库存已被预订。")
            purchase = game.pending[key] = Purchase(self, code, str(uuid4()))
        if game.shop:
            return {"action_status": "payment_required", "product": game.shop_products[product],
                    "requestId": purchase.transfer_id, "amountMinor": listing.price_minor}
        return {
            "action_status": "payment_required", "product": product, "retry": retry,
            "payer": payer, "payee": payee,
            "transfer": {"id": purchase.transfer_id, "recipient": game.emails[payee],
                         "amountMinor": listing.price_minor, "description": f"购买 {listing.name}"[:200]},
        }

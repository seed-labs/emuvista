"""Quote merchandise for wallet or Shop checkout and deliver paid units."""

from dataclasses import dataclass, replace
from uuid import uuid4

from ..identifiers import bind_items
from ..item import Item


@dataclass
class Purchase:
    item: Item
    transfer_id: str

    def deliver(self, player, *, reduce_stock=True):
        item = self.item
        unit = replace(item, id=f"item_{self.transfer_id}", code=None, transform=None,
                       owner=player.name, price_minor=None, stock=None, pickable=True)
        if item._item_ids is not None:
            bind_items([unit], item._item_ids)
        if reduce_stock and item.stock is not None:
            item.stock -= 1
        player.inventory.append(unit)
        return {
            "action_status": "completed", "item_id": unit.id, "owner": unit.owner,
            "transfer_id": self.transfer_id, "amountMinor": item.price_minor,
            "result": f"已向 {item.owner} 支付 USD {item.price_minor / 100:.2f}，{item.name}已放入背包。",
        }


class CashRegister(Item):
    """The register quotes a single item. Only the buyer's tool can pay for it."""

    payment_enabled = False

    def __post_init__(self):
        super().__post_init__()
        if self.category != "checkout":
            self.type = "checkout"

    def matches(self, code: str) -> bool:
        return super().matches(code) or self.local_code == code

    def action_commands(self) -> list[str]:
        commands = super().action_commands()
        if self.payment_enabled:
            commands.append("buy 商品ID")
        return commands

    def buy(self, game, identity, code, balance, *, online=False):
        # The game holds its lock only for the quote, never during a wallet call.
        player = game.players[identity]
        room = game.shop_floor if online else player.current_room(game.world)

        def denied(reason):
            return {"action_status": "denied", "result": reason, **game.player_state(player)}

        if not room or (not online and not player.can_reach(self, room)):
            return denied("尚未到达收银台，未购买。")
        matches = [i for i in room.items if i.price_minor is not None and i.matches(code)]
        if len(matches) != 1:
            return denied("当前房间没有该商品。用 look 查看商品和价格。")
        item = matches[0]
        payer = game.wallets.get(identity)
        payee = game.sellers.get(item.owner)
        if not payer or not payee:
            return denied("买家或店主没有绑定钱包。")
        if payer == payee:
            return denied("不能购买自己出售的商品。")
        if not game.shop and item.price_minor > 10000:
            return denied("单件价格超过钱包转账上限 USD 100。")

        key = identity, item.id
        purchase = game.pending.get(key)
        retry = purchase is not None
        if game.shop and (item.id not in game.shop_products or (not retry and item.stock == 0)):
            return denied("商品已售罄。")
        if not retry:
            if balance is None or balance < item.price_minor:
                return denied("钱包余额不足，未购买。")
            if item.stock is not None and not game.shop:
                reserved = sum(p.item is item for p in game.pending.values())
                if reserved >= item.stock:
                    return denied("商品已售罄。" if not item.stock else "剩余库存已被预订。")
            purchase = game.pending[key] = Purchase(item, str(uuid4()))
        if game.shop:
            return {"action_status": "payment_required", "product": game.shop_products[item.id],
                    "requestId": purchase.transfer_id, "amountMinor": item.price_minor}
        return {
            "action_status": "payment_required", "product": item.id, "retry": retry,
            "payer": payer, "payee": payee,
            "transfer": {"id": purchase.transfer_id, "recipient": game.emails[payee],
                         "amountMinor": item.price_minor, "description": f"购买 {item.name}"[:200]},
        }

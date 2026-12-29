"""Edible items, including individual units delivered by a shop."""

from ...actions import ActionResult
from ...item import Item


class Food(Item):
    def __post_init__(self):
        super().__post_init__()
        self.type = "food"

    def inventory_label(self, target=None) -> str:
        return f"{target or self.name} · eat {target or self.name}"

    def eat(self, player, world) -> ActionResult:
        for index, item in enumerate(player.inventory):
            if item is self:
                player.inventory.pop(index)
                return ActionResult("completed", f"你吃了{self.name}。")
        return ActionResult("denied", "只能吃自己背包里的食物。")

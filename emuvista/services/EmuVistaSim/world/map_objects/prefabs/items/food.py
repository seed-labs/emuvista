"""Edible items, including individual units delivered by a shop."""

from dataclasses import dataclass

from ...actions import ActionResult
from ...item import Item

DEFAULT_SATIETY_HOURS = 2.0


def validate_satiety(hours: float) -> None:
    if type(hours) not in (int, float) or not 0 < hours < float("inf"):
        raise ValueError("饱食时长必须为有限正数。")


@dataclass
class Food(Item):
    satiety_hours: float = DEFAULT_SATIETY_HOURS

    def __post_init__(self):
        super().__post_init__()
        self.type = "food"
        validate_satiety(self.satiety_hours)

    def inspect(self, player, world, target=None) -> str:
        return super().inspect(player, world, target) + f"\n饱食时长：{self.satiety_hours:g} 小时"

    def inventory_label(self, target=None) -> str:
        return f"{target or self.name} · 饱食 {self.satiety_hours:g} 小时 · eat {target or self.name}"

    def eat(self, player, world) -> ActionResult:
        for index, item in enumerate(player.inventory):
            if item is self:
                player.inventory.pop(index)
                return ActionResult.physical(f"你吃了{self.name}。", "eat", satiety_hours=self.satiety_hours)
        return ActionResult("denied", "只能吃自己背包里的食物。")

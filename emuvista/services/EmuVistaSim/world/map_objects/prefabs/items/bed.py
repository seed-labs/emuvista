"""One sleeper per bed. Occupancy belongs to the running world."""

from dataclasses import dataclass

from ...actions import ActionResult
from ...item import Item


@dataclass
class Bed(Item):
    type: str = "bed"

    def __post_init__(self):
        super().__post_init__()
        self.action("sleep", before_walk=Bed.obstacle)(Bed.sleep)

    @staticmethod
    def obstacle(player, bed, world) -> ActionResult | None:
        if bed.owner not in ("public", player.name):
            return ActionResult("denied", f"{bed.name}是{bed.owner}的床位。")
        if player.state.bed:
            return ActionResult("unchanged", "你已经在睡觉了。用 wake 起床。")
        if not player.state.sleep_allowed:
            return ActionResult("denied", "你现在精力很充沛，暂时睡不着。")
        if world.sleeper(bed) or world.occupants(bed):
            return ActionResult("denied", f"{bed.name}已有人使用。")
        return None

    @staticmethod
    def sleep(player, bed, world) -> ActionResult:
        # Recheck on arrival in case someone else took the bed during the walk.
        obstacle = Bed.obstacle(player, bed, world)
        if obstacle:
            return obstacle
        world.start_sleep(player, bed)
        return ActionResult.physical(f"你在{bed.name}上睡着了。用 wake 起床。", "sleep")

    def pickup_obstacle(self, world):
        if world.sleeper(self):
            return ActionResult("denied", f"{self.name}上有人睡觉，无法拾取。")
        return super().pickup_obstacle(world)

    def label(self, world, target=None):
        label = super().label(world, target)
        sleeper = world.sleeper(self)
        return label + (f"（{sleeper.name}正在睡觉）" if sleeper else "")

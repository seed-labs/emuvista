"""Lectern interaction, including the arrival-time availability check."""

from dataclasses import dataclass

from ...actions import ActionResult
from ...item import Item
from .session import ClassSession


@dataclass
class Podium(Item):
    type: str = "podium"

    def __post_init__(self):
        super().__post_init__()
        self.action("teach", before_walk=Podium.obstacle)(Podium.teach)

    @staticmethod
    def obstacle(player, podium, world):
        room = player.current_room(world)
        if not room or podium._room is not room:
            return ActionResult("denied", "请先进入教室。")
        if podium.owner not in ("public", player.name):
            return ActionResult("denied", f"这个讲台仅供{podium.owner}授课。")
        if active := world.activities.in_room(room):
            if isinstance(active, ClassSession) and active.leader is player:
                return ActionResult("unchanged", "你已经在授课了。")
            return ActionResult("denied", active.describe())
        if player.state.seat:
            return ActionResult("denied", "请先用 stand 起身再授课。")
        return None

    @staticmethod
    def teach(player, podium, world):
        # A second teacher may have reached the podium during the walk.
        obstacle = Podium.obstacle(player, podium, world)
        if obstacle:
            return obstacle
        session = ClassSession(player.current_room(world), player)
        if not world.activities.start(session):
            return ActionResult("denied", "当前无法开始授课。")
        return ActionResult("completed", "开始授课。用 leave_activity 下课。")

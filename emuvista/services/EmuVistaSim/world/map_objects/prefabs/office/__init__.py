"""Office interiors and individually occupied workstations."""

from dataclasses import dataclass
from pathlib import Path

from ...actions import ActionResult
from ...assets import read_object
from ...session import Activity
from .._interior import InteriorPrefab
from ..items import Chair


class Office(InteriorPrefab):
    @classmethod
    def load(cls, *, desks=None, **overrides):
        template = read_object(Path(__file__).with_name("template.json"))
        default = template.pop("desks")
        count = default if desks is None else desks
        if type(count) is not int or count < 1:
            raise ValueError("工位数量应为正整数。")
        room = next(r for r in template["rooms"] if r["id"] == "office")
        room["items"].extend(
            {"id": f"desk_{n}", "name": f"工位{n:02d}", "type": "workstation", "seats": 1}
            for n in range(1, count + 1)
        )
        return cls._asset(template, **overrides)

    def generate_rooms(self, *, desks=None):
        self._install(self.load(desks=desks))


@dataclass
class Workstation(Chair):
    type: str = "workstation"

    def __post_init__(self):
        super().__post_init__()
        if self.seats != 1 or self.pickable:
            raise ValueError("工位必须是固定的单人座位。")
        self.action("work")(Workstation.work)

    @staticmethod
    def work(player, desk, world):
        room = player.current_room(world)
        if room is None or room is not desk._room:
            return ActionResult("denied", "请先进入办公室。")
        if player.state.session:
            if player.state.seat is desk and player.state.activity == "working":
                return ActionResult("unchanged", "你已在这里办公，计时没有重置。")
            return ActionResult("denied", "请先结束当前活动。")
        income = world.activities.income
        if not income or not income.eligible(player, "working"):
            return ActionResult("denied", "当前没有可供你参加的带薪工作。")
        if player.state.seat is not desk and not world.try_take_seat(player, desk):
            return ActionResult("denied", f"{desk.name}已有人使用，请选择空位。")
        activity = Activity(room, player, "working", "办公", "办公", shared=False)
        if not world.activities.start(activity):
            return ActionResult("denied", "当前无法开始办公。")
        return ActionResult("completed", f"已在{desk.name}开始办公。")

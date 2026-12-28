"""Live player state. Only the player's map fields are serialized by WorldMap.save."""

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from ..actions import ActionResult

if TYPE_CHECKING:
    from ..item import Item
    from ..session import Activity
    from .player import Player
    from .walk import Walk


@dataclass(eq=False)
class PlayerState:
    """Movement, posture and activity are derived from the current interaction objects."""

    player: "Player" = field(repr=False)
    walk: "Walk | None" = None
    seat: "Item | None" = None
    bed: "Item | None" = None
    sleep_allowed: bool = True
    last_wake_id: str | None = None
    session: "Activity | None" = None

    @property
    def walking(self) -> bool:
        # A finished walk may still hold the outcome of an arrival action.
        return self.walk is not None and self.walk.progress < 1

    @property
    def movement(self) -> str:
        return "walking" if self.walking else "idle"

    @property
    def posture(self) -> str:
        if self.bed:
            return "lying"
        return "sitting" if self.seat else "standing"

    @property
    def activity(self) -> str:
        if self.bed:
            return "sleeping"
        return self.session.action_for(self.player) if self.session else "idle"

    def status(self, *, include_description=True) -> ActionResult:
        # The full scene already describes posture, class roster and board.
        if not include_description and (self.session or (self.walk is None and (self.bed or self.seat))):
            return ActionResult("success", "")
        if self.session:
            role = self.session.role(self.player)
            return ActionResult("success", f"你正在{role}。用 leave_activity 结束。\n{self.session.describe()}")
        if self.walk is None and self.bed:
            return ActionResult("success", f"你正在{self.bed.name}上睡觉。用 wake 起床。")
        if self.walk is None and self.seat:
            return ActionResult("success", f"你正坐在{self.seat.name}上，当前没有参加活动。")
        return self.player.walk_status()

    def snapshot(self, *, include_path=False) -> dict:
        """Keep the existing command and viewer fields independent of the Python API."""
        data = {"position": self.player.position}
        if walk := self.player.walk_info(include_path=include_path):
            data["walk"] = walk
        if self.bed:
            data["sleeping_on"] = {"id": self.bed.id, "name": self.bed.name}
        if self.seat:
            data["seated_on"] = {"id": self.seat.id, "name": self.seat.name}
        if self.session:
            data["activity"] = self.session.state(self.player)
        return data

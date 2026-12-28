"""Runtime-only, room-bound activities. The game holds its world lock during changes."""

from dataclasses import dataclass, field
from typing import TYPE_CHECKING
from uuid import uuid4

if TYPE_CHECKING:
    from .places.room import Room
    from .players.player import Player


@dataclass(eq=False)
class Activity:
    room: "Room"
    leader: "Player"
    kind: str
    leader_role: str
    member_role: str
    shared: bool = True
    id: str = field(default_factory=lambda: uuid4().hex, init=False)
    members: list["Player"] = field(default_factory=list, init=False)

    def action_for(self, player) -> str:
        """Override for sessions where different roles perform different actions."""
        return self.kind

    def role(self, player):
        return self.leader_role if self.leader is player else self.member_role

    def state(self, player):
        return {"id": self.id, "kind": self.kind, "role": self.role(player),
                "leader": self.leader.name, "participants": 1 + len(self.members)}

    def describe(self):
        return f"{self.leader.name}主持的活动，共 {1 + len(self.members)} 人。"


class ActivityManager:
    """One shared activity per room, one activity per player, independent of display names."""

    def __init__(self, world):
        self.world = world
        self.income = None
        self._rooms: dict[int, Activity] = {}

    def in_room(self, room) -> Activity | None:
        return self._rooms.get(id(room))

    def current(self, player) -> Activity | None:
        session = player.state.session
        return session if session and (not session.shared or self.in_room(session.room) is session) else None

    def snapshot(self, player) -> dict:
        activity = self.current(player)
        return {"activity": activity.state(player)} if activity else {}

    def _available(self, player, room):
        return (room is not None and player.current_room(self.world) is room
                and not player.walking and not player.state.bed and not player.state.session)

    def start(self, activity: Activity) -> bool:
        if self.in_room(activity.room) or not self._available(activity.leader, activity.room):
            return False
        if activity.shared:
            self._rooms[id(activity.room)] = activity
        elif self.income:
            self.income.begin(activity)
        activity.leader.state.session = activity
        return True

    def join(self, player, activity: Activity) -> bool:
        if self.in_room(activity.room) is not activity or not self._available(player, activity.room):
            return False
        activity.members.append(player)
        player.state.session = activity
        return True

    def leave(self, player) -> Activity | None:
        activity = self.current(player)
        if activity is None:
            return None
        if not activity.shared:
            if self.income:
                self.income.finish(activity)
            player.state.session = None
            self.world.release_seat(player)
            return activity
        player.state.session = None
        if activity.leader is player:
            del self._rooms[id(activity.room)]
            for member in activity.members:
                member.state.session = None
            activity.members.clear()
        else:
            activity.members = [p for p in activity.members if p is not player]
        return activity

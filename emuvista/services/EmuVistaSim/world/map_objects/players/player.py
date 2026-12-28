"""Player identity, inventory, spatial movement and nearby conversation."""

from collections import deque
from dataclasses import dataclass, field
from math import cos, dist, hypot, isfinite, radians, sin
from time import monotonic
from typing import TYPE_CHECKING
from uuid import uuid4

from ..actions import ActionResult
from ..identifiers import display_names
from ..item import Item
from ..places.room import Room, SpatialRoom
from ..transform import Vector3
from . import commands, targets
from .look import look
from .state import PlayerState
from .targets import INTERACTION_RADIUS
from .walk import Walk

if TYPE_CHECKING:
    from ...world_map import WorldMap

HEARING_RADIUS = 10.0
SPEECH_SECONDS = 6.0
MAX_SPEECH_LENGTH = 120


@dataclass
class Player:
    name: str
    location_id: str | None = None
    position: Vector3 | None = None
    look_radius: float = 50
    inventory: list[Item] = field(default_factory=list)
    room_id: str | None = None

    @classmethod
    def from_dict(cls, record: dict) -> "Player":
        fields = record.copy()
        fields["inventory"] = [Item.from_dict(item) for item in fields.get("inventory", ())]
        return cls(**fields)

    def __post_init__(self):
        self.state = PlayerState(self)
        # Transient, per-listener history must never enter the map or other players' snapshots.
        self._heard = deque(maxlen=10)
        self._unread = 0
        self._speech = None
        if not isfinite(self.look_radius) or self.look_radius < 0:
            raise ValueError("观察半径必须是非负的有限数值。")
        if self.position is not None:
            if len(self.position) != 3 or not all(isfinite(v) for v in self.position):
                raise ValueError("玩家位置必须包含三个有限坐标。")
            self.position = tuple(self.position)

    def say(self, text: str) -> ActionResult:
        text = text.strip()
        if not text or len(text) > MAX_SPEECH_LENGTH or not text.isprintable():
            return ActionResult("denied", f"用法：say 内容（单行，最多 {MAX_SPEECH_LENGTH} 个字符）。")
        self._speech = (uuid4().hex, text, monotonic() + SPEECH_SECONDS)
        return ActionResult("completed", f"你说：“{text}”")

    def bubble(self) -> dict | None:
        if self._speech:
            identifier, text, until = self._speech
            remaining = until - monotonic()
            if remaining > 0:
                return {"id": identifier, "text": text, "seconds": remaining, "radius": HEARING_RADIUS}
        return None

    def can_hear(self, speaker: "Player") -> bool:
        # Roads can meet, but a room is a separate acoustic space.
        if speaker is self or self.position is None or speaker.position is None:
            return False
        if self.room_id != speaker.room_id or (self.room_id is not None and self.location_id != speaker.location_id):
            return False
        return dist(self.position, speaker.position) <= HEARING_RADIUS

    def hear(self, speaker: "Player", speaker_id: str) -> None:
        if speaker._speech and self.can_hear(speaker):
            _, text, _ = speaker._speech
            self._heard.append({"id": speaker_id, "name": speaker.name, "text": text})
            self._unread = min(self._unread + 1, len(self._heard))

    def messages(self, *, history=False) -> list[dict]:
        count = len(self._heard) if history else self._unread
        self._unread = 0
        if not count:
            return []
        return [dict(line) for line in list(self._heard)[-count:]]

    def listen(self) -> str:
        lines = [f"{line['name']}：“{line['text']}”" for line in self._heard]
        return "最近听到的对话：\n" + "\n".join(lines) if lines else "还没有听到其他人说话。"

    def current_room(self, world: "WorldMap") -> Room | None:
        if self.room_id is None:
            return None
        building = world.building(self.location_id)
        if building:
            for room in building.rooms:
                if room.id == self.room_id:
                    return room
        raise ValueError(f"房间不存在：{self.location_id}/{self.room_id}")

    def in_virtual_room(self, world: "WorldMap") -> bool:
        room = self.current_room(world)
        return room is not None and not isinstance(room, SpatialRoom)

    # Keep the map scripting API available while sharing resolution with the server.
    entry_options = staticmethod(targets.entry_options)
    resolve_building = staticmethod(targets.resolve_building)
    resolve_entry = staticmethod(targets.resolve_entry)
    move_target = staticmethod(targets.move_target)
    MOVE_USAGE = targets.MOVE_USAGE

    def enter(self, args: list[str], world: "WorldMap", *, after_walk=False) -> ActionResult:
        destination = self.resolve_entry(args, world)
        if isinstance(destination, ActionResult):
            return destination
        building, room = destination
        name, label = world.entry_names(building, room)
        if self.in_virtual_room(world) and self.location_id != building.id:
            return ActionResult("denied", "请先用 exit 离开当前建筑。")
        if isinstance(room, SpatialRoom):
            if self.position is None or not room.contains(self.position):
                return ActionResult("denied", "尚未走进目标房间。")
            if not after_walk:
                return ActionResult("unchanged", f"你已在{label}。")
            return ActionResult("completed", f"已进入{label}。")
        if self.location_id == building.id and self.room_id == room.id:
            return ActionResult("unchanged", f"你已在{name}的{label}。")
        if self.position != building.doorway:
            return ActionResult("denied", "尚未到达建筑入口。")
        world.leave_position(self)
        self._speech = None
        self.location_id = building.id
        self.room_id = room.id
        return ActionResult("completed", f"已进入{name}的{label}。")

    def exit(self, world: "WorldMap", *, after_walk=False) -> ActionResult:
        if after_walk and self.room_id is None:
            return ActionResult("completed", "已走出房间。")
        if isinstance(self.current_room(world), SpatialRoom):
            return ActionResult("denied", "尚未走出房间。")
        if self.room_id is None:
            return ActionResult("unchanged", "你已经在室外。")
        world.leave_position(self)
        self._update_position(self.position, world)
        return ActionResult("completed", "已走出房间。")

    def can_reach(self, item: Item, room: Room) -> bool:
        return any(i is item for i in room.items) and (
            not isinstance(room, SpatialRoom) or dist(self.position, item.transform.base_center) <= INTERACTION_RADIUS
        )

    def beside(self, item: Item) -> Vector3:
        # Stop beside the item, keeping its collision geometry out of the navigation goal.
        target = item.transform.base_center
        x, y, z = target
        if item.seats:
            facing = radians(item.transform.rotation.yaw)
            return (x + cos(facing), y + sin(facing), z)
        dx, dy = self.position[0] - x, self.position[1] - y
        length = hypot(dx, dy)
        return (x + dx / length, y + dy / length, z) if length else target

    def teleport(self, position: Vector3, world: "WorldMap") -> None:
        """Place a player immediately for spawning or explicit relocation."""
        if len(position) != 3 or not all(isfinite(n) for n in position):
            raise ValueError("定位需要三个有限坐标。")
        world.leave_position(self)
        world.wake(self)
        self.state.walk = None
        self._update_position(position, world)

    @property
    def walk_id(self) -> str | None:
        return self.state.walk.id if self.state.walk else None

    @property
    def walking(self) -> bool:
        return self.state.walking

    def remaining_path(self) -> list[tuple[float, float]]:
        if self.walking:
            return [self.position[:2], *self.state.walk.path[self.state.walk.next_index:]]
        return []

    def advance(self, world: "WorldMap", now: float) -> None:
        if self.walking:
            walk = self.state.walk
            self._update_position(walk.position_at(now), world)
            # Mark the walk finished before running the action. Repeated snapshots
            # and status queries must never execute a pickup or callback twice.
            if walk.progress == 1:
                if walk.on_arrival:
                    walk.outcome = commands.execute_at_position(self, walk.on_arrival, world, after_walk=True)
                # Viewer polls can finish the walk before the player's next command.
                walk.arrival_pending = True

    def walk_info(self, *, include_path=False) -> dict | None:
        if self.walking:
            return self.state.walk.info(self.position, include_path=include_path)
        return None

    def walk_status(self) -> ActionResult:
        if self.state.walk is None:
            return ActionResult("unchanged", "当前没有步行任务。")
        return self.state.walk.status(self.position)

    def move(self, target: Vector3, world: "WorldMap", *, on_arrival: str | None = None,
             destination_name: str | None = None) -> ActionResult:
        """Plan a timed walk. Only a successful route replaces the current walk."""
        if len(target) != 3 or not all(isfinite(n) for n in target):
            return ActionResult("denied", self.MOVE_USAGE)
        target = tuple(target)
        leaving_virtual = self.in_virtual_room(world)
        if leaving_virtual and not on_arrival:
            return ActionResult("denied", "请用 enter 切换房间，或先用 exit 回到街道再移动。")
        path = world.navigation.route(self.position, target)
        if path is None:
            return ActionResult("denied", "无法步行到该坐标，请选择空地或建筑入口。进入虚拟房间请用 enter。")
        walk = Walk(self.position, target, path, world.walk_speed, monotonic(), on_arrival, destination_name)
        if not isfinite(walk.duration):
            return ActionResult("denied", "移动距离过大。")
        if target != self.position or leaving_virtual:
            world.leave_position(self)
        if leaving_virtual:
            # Switching to a spatial room starts at the same physical doorway.
            self._update_position(self.position, world)
        self.state.walk = walk
        return self.walk_status()

    def _update_position(self, position: Vector3, world: "WorldMap") -> None:
        self.position = tuple(position)
        place, room = world.locate(position)
        if room is not self.current_room(world):
            self._speech = None
        self.location_id = place.id if place else None
        self.room_id = room.id if room else None

    def look(self, world: "WorldMap") -> str:
        return look(self, world)

    def visible_items(self, world: "WorldMap", radius: float) -> list[Item]:
        room = self.current_room(world)
        if isinstance(room, SpatialRoom):
            return [item for item in room.items if dist(self.position, item.transform.base_center) <= radius]
        if room:
            return room.items
        if self.position is None:
            raise ValueError("玩家尚未定位。")
        return [obj for _, _, obj in world.nearby_objects(self.position, radius) if isinstance(obj, Item)]

    def item_names(self, visible):
        """Use one set of names for look, inventory and inspect, including duplicates."""
        items = [*visible, *self.inventory]
        return {item.id: name for item, name in zip(items, display_names(items))}

    def resolve_item(self, action, target, world, *, after_walk=False):
        return targets.resolve_item(self, action, target, world, after_walk=after_walk)

    def interact(self, action, world, target_name=None, *, after_walk=False):
        return commands.interact(self, action, world, target_name, after_walk=after_walk)

    def execute(self, command: str, world: "WorldMap") -> str:
        return self.execute_local(command, world).result

    def execute_local(self, command: str, world: "WorldMap", *, sampled=False, residents=None) -> ActionResult:
        return commands.execute_local(self, command, world, sampled=sampled, residents=residents)

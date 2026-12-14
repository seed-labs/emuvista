from collections import deque
from dataclasses import dataclass, field
from math import cos, dist, hypot, isfinite, radians, sin
from time import monotonic
from typing import TYPE_CHECKING
from uuid import uuid4

from .action import BUILTIN_COMMANDS, ActionResult
from .building import Building
from .item import Item
from .road import Road
from .room import Room, SpatialRoom
from .transform import Vector3

if TYPE_CHECKING:
    from ...world_map import WorldMap


INTERACTION_RADIUS = 1.5
HEARING_RADIUS = 10.0
SPEECH_SECONDS = 6.0
MAX_SPEECH_LENGTH = 120
ITEM_ACTION_METHODS = {"get": "pickup", "sit": "sit", "inspect": "inspect"}


def format_coords(point: Vector3) -> str:
    return "(" + ", ".join(str(value).removesuffix(".0") for value in point) + ")"


@dataclass
class Player:
    name: str
    location_id: str | None = None
    position: Vector3 | None = None
    look_radius: float = 10
    inventory: list[Item] = field(default_factory=list)
    room_id: str | None = None

    @classmethod
    def from_dict(cls, record: dict) -> "Player":
        fields = record.copy()
        fields["inventory"] = [Item.from_dict(item) for item in fields.get("inventory", ())]
        return cls(**fields)

    def __post_init__(self):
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

    def enter(self, args: list[str], world: "WorldMap", *, after_walk=False) -> ActionResult:
        if len(args) != 2:
            return ActionResult("denied", "用法：enter 建筑ID 房间ID。")
        building_id, room_id = args
        building = world.building(building_id)
        if building is None:
            return ActionResult("denied", "找不到这栋建筑。")
        if self.in_virtual_room(world) and self.location_id != building_id:
            return ActionResult("denied", "请先用 exit 离开当前建筑。")
        room = next((r for r in building.rooms if r.id == room_id), None)
        if room is None:
            return ActionResult("denied", f"{building.name}有 {building.room_list()}")
        if isinstance(room, SpatialRoom):
            if self.in_virtual_room(world):
                world.release_seat(self)
                self._speech = None
                self.room_id = None
                self.move(room.entry_point, world)
            elif self.position is None or not room.contains(self.position):
                return ActionResult("denied", "尚未走进目标房间。")
            elif not after_walk:
                return ActionResult("unchanged", f"你已在{room.name}。\n{self.look(world)}")
            return ActionResult("completed", f"已进入{room.name}。\n{self.look(world)}")
        if self.location_id == building.id and self.room_id == room.id:
            return ActionResult("unchanged", f"你已在{building.name}的{room.name}。\n{self.look(world)}")
        inside_building = self.location_id == building.id and self.room_id is not None
        if not inside_building and (
            self.position is None or dist(self.position, building.doorway) > INTERACTION_RADIUS
        ):
            return ActionResult("denied", "尚未到达建筑入口的交互范围。")
        world.release_seat(self)
        self._speech = None
        self.location_id = building.id
        self.room_id = room.id
        self.position = tuple(building.transform.base_center)
        return ActionResult("completed", f"已进入{building.name}的{room.name}。\n{self.look(world)}")

    def approach(self, command: str, world: "WorldMap", *, redirect=False) -> Vector3 | ActionResult | None:
        """Choose a world-space interaction target. Recheck the interaction on arrival."""
        room = self.current_room(world)
        if room and not isinstance(room, SpatialRoom):
            return None
        words = command.split()
        action = words[0].lower() if words else ""
        if action == "exit" and len(words) == 1 and room:
            return world.building(self.location_id).doorway
        if action == "enter" and len(words) == 3:
            building = world.building(words[1])
            requested = next((r for r in building.rooms if r.id == words[2]), None) if building else None
            if requested is None:
                return None
            if isinstance(requested, SpatialRoom):
                if requested is room:
                    return self.position if redirect else None
                return requested.entry_point
            if room and self.location_id == building.id:
                return None
            target = building.doorway
        elif len(words) == 2 and (action in ("get", "sit") or action not in BUILTIN_COMMANDS):
            item = next((i for i in (room.items if room else world.items) if i.matches(words[1])), None)
            if item is None:
                return None
            if action in ("get", "sit"):
                obstacle = item.pickup_obstacle(world) if action == "get" else item.seat_obstacle(self, world)
                if obstacle:
                    return obstacle
            elif not item.handler(action):
                return None
            target = item.transform.base_center
        else:
            return None
        if dist(self.position, target) <= INTERACTION_RADIUS:
            return self.position if redirect and action in ("enter", "sit") else None
        if action == "enter":
            return target
        return self.beside(item)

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

    def leave(self, world: "WorldMap") -> str:
        if self.room_id is None:
            return "你已经在室外。"
        doorway = world.building(self.location_id).doorway
        world.release_seat(self)
        self._speech = None
        self.room_id = None
        return self.move(doorway, world)

    def move(self, position: Vector3, world: "WorldMap", *, observation: bool = False) -> str:
        if len(position) != 3 or not all(isfinite(v) for v in position):
            raise ValueError("移动需要三个有限坐标。")
        if self.in_virtual_room(world):
            return "请用 enter 切换房间，或先用 exit 回到街道再移动。"
        seat = world.seat_for(self)
        if seat and (
            (not observation and tuple(position) != self.position)
            or (seat.transform and dist(position, seat.transform.base_center) > INTERACTION_RADIUS)
        ):
            world.release_seat(self)
        self.set_position(position, world)
        return self.look(world)

    def set_position(self, position: Vector3, world: "WorldMap") -> None:
        self.position = tuple(position)
        place, room = world.locate(position)
        if room is not self.current_room(world):
            self._speech = None
        self.location_id = place.id if place else None
        self.room_id = room.id if room else None

    def look(self, world: "WorldMap") -> str:
        if self.position is None:
            raise ValueError("玩家尚未定位。")
        seat = world.seat_for(self)
        posture = [f"你正坐在{seat.name}上（{seat.id}）。"] if seat else []
        room = self.current_room(world)
        if room:
            building = world.building(self.location_id)
            lines = [f"当前房间：{building.name}（{building.id}） / {room.name}（{room.id}）"]
            if building.owner != "public":
                lines.append(f"所有者：{building.owner}")
            if isinstance(room, SpatialRoom):
                lines.append(
                    f"空间房间｜坐标 {format_coords(self.position)} {world.unit}｜"
                    f"范围 {format_coords(room.bounds_min)} 至 {format_coords(room.bounds_max)}"
                )
            lines.extend(posture)
            if room.description:
                lines.append(room.description)
            items = "、".join(item.label(world) for item in self.visible_items(world, self.look_radius))
            lines.extend([f"室内物品：{items or '无'}", f"本栋建筑有 {building.room_list()}"])
            return "\n".join(lines)
        place = world.place_at(self.position)
        lines = [f"当前地点：{place.name if place else '未命名地点'}"]
        lines.extend(posture)
        if place and place.description:
            lines.append(place.description)
        lines.extend(
            [f"坐标 {format_coords(self.position)} {world.unit}", f"周围 {self.look_radius:g} {world.unit}："]
        )
        nearby = world.nearby_objects(self.position, self.look_radius)
        for distance, kind, obj in nearby:
            if isinstance(obj, Road):
                location = f"起点 {format_coords(obj.start)}，终点 {format_coords(obj.end)}"
            else:
                location = f"底面中心 {format_coords(obj.transform.base_center)}"
            label = obj.name
            if isinstance(obj, Item):
                label = obj.label(world)
            elif isinstance(obj, Building) and obj.rooms:
                label = f"{obj.name}（{obj.id}）"
                if obj.owner != "public":
                    label += f"｜所有者 {obj.owner}"
                location += f"｜入口 {format_coords(obj.doorway)}｜{obj.room_list()}"
            lines.append(f"{kind} · {label}｜{location}｜最近距离 {distance:.1f} {world.unit}")
        if not nearby:
            lines.append("范围内没有道路、建筑或物品。")
        return "\n".join(lines)

    def visible_items(self, world: "WorldMap", radius: float) -> list[Item]:
        room = self.current_room(world)
        if isinstance(room, SpatialRoom):
            return [item for item in room.items if dist(self.position, item.transform.base_center) <= radius]
        if room:
            return room.items
        if self.position is None:
            raise ValueError("玩家尚未定位。")
        return [obj for _, _, obj in world.nearby_objects(self.position, radius) if isinstance(obj, Item)]

    def interact(self, action: str, world: "WorldMap", item_id: str | None = None) -> ActionResult:
        if action == "stand":
            if item_id:
                return ActionResult("denied", "起身请直接输入 stand。")
            seat = world.seat_for(self)
            if seat is None:
                return ActionResult("unchanged", "你已经站着了。")
            world.release_seat(self)
            return ActionResult("completed", f"你从{seat.name}上站起来了。")

        method = ITEM_ACTION_METHODS.get(action)
        if not item_id:
            return ActionResult("denied", f"请输入 {action} 物品ID。")

        item = None
        if action in ("get", "inspect"):
            item = next((obj for obj in self.inventory if obj.id == item_id), None)
            if item is not None and action == "get":
                return ActionResult("unchanged", "这件物品已经在背包里。")
        if item is None:
            radius = self.look_radius if action == "inspect" else INTERACTION_RADIUS
            item = next((obj for obj in self.visible_items(world, radius) if obj.matches(item_id)), None)
        if item is None:
            if action == "inspect":
                return ActionResult("denied", f"观察范围内找不到物品 {item_id}。")
            area = "当前房间" if self.room_id is not None else f"身边 {INTERACTION_RADIUS:g} {world.unit} 内"
            return ActionResult("denied", f"{area}找不到物品 {item_id}。")
        if method is None:
            handler = item.handler(action)
            if handler is None:
                return ActionResult("denied", f"{item.name} 没有动作 {action}。")
            result = handler(self, item, world)
        else:
            result = getattr(item, method)(self, world)
        return result if isinstance(result, ActionResult) else ActionResult("success", result)

    MOVE_USAGE = "请输入三个有限坐标，例如 move 10 18 0。"

    @staticmethod
    def move_target(words):
        if len(words) != 2:
            raise ValueError(Player.MOVE_USAGE)
        x, y, z = map(float, words[1].replace(",", " ").replace("，", " ").split())
        if not all(isfinite(n) for n in (x, y, z)):
            raise ValueError(Player.MOVE_USAGE)
        return x, y, z

    def execute(self, command: str, world: "WorldMap") -> str:
        return self.execute_local(command, world).result

    def execute_local(self, command: str, world: "WorldMap") -> ActionResult:
        target = self.approach(command, world)
        if isinstance(target, ActionResult):
            return target
        if target is not None:
            self.move(target, world)
        return self.execute_at_position(command, world, after_walk=target is not None)

    def execute_at_position(self, command: str, world: "WorldMap", *, after_walk=False) -> ActionResult:
        words = command.split(maxsplit=1)
        action = words[0].lower() if words else ""
        if action == "say":
            return self.say(words[1] if len(words) == 2 else "")
        if action == "listen" and len(words) == 1:
            return ActionResult("success", self.listen())
        if action == "look" and len(words) == 1:
            return ActionResult("success", self.look(world))
        if action == "enter":
            return self.enter(command.split()[1:], world, after_walk=after_walk)
        if action == "exit" and len(words) == 1:
            if after_walk and self.room_id is None:
                return ActionResult("completed", "已走出房间。")
            if isinstance(self.current_room(world), SpatialRoom):
                return ActionResult("denied", "尚未走出房间。")
            return ActionResult("unchanged" if self.room_id is None else "completed", self.leave(world))
        if action == "inventory" and len(words) == 1:
            return ActionResult(
                "success", "背包：" + ("、".join(f"{i.name}（{i.id}）" for i in self.inventory) or "空")
            )
        if action in ("buy", "buy_online"):
            return ActionResult("denied", "购买需要在启用支付的多人实验中使用居民钱包。")
        if action == "stand" or action in ITEM_ACTION_METHODS:
            item_id = words[1].strip() if len(words) == 2 else None
            return self.interact(action, world, item_id)
        if action == "move":
            try:
                return ActionResult(
                    "denied" if self.in_virtual_room(world) else "arrived",
                    self.move(self.move_target(words), world),
                )
            except ValueError:
                return ActionResult("denied", self.MOVE_USAGE)
        if action not in BUILTIN_COMMANDS and len(words) == 2:
            return self.interact(action, world, words[1].strip())
        return ActionResult(
            "denied",
            "可用命令：look、say 内容、listen、move x y z、enter 建筑ID 房间ID、exit、inspect 物品ID、get 物品ID、sit 物品ID、stand、inventory。",
        )

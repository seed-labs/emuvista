from bisect import bisect_right
from collections import Counter, deque
from dataclasses import dataclass, field
from itertools import accumulate, pairwise
from math import cos, dist, hypot, isfinite, radians, sin
from time import monotonic
from typing import TYPE_CHECKING
from uuid import uuid4

from ..prefabs import room_directory
from .action import BUILTIN_COMMANDS, ActionResult
from .building import Building
from .identifiers import display_names
from .item import Item
from .items.food import Food
from .road import Road
from .room import Room, SpatialRoom
from .surface import Surface
from .transform import Vector3

if TYPE_CHECKING:
    from ...world_map import WorldMap


INTERACTION_RADIUS = 1.5
HEARING_RADIUS = 10.0
SPEECH_SECONDS = 6.0
MAX_SPEECH_LENGTH = 120
ITEM_ACTION_METHODS = {"get": "pickup", "inspect": "inspect", "eat": "eat"}


def format_coords(point: Vector3) -> str:
    return "(" + ", ".join(str(value).removesuffix(".0") for value in point) + ")"


@dataclass
class Walk:
    origin: Vector3
    target: Vector3
    path: list[tuple[float, float]]
    speed: float
    started: float
    on_arrival: str | None = None
    destination_name: str | None = None
    outcome: ActionResult | None = field(default=None, init=False)

    def __post_init__(self):
        self.id = uuid4().hex
        self.distances = list(accumulate((dist(a, b) for a, b in pairwise(self.path)), initial=0.0))
        self.length = hypot(self.distances[-1], self.target[2] - self.origin[2])
        self.duration = self.length / self.speed
        self.progress = 0.0 if self.duration else 1.0
        self.next_index = 1

    def height(self, progress: float) -> float:
        return self.origin[2] + (self.target[2] - self.origin[2]) * progress

    def remaining_points(self, position: Vector3) -> list[Vector3]:
        # Preserve the same slope at every turn, including a mid-walk viewer join.
        points = [position]
        for i in range(self.next_index, len(self.path) - 1):
            points.append((*self.path[i], self.height(self.distances[i] / self.distances[-1])))
        points.append(self.target)
        return points

    def position_at(self, now: float) -> Vector3:
        self.progress = min(1.0, max(0.0, now - self.started) / self.duration) if self.duration else 1.0
        if self.progress >= 1:
            return self.target
        # Interpolate height across the whole route and XY along the current segment.
        z = self.height(self.progress)
        if not self.distances[-1]:
            return self.origin[0], self.origin[1], z
        distance = self.progress * self.distances[-1]
        i = self.next_index = bisect_right(self.distances, distance, hi=len(self.path) - 1)
        t = (distance - self.distances[i - 1]) / (self.distances[i] - self.distances[i - 1])
        (x, y), (u, v) = self.path[i - 1], self.path[i]
        return x + (u - x) * t, y + (v - y) * t, z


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
        self._walk: Walk | None = None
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

    @staticmethod
    def entry_options(building: Building, world: "WorldMap") -> str:
        if not building.rooms:
            if building.entrance is None:
                return "室内未开放，未设置入口"
            return "室内未开放，仅可到门口：move " + world.command_name(building, world.all_buildings)
        if len(building.rooms) > 6:
            name, _ = world.entry_names(building, building.rooms[0])
            return f"共 {len(building.rooms)} 个房间，查看目录：rooms {name}"
        return "可进入：" + "、".join(
            "enter " + " ".join(world.entry_names(building, room)) for room in building.rooms
        )

    @staticmethod
    def resolve_building(args: list[str], world: "WorldMap") -> tuple[Building, str] | ActionResult:
        building = world.building(args[0])
        room_name = " ".join(args[1:])
        if building is None:
            # Both names may contain spaces. Match the longest complete building name.
            for end in range(len(args), 0, -1):
                name = " ".join(args[:end])
                matches = [b for b in world.all_buildings if b.name == name]
                if len(matches) > 1:
                    return ActionResult("denied", "建筑重名，请按 look 列出的指令选择。")
                if matches:
                    building = matches[0]
                    room_name = " ".join(args[end:])
                    break
            else:
                return ActionResult("denied", "找不到这栋建筑。请用 look 查看附近建筑和可用指令。")
        if not building.rooms:
            return ActionResult("denied", f"{building.name}｜{Player.entry_options(building, world)}")
        return building, room_name

    @staticmethod
    def resolve_entry(args: list[str], world: "WorldMap") -> tuple[Building, Room] | ActionResult:
        """Resolve the same destination before walking, on arrival and for shop refreshes."""
        if not args:
            return ActionResult("denied", "用法：enter 建筑名 [房间名]。请按 look 或 rooms 列出的指令进入。")
        destination = Player.resolve_building(args, world)
        if isinstance(destination, ActionResult):
            return destination
        building, room_name = destination
        if not room_name and len(building.rooms) == 1:
            return building, building.rooms[0]
        room = next((r for r in building.rooms if r.id == room_name), None)
        if room is None:
            rooms = [r for r in building.rooms if r.name == room_name]
            if len(rooms) != 1:
                return ActionResult("denied", f"请选择有效房间。{building.name}｜{Player.entry_options(building, world)}")
            room = rooms[0]
        return building, room

    def enter(self, args: list[str], world: "WorldMap", *, after_walk=False) -> ActionResult:
        destination = self.resolve_entry(args, world)
        if isinstance(destination, ActionResult):
            return destination
        building, room = destination
        if self.in_virtual_room(world) and self.location_id != building.id:
            return ActionResult("denied", "请先用 exit 离开当前建筑。")
        if isinstance(room, SpatialRoom):
            if self.position is None or not room.contains(self.position):
                return ActionResult("denied", "尚未走进目标房间。")
            if not after_walk:
                return ActionResult("unchanged", f"你已在{room.name}。\n{self.look(world)}")
            return ActionResult("completed", f"已进入{room.name}。\n{self.look(world)}")
        if self.location_id == building.id and self.room_id == room.id:
            return ActionResult("unchanged", f"你已在{building.name}的{room.name}。\n{self.look(world)}")
        if self.position != building.doorway:
            return ActionResult("denied", "尚未到达建筑入口。")
        world.release_seat(self)
        self._speech = None
        self.location_id = building.id
        self.room_id = room.id
        return ActionResult("completed", f"已进入{building.name}的{room.name}。\n{self.look(world)}")

    def _approach_target(self, command: str, world: "WorldMap") -> Vector3 | Item | ActionResult | None:
        """Find the point to walk to before performing a physical interaction."""
        room = self.current_room(world)
        words = command.split()
        action = words[0].lower() if words else ""
        if self.walking and action not in ("look", "rooms", "listen", "say", "inventory", "inspect", "move", "status", "stop"):
            return ActionResult("denied", "正在步行，请到达后再操作，或用 stop 原地停下。")
        virtual = room is not None and not isinstance(room, SpatialRoom)
        if virtual and action != "enter":
            return None
        if action == "exit" and len(words) == 1 and room:
            return world.building(self.location_id).doorway
        if action == "enter":
            destination = self.resolve_entry(words[1:], world)
            if isinstance(destination, ActionResult):
                return destination
            building, requested = destination
            if requested is room:
                return None
            if virtual and self.location_id != building.id:
                return None
            return requested.entry_point if isinstance(requested, SpatialRoom) else building.doorway
        if len(words) >= 2 and (action == "get" or action not in BUILTIN_COMMANDS):
            item = self.resolve_item(action, " ".join(words[1:]), world)
            if isinstance(item, ActionResult):
                return item
            if action != "get" and not item.handler(action):
                return ActionResult("denied", f"{item.name} 没有动作 {action}。")
            if dist(self.position, item.transform.base_center) > INTERACTION_RADIUS:
                obstacle = (item.pickup_obstacle(world) if action == "get"
                            else item.approach_obstacle(action, self, world))
                return obstacle or item
        return None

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
        world.release_seat(self)
        self._walk = None
        self._update_position(position, world)

    @property
    def walk_id(self) -> str | None:
        return self._walk.id if self._walk else None

    @property
    def walking(self) -> bool:
        return self._walk is not None and self._walk.progress < 1

    def remaining_path(self) -> list[tuple[float, float]]:
        if self.walking:
            return [self.position[:2], *self._walk.path[self._walk.next_index:]]
        return []

    def advance(self, world: "WorldMap", now: float) -> None:
        if self.walking:
            walk = self._walk
            self._update_position(walk.position_at(now), world)
            # Mark the walk finished before running the action. Repeated snapshots
            # and status queries must never execute a pickup or callback twice.
            if walk.progress == 1 and walk.on_arrival:
                walk.outcome = self._execute_at_position(walk.on_arrival, world, after_walk=True)

    def walk_info(self, *, include_path=False) -> dict | None:
        if self.walking:
            walk = self._walk
            info = {"target": walk.target, "speed": walk.speed,
                    "remaining_distance": walk.length * (1 - walk.progress),
                    "remaining_seconds": walk.duration * (1 - walk.progress)}
            if include_path:
                info.update(id=walk.id, path=walk.remaining_points(self.position))
            return info
        return None

    def walk_status(self) -> ActionResult:
        if self._walk is None:
            return ActionResult("unchanged", "当前没有步行任务。")
        if self._walk.outcome is not None:
            return self._walk.outcome
        destination = format_coords(self._walk.target)
        if self._walk.destination_name:
            destination = f"{self._walk.destination_name}入口 {destination}"
        info = self.walk_info()
        if info is None:
            return ActionResult("arrived", f"已到达 {destination}。")
        return ActionResult(
            "walking",
            f"正以 {info['speed']:g} 米/秒走向 {destination}，"
            f"剩余 {info['remaining_distance']:.1f} 米，预计还需 {info['remaining_seconds']:.1f} 秒。",
        )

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
        if target != self.position:
            world.release_seat(self)
        if leaving_virtual:
            # Switching to a spatial room starts at the same physical doorway.
            self._update_position(self.position, world)
        self._walk = walk
        return self.walk_status()

    def _update_position(self, position: Vector3, world: "WorldMap") -> None:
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
        posture = [f"你正坐在{seat.name}上。"] if seat else []
        room = self.current_room(world)
        if room:
            building = world.building(self.location_id)
            lines = [f"当前房间：{building.name} / {room.name}"]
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
            residents = [f"{item.name} {item.owner}" for item in room.items
                         if item.type == "bed" and item.owner != "public"]
            if residents:
                lines.append("床位归属：" + "、".join(residents))
            visible = self.visible_items(world, self.look_radius)
            names = self.item_names(visible)
            items = "、".join(item.label(world, names[item.id]) for item in visible)
            lines.extend([f"室内物品：{items or '无'}", self.entry_options(building, world), "离开建筑：exit"])
            return "\n".join(lines)
        place = world.place_at(self.position)
        nearby = world.nearby_objects(self.position, self.look_radius)
        names = self.item_names([obj for _, _, obj in nearby if isinstance(obj, Item)])
        region = next((obj for distance, _, obj in reversed(nearby)
                       if isinstance(obj, Surface) and distance == 0 and obj.contains(self.position[:2])), None)
        current = place.name if place else region.label if region else "未命名地点"
        doorway = next((obj for distance, _, obj in nearby
                        if distance == 0 and isinstance(obj, Building) and obj.entrance is not None), None)
        if doorway:
            current = f"{doorway.name}入口（室外）"
        lines = [f"当前地点：{current}"]
        lines.extend(posture)
        if place and place.description:
            lines.append(place.description)
        lines.extend(
            [f"坐标 {format_coords(self.position)} {world.unit}", f"周围 {self.look_radius:g} {world.unit}："]
        )
        # OSM splits roads at every bend. Keep only the nearest segment per name in the text.
        road_counts = Counter(obj.name for _, _, obj in nearby if isinstance(obj, Road))
        for distance, kind, obj in nearby:
            if isinstance(obj, Surface):
                if distance == 0 and obj.contains(self.position[:2]):
                    location = "所在区域"
                else:
                    point = tuple(round(v, 2) for v in obj.nearest_point(self.position))
                    location = f"最近点 {format_coords(point)}｜距离 {distance:.1f} {world.unit}"
                area = f"｜用地约 {obj.area:,.0f} m²" if kind == "场所" else ""
                lines.append(f"{kind} · {obj.label}｜{location}{area}")
                if obj.description:
                    lines.append(obj.description)
                continue
            label = obj.name
            if isinstance(obj, Road):
                count = road_counts.pop(obj.name, 0)
                if not count:
                    continue
                if count > 1:
                    label += f"（共 {count} 段，最近一段）"
                location = f"起点 {format_coords(obj.start)}，终点 {format_coords(obj.end)}"
            elif isinstance(obj, Building):
                if obj.owner != "public":
                    label += f"｜所有者 {obj.owner}"
                location = self.entry_options(obj, world)
                if obj.entrance is not None:
                    location = f"入口 {format_coords(obj.entrance)}｜{location}"
            else:
                label = obj.label(world, names[obj.id])
                location = f"底面中心 {format_coords(obj.transform.base_center)}"
            lines.append(f"{kind} · {label}｜{location}｜最近距离 {distance:.1f} {world.unit}")
        if not nearby:
            lines.append("范围内没有道路、建筑、物品或地表。")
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

    def item_names(self, visible):
        """Use one set of names for look, inventory and inspect, including duplicates."""
        items = [*visible, *self.inventory]
        return {item.id: name for item, name in zip(items, display_names(items))}

    def resolve_item(self, action, target, world, *, after_walk=False):
        if after_walk:
            # The walk stores the chosen instance. Never redirect to a newly renumbered peer.
            for item in self.visible_items(world, INTERACTION_RADIUS):
                if item.id == target:
                    return item
            return ActionResult("denied", "到达后找不到原来的物品，请重新 look。")

        visible = self.visible_items(world, self.look_radius)
        names = self.item_names(visible)
        if action == "eat":
            candidates = [item for item in self.inventory if isinstance(item, Food)]
        elif action == "inspect":
            candidates = [*visible, *self.inventory]
        else:
            candidates = visible

        for item in candidates:
            if names[item.id] == target:
                return item
        matches = [item for item in candidates if " ".join(item.name.split()) == target]
        if len(matches) == 1:
            return matches[0]
        if matches:
            if action == "eat" and len({item.code for item in matches}) == 1:
                return matches[0]
            options = "、".join(f"{action} {names[item.id]}" for item in matches)
            return ActionResult("denied", f"有多件同名物品，请选择：{options}")

        # Keep legacy map commands and store codes usable without advertising them.
        for item in candidates:
            if item.matches(target) or (action == "eat" and item.code == target):
                return item
        if action == "get" and any(target in (i.name, i.id, names[i.id]) for i in self.inventory):
            return ActionResult("unchanged", "这件物品已经在背包里。")
        if action == "eat":
            return ActionResult("denied", f"背包里没有可食用的 {target}。用 inventory 查看食物。")
        return ActionResult("denied", f"找不到物品 {target}。请用 look 或 inventory 查看名称。")

    def interact(self, action: str, world: "WorldMap", item_id: str | None = None, *, after_walk=False) -> ActionResult:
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
            return ActionResult("denied", f"请输入 {action} 物品名。")

        item = self.resolve_item(action, " ".join(item_id.split()), world, after_walk=after_walk)
        if isinstance(item, ActionResult):
            return item
        if action == "inspect":
            names = self.item_names(self.visible_items(world, self.look_radius))
            return ActionResult("success", item.inspect(self, world, names[item.id]))
        if (action != "eat" and not self.in_virtual_room(world)
                and dist(self.position, item.transform.base_center) > INTERACTION_RADIUS):
            return ActionResult("denied", "物品超出交互范围。")
        if method is None:
            handler = item.handler(action)
            if handler is None:
                return ActionResult("denied", f"{item.name} 没有动作 {action}。")
            result = handler(self, item, world)
        else:
            result = getattr(item, method)(self, world)
        return result if isinstance(result, ActionResult) else ActionResult("success", result)

    MOVE_USAGE = "用法：move 建筑名，或输入三个有限坐标，例如 move 10 18 0。"

    @staticmethod
    def move_target(words, world: "WorldMap") -> Vector3 | Building | ActionResult:
        if len(words) != 2:
            return ActionResult("denied", Player.MOVE_USAGE)
        try:
            x, y, z = map(float, words[1].replace(",", " ").replace("，", " ").split())
        except ValueError:
            pass
        else:
            return x, y, z  # move() validates finite coordinates.

        # Unlike enter, the entire argument must match a building, with no room suffix.
        name = " ".join(words[1].split())
        matches = [b for b in world.all_buildings if " ".join(b.name.split()) == name]
        if len(matches) > 1:
            options = "、".join("move " + " ".join(map(str, b.doorway)) for b in matches
                               if b.entrance is not None or b.rooms)
            if not options:
                return ActionResult("denied", f"{name}未设置入口。")
            return ActionResult("denied", f"建筑重名，请按入口坐标选择：{options}")
        building = matches[0] if matches else world.building(name)
        if not building:
            return ActionResult("denied", "找不到这栋建筑。请用 look 查看附近建筑。" + Player.MOVE_USAGE)
        if building.entrance is None and not building.rooms:
            return ActionResult("denied", f"{building.name}未设置入口。")
        return building

    def execute(self, command: str, world: "WorldMap") -> str:
        return self.execute_local(command, world).result

    def execute_local(self, command: str, world: "WorldMap", *, sampled=False) -> ActionResult:
        if not sampled:
            self.advance(world, monotonic())
        target = self._approach_target(command, world)
        if isinstance(target, ActionResult):
            return target
        if isinstance(target, Item):
            verb = command.split()[0]
            return self.move(self.beside(target), world, on_arrival=f"{verb} {target.id}")
        if target is not None and target != self.position:
            return self.move(target, world, on_arrival=command)
        result = self._execute_at_position(command, world)
        if result.status == "completed" and self._walk and command.split()[0].lower() not in ("say", "status"):
            self._walk = None
        return result

    def _execute_at_position(self, command: str, world: "WorldMap", *, after_walk=False) -> ActionResult:
        words = command.split(maxsplit=1)
        action = words[0].lower() if words else ""
        if action == "say":
            return self.say(words[1] if len(words) == 2 else "")
        if action == "listen" and len(words) == 1:
            return ActionResult("success", self.listen())
        if action == "look" and len(words) == 1:
            return ActionResult("success", self.look(world))
        if action == "rooms":
            args = command.split()[1:]
            if not args and self.room_id is not None:
                args = [self.location_id]
            if not args:
                return ActionResult("denied", "用法：rooms 建筑名")
            destination = self.resolve_building(args, world)
            if isinstance(destination, ActionResult):
                return destination
            building, extra = destination
            if extra:
                return ActionResult("denied", "用法：rooms 建筑名")
            name, _ = world.entry_names(building, building.rooms[0])
            directory = room_directory(building)
            return ActionResult("success", f"{building.name}｜{directory}\n进入：enter {name} 房间名或ID")
        if action == "status" and len(words) == 1:
            return self.walk_status()
        if action == "stop" and len(words) == 1:
            if not self.walking:
                return ActionResult("unchanged", "当前没有步行任务。")
            self._walk = None
            return ActionResult("completed", f"已停在 {format_coords(self.position)}。")
        if action == "enter":
            return self.enter(command.split()[1:], world, after_walk=after_walk)
        if action == "exit" and len(words) == 1:
            if after_walk and self.room_id is None:
                return ActionResult("completed", "已走出房间。")
            if isinstance(self.current_room(world), SpatialRoom):
                return ActionResult("denied", "尚未走出房间。")
            if self.room_id is None:
                return ActionResult("unchanged", "你已经在室外。")
            world.release_seat(self)
            self._update_position(self.position, world)
            return ActionResult("completed", self.look(world))
        if action == "inventory" and len(words) == 1:
            names = self.item_names(self.visible_items(world, self.look_radius))
            labels = "、".join(i.inventory_label(names[i.id]) for i in self.inventory)
            return ActionResult("success", "背包：" + (labels or "空"))
        if action == "buy":
            return ActionResult("denied", "购买需要在启用支付的多人实验中使用居民钱包。")
        if action == "stand" or action in ITEM_ACTION_METHODS:
            item_id = words[1].strip() if len(words) == 2 else None
            return self.interact(action, world, item_id, after_walk=after_walk)
        if action == "move":
            target = self.move_target(words, world)
            if isinstance(target, ActionResult):
                return target
            if isinstance(target, Building):
                return self.move(target.doorway, world, destination_name=target.name)
            return self.move(target, world)
        if action not in BUILTIN_COMMANDS and len(words) == 2:
            return self.interact(action, world, words[1].strip(), after_walk=after_walk)
        return ActionResult(
            "denied",
            "可用命令：look、rooms 建筑名、say 内容、listen、move 建筑名、move x y z、status、stop、enter 建筑名 [房间名]、exit、inspect 物品名、get 物品名、stand、inventory、eat 物品名。",
        )

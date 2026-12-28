"""Plan each command, then recheck its target when the player arrives."""

from math import dist
from time import monotonic
from typing import TYPE_CHECKING

from ..actions import BUILTIN_COMMANDS, ActionResult
from ..item import Item
from ..places.building import Building
from ..places.room import SpatialRoom
from ..prefabs import room_directory
from ..prefabs.classroom import ClassSession
from ..transform import Vector3, format_coords
from .look import describe_residents, inspect_target
from .targets import (
    INTERACTION_RADIUS,
    move_target,
    resolve_building,
    resolve_entry,
    resolve_item,
)

if TYPE_CHECKING:
    from ...world_map import WorldMap

ITEM_ACTION_METHODS = {"get": "pickup", "eat": "eat"}
# Include the scene even if a destination, seat or class is unavailable.
SCENE_ACTIONS = {
    "move", "stop", "status", "enter", "exit", "wake", "sit", "stand", "get",
    "teach", "work", "attend", "leave_activity", "listen",
}


def execute_local(player, command: str, world: "WorldMap", *, sampled=False, residents=None) -> ActionResult:
    """Render the current scene once per reply. Walk outcomes only cache the action itself."""
    if not sampled:
        player.advance(world, monotonic())
    previous = player.state.walk
    result = _execute(player, command, world)
    words = command.split(maxsplit=1)
    action = words[0].lower() if words else ""
    arrived = previous is not None and previous.arrival_pending
    if arrived:
        previous.arrival_pending = False

    message = result.result
    if action != "look" or len(words) != 1:
        if not (arrived or result.status == "walking" or action in SCENE_ACTIONS):
            return result
        if player.position is None:
            return result
        scene = player.look(world)
        message = f"{message}\n{scene}" if message else scene
    if residents is not None:
        message += describe_residents(player, residents)
    return result._replace(result=message)


def _execute(player, command: str, world: "WorldMap") -> ActionResult:
    target = _approach_target(player, command, world)
    if isinstance(target, ActionResult):
        return target
    if isinstance(target, Item):
        verb = command.split()[0]
        return player.move(player.beside(target), world, on_arrival=f"{verb} {target.id}")
    if target is not None and target != player.position:
        return player.move(target, world, on_arrival=command)
    result = execute_at_position(player, command, world)
    if result.status == "completed" and player.state.walk and command.split()[0].lower() not in ("say", "status"):
        player.state.walk = None
    return result


def _approach_target(player, command: str, world: "WorldMap") -> Vector3 | Item | ActionResult | None:
    """Find the point to walk to before performing a physical interaction."""
    room = player.current_room(world)
    words = command.split()
    action = words[0].lower() if words else ""
    bed = player.state.bed
    if action == "sleep" and len(words) == 1:
        return ActionResult("denied", "用法：sleep 床名。用 status 查看床位。")
    if bed and action not in ("wake", "look", "status", "inventory", "inspect", "rooms", "listen"):
        if action == "sleep":
            return ActionResult("unchanged", f"你已经在{bed.name}上睡觉了。用 wake 起床。")
        return ActionResult("denied", f"你正在{bed.name}上睡觉，请先用 wake 起床。")
    if player.walking and action not in ("look", "rooms", "listen", "say", "inventory", "inspect", "move", "status", "stop"):
        return ActionResult("denied", "正在步行，请到达后再操作，或用 stop 原地停下。")
    virtual = room is not None and not isinstance(room, SpatialRoom)
    if action == "write" and room and room.get_items(type="blackboard") and words[1:2] == ["黑板"]:
        return None
    if virtual and action != "enter":
        return None
    if action == "exit" and len(words) == 1 and room:
        return world.building(player.location_id).doorway
    if action == "enter":
        destination = resolve_entry(words[1:], world)
        if isinstance(destination, ActionResult):
            return destination
        building, requested = destination
        if requested is room:
            return None
        if virtual and player.location_id != building.id:
            return None
        return requested.entry_point if isinstance(requested, SpatialRoom) else building.doorway
    if len(words) >= 2 and (action == "get" or action not in BUILTIN_COMMANDS):
        item = resolve_item(player, action, " ".join(words[1:]), world)
        if isinstance(item, ActionResult):
            return item
        if action != "get" and not item.handler(action):
            return ActionResult("denied", f"{item.name} 没有动作 {action}。")
        if dist(player.position, item.transform.base_center) > INTERACTION_RADIUS:
            obstacle = (item.pickup_obstacle(world) if action == "get"
                        else item.approach_obstacle(action, player, world))
            return obstacle or item
    return None


def interact(player, action: str, world: "WorldMap", target_name: str | None = None, *, after_walk=False) -> ActionResult:
    if action == "stand":
        if target_name:
            return ActionResult("denied", "起身请直接输入 stand。")
        seat = player.state.seat
        if seat is None:
            return ActionResult("unchanged", "你已经站着了。")
        world.leave_position(player)
        return ActionResult("completed", f"你从{seat.name}上站起来了。")

    if action == "inspect":
        if not target_name:
            return ActionResult("denied", "用法：inspect 物品名或建筑名。")
        return inspect_target(player, " ".join(target_name.split()), world)

    method = ITEM_ACTION_METHODS.get(action)
    if not target_name:
        return ActionResult("denied", f"请输入 {action} 物品名。")

    item = resolve_item(player, action, " ".join(target_name.split()), world, after_walk=after_walk)
    if isinstance(item, ActionResult):
        return item
    if (action != "eat" and not player.in_virtual_room(world)
            and dist(player.position, item.transform.base_center) > INTERACTION_RADIUS):
        return ActionResult("denied", "物品超出交互范围。")
    if method is None:
        handler = item.handler(action)
        if handler is None:
            return ActionResult("denied", f"{item.name} 没有动作 {action}。")
        result = handler(player, item, world)
    else:
        result = getattr(item, method)(player, world)
    return result if isinstance(result, ActionResult) else ActionResult("success", result)


def execute_at_position(player, command: str, world: "WorldMap", *, after_walk=False) -> ActionResult:
    words = command.split(maxsplit=1)
    action = words[0].lower() if words else ""
    if action == "say":
        return player.say(words[1] if len(words) == 2 else "")
    if action == "listen" and len(words) == 1:
        return ActionResult("success", player.listen())
    if action == "look" and len(words) == 1:
        return ActionResult("success", player.look(world))
    if action == "rooms":
        args = command.split()[1:]
        if args:
            destination = resolve_building(args, world)
            if isinstance(destination, ActionResult):
                return destination
            building, extra = destination
            if extra:
                return ActionResult("denied", "用法：rooms 建筑名")
        elif player.room_id is not None:
            building = world.building(player.location_id)
        else:
            return ActionResult("denied", "用法：rooms 建筑名")
        name, _ = world.entry_names(building, building.rooms[0])
        directory = room_directory(building)
        return ActionResult("success", f"{name}｜{directory}\n进入：enter {name} 房间名")
    if action == "wake" and len(words) == 1:
        bed = player.state.bed
        if not bed:
            return ActionResult("unchanged", "你已经醒着了。")
        world.wake(player)
        result = ActionResult.physical(f"你醒来并离开了{bed.name}。", "wake")
        player.state.last_wake_id = result.physical_event["event_id"]
        return result
    if action == "attend" and len(words) == 1:
        return ClassSession.attend(player, world)
    if action == "write" and len(words) == 2:
        target, *text = words[1].split(maxsplit=1)
        room = player.current_room(world)
        if target == "黑板" and room and room.get_items(type="blackboard"):
            return ClassSession.write(player, world, text[0].strip() if text else "")
    if action == "leave_activity" and len(words) == 1:
        activity = world.activities.leave(player)
        if not activity:
            return ActionResult("unchanged", "当前没有参加活动。")
        return ActionResult("completed", f"已结束{activity.role(player)}。")
    if action == "status" and len(words) == 1:
        return player.state.status(include_description=False)
    if action == "stop" and len(words) == 1:
        if not player.walking:
            return ActionResult("unchanged", "当前没有步行任务。")
        player.state.walk = None
        return ActionResult("completed", f"已停在 {format_coords(player.position)}。")
    if action == "enter":
        return player.enter(command.split()[1:], world, after_walk=after_walk)
    if action == "exit" and len(words) == 1:
        return player.exit(world, after_walk=after_walk)
    if action == "inventory" and len(words) == 1:
        names = player.item_names(player.visible_items(world, player.look_radius))
        labels = "、".join(i.inventory_label(names[i.id]) for i in player.inventory)
        return ActionResult("success", "背包：" + (labels or "空"))
    if action == "buy":
        return ActionResult("denied", "购买需要在启用支付的多人实验中使用居民钱包。")
    if action in ("stand", "inspect") or action in ITEM_ACTION_METHODS:
        target_name = words[1].strip() if len(words) == 2 else None
        return interact(player, action, world, target_name, after_walk=after_walk)
    if action == "move":
        target = move_target(words, world)
        if isinstance(target, ActionResult):
            return target
        if isinstance(target, Building):
            return player.move(target.doorway, world, destination_name=target.name + "入口")
        if isinstance(target, list):
            if player.in_virtual_room(world):
                return ActionResult("denied", "请先用 exit 离开当前建筑。")
            for surface in sorted(target, key=lambda s: s.distance_to(player.position)):
                for point in world.navigation.surface_points(surface, player.position):
                    if world.spatial_room_at(point):
                        continue
                    result = player.move(point, world, destination_name=surface.label)
                    if result.status != "denied":
                        return result
            return ActionResult("denied", f"{words[1]}范围内没有可步行到达的落点。")
        return player.move(target, world)
    if action not in BUILTIN_COMMANDS and len(words) == 2:
        return interact(player, action, world, words[1].strip(), after_walk=after_walk)
    return ActionResult(
        "denied",
        "可用命令：look、rooms 建筑名、say 内容、listen、move 建筑名、地表名或地表类型、move x y z、status、stop、enter 建筑名 [房间名]、exit、inspect 物品名或建筑名、get 物品名、stand、inventory、eat 食物名、sleep 床名、wake、teach 讲台、attend、leave_activity。",
    )

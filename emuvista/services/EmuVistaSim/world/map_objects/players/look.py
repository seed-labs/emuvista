"""Text descriptions of the current room or nearby outdoor scene."""

from collections import Counter
from math import dist
from typing import TYPE_CHECKING

from ..actions import ActionResult
from ..item import Item
from ..places.building import Building
from ..places.road import Road
from ..places.room import SpatialRoom
from ..places.surface import Surface
from ..transform import format_coords
from .targets import building_labels, entry_options, match_item

if TYPE_CHECKING:
    from ...world_map import WorldMap


def inspect_target(player, target: str, world: "WorldMap") -> ActionResult:
    """Inspect what look or inventory exposes without moving the player."""
    if player.current_room(world):
        visible = player.visible_items(world, player.look_radius)
        buildings = [world.building(player.location_id)]
    else:
        nearby = world.nearby_objects(player.position, player.look_radius)
        visible = [obj for _, _, obj in nearby if isinstance(obj, Item)]
        buildings = [obj for _, _, obj in nearby if isinstance(obj, Building)]

    names = player.item_names(visible)
    item = match_item("inspect", target, [*visible, *player.inventory], names)
    if isinstance(item, ActionResult):
        return item
    if item is not None:
        return ActionResult("success", item.inspect(player, world, names[item.id]))

    visible_ids = {b.id for b in buildings}
    labels = {name: b for name, b in building_labels(world).items() if b.id in visible_ids}
    building = labels.get(target)
    if building is None:
        matches = [(label, b) for label, b in labels.items() if " ".join(b.name.split()) == target]
        if matches:
            options = "、".join(f"inspect {label}（{dist(player.position, b.doorway):.1f} {world.unit}）"
                               for label, b in matches)
            return ActionResult("denied", f"建筑重名，请选择：{options}")
        return ActionResult("denied", "找不到可见的物品或建筑。请用 status 或 inventory 查看名称。")

    lines = [target, building.description or "暂无描述。"]
    if building.owner != "public":
        lines.append(f"所有者：{building.owner}")
    if building.entrance is not None:
        lines.append(f"入口：{format_coords(building.entrance)}")
    lines.append(f"距离：{dist(player.position, building.doorway):.1f} {world.unit}")
    lines.append(entry_options(building, world))
    return ActionResult("success", "\n".join(lines))


def describe_residents(player, residents) -> str:
    """Add the same multiplayer context to manual and automatic observations."""
    lines = []
    if player.room_id is not None:
        others = [p.name for p in residents if p is not player
                  and (p.location_id, p.room_id) == (player.location_id, player.room_id)]
        lines.append("同室居民：" + ("、".join(others) or "无"))
    listeners = [p.name for p in residents if p.can_hear(player)]
    lines.append("能听到你说话的人：" + ("、".join(listeners) or "无"))
    return "\n" + "\n".join(lines)


def look(player, world: "WorldMap") -> str:
    if player.position is None:
        raise ValueError("玩家尚未定位。")
    seat = player.state.seat
    posture = [f"你正坐在{seat.name}上。"] if seat else []
    if activity := player.state.session:
        posture.append(f"你正在{activity.role(player)}。用 leave_activity 结束。")
    if world.activities.income and (wages := world.activities.income.status(player)):
        posture.append(wages)
    if bed := player.state.bed:
        posture.append(f"你正在{bed.name}上睡觉。用 wake 起床。")
    room = player.current_room(world)
    if room:
        building = world.building(player.location_id)
        name, destination = world.entry_names(building, room)
        lines = [f"当前房间：{name} / {destination}"]
        if building.owner != "public":
            lines.append(f"所有者：{building.owner}")
        if isinstance(room, SpatialRoom):
            lines.append(
                f"空间房间｜坐标 {format_coords(player.position)} {world.unit}｜"
                f"范围 {format_coords(room.bounds_min)} 至 {format_coords(room.bounds_max)}"
            )
        lines.extend(posture)
        if activity := world.activities.in_room(room):
            lines.append(activity.describe())
        if room.description:
            lines.append(room.description)
        residents = [f"{item.name} {item.owner}" for item in room.items
                     if item.type == "bed" and item.owner != "public"]
        if residents:
            lines.append("床位归属：" + "、".join(residents))
        visible = player.visible_items(world, player.look_radius)
        names = player.item_names(visible)
        items = "、".join(item.label(world, names[item.id]) for item in visible)
        lines.extend([f"室内物品：{items or '无'}", entry_options(building, world), "离开建筑：exit"])
        return "\n".join(lines)
    place = world.place_at(player.position)
    nearby = world.nearby_objects(player.position, player.look_radius)
    names = player.item_names([obj for _, _, obj in nearby if isinstance(obj, Item)])
    region = next((obj for distance, _, obj in reversed(nearby)
                   if isinstance(obj, Surface) and distance == 0 and obj.contains(player.position[:2])), None)
    region = world.ground_at(player.position) or region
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
        [f"坐标 {format_coords(player.position)} {world.unit}", f"周围 {player.look_radius:g} {world.unit}："]
    )
    # OSM splits roads at every bend. Keep only the nearest segment per name in the text.
    labels = building_labels(world)
    building_names = {b.id: name for name, b in labels.items()}
    road_counts = Counter(obj.name for _, _, obj in nearby if isinstance(obj, Road))
    for distance, kind, obj in nearby:
        if isinstance(obj, Surface):
            if distance == 0 and obj.contains(player.position[:2]):
                location = "所在区域"
            else:
                point = tuple(round(v, 2) for v in obj.nearest_point(player.position))
                location = f"最近点 {format_coords(point)}｜距离 {distance:.1f} {world.unit}"
            area = f"｜用地约 {obj.area:,.0f} m²" if kind == "场所" else ""
            # A building can share its name with the surrounding site.
            target = obj.type_label if obj.label in labels else obj.label
            lines.append(f"{kind} · {obj.label}｜{location}{area}｜move {target}")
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
            label = building_names[obj.id]
            if obj.owner != "public":
                label += f"｜所有者 {obj.owner}"
            location = entry_options(obj, world)
            if obj.entrance is not None:
                location = f"入口 {format_coords(obj.entrance)}｜{location}"
        else:
            label = obj.label(world, names[obj.id])
            location = f"底面中心 {format_coords(obj.transform.base_center)}"
        lines.append(f"{kind} · {label}｜{location}｜最近距离 {distance:.1f} {world.unit}")
    if not nearby:
        lines.append("范围内没有道路、建筑、物品或地表。")
    return "\n".join(lines)

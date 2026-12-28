"""Resolve map names and item labels for commands, including delayed interactions."""

from typing import TYPE_CHECKING

from ..actions import ActionResult
from ..identifiers import display_name, display_names
from ..places.building import Building
from ..places.room import Room
from ..places.surface import Surface
from ..prefabs.items import Food
from ..transform import Vector3

if TYPE_CHECKING:
    from ...world_map import WorldMap

INTERACTION_RADIUS = 1.5
MOVE_USAGE = "用法：move 建筑名、地表名或地表类型，也可用 move 10 18 0 指定坐标。"


def building_labels(world):
    buildings = world.all_buildings
    return dict(zip(display_names(buildings), buildings))


def entry_options(building: Building, world: "WorldMap") -> str:
    name = display_name(building, world.all_buildings)
    if not building.rooms:
        if building.entrance is None:
            return "室内未开放，未设置入口"
        return "室内未开放，仅可到门口：move " + name
    if len(building.rooms) > 6:
        return f"共 {len(building.rooms)} 个房间，查看目录：rooms {name}"
    return "可进入：" + "、".join(
        f"enter {name} {label}" for label in display_names(building.rooms)
    )


def resolve_building(args: list[str], world: "WorldMap") -> tuple[Building, str] | ActionResult:
    labels = building_labels(world)
    # Match the longest building name first, including names containing spaces.
    for end in range(len(args), 0, -1):
        name = " ".join(args[:end])
        if building := labels.get(name):
            if not building.rooms:
                return ActionResult("denied", f"{name}｜{entry_options(building, world)}")
            return building, " ".join(args[end:])
        options = [label for label, b in labels.items() if " ".join(b.name.split()) == name]
        if options:
            return ActionResult("denied", "建筑重名，请选择：" + "、".join(options))
    return ActionResult("denied", "找不到这栋建筑。请核对建筑名称。")


def resolve_entry(args: list[str], world: "WorldMap") -> tuple[Building, Room] | ActionResult:
    """Resolve the same destination before walking, on arrival and for shop refreshes."""
    if not args:
        return ActionResult("denied", "用法：enter 建筑名 [房间名]。用 rooms 建筑名 查看房间。")
    destination = resolve_building(args, world)
    if isinstance(destination, ActionResult):
        return destination
    building, room_name = destination
    if not room_name and len(building.rooms) == 1:
        return building, building.rooms[0]
    rooms = dict(zip(display_names(building.rooms), building.rooms))
    room = rooms.get(room_name)
    if room is None:
        return ActionResult("denied", f"请选择有效房间。{entry_options(building, world)}")
    return building, room


def move_target(words, world: "WorldMap") -> Vector3 | Building | list[Surface] | ActionResult:
    if len(words) != 2:
        return ActionResult("denied", MOVE_USAGE)
    try:
        x, y, z = map(float, words[1].replace(",", " ").replace("，", " ").split())
    except ValueError:
        pass
    else:
        return x, y, z  # move() validates finite coordinates.

    # Unlike enter, the entire argument must match a building, with no room suffix.
    name = " ".join(words[1].split())
    labels = building_labels(world)
    if building := labels.get(name):
        if building.entrance is None and not building.rooms:
            return ActionResult("denied", f"{building.name}未设置入口。")
        return building

    options = [f"move {label}" for label, b in labels.items() if " ".join(b.name.split()) == name]
    if options:
        return ActionResult("denied", "建筑重名，请选择：" + "、".join(options))

    surfaces = [*(world.ground_surfaces or ()), *(world.sites or ())]
    named = [s for s in surfaces if s.name and " ".join(s.name.split()) == name]
    if named:
        return named
    kinds = [s for s in surfaces if name in (s.type, s.type_label, *s.sport_labels)]
    return kinds or ActionResult("denied", "找不到这个地点。" + MOVE_USAGE)


def resolve_item(player, action, target, world, *, after_walk=False):
    if after_walk:
        # The walk stores the chosen instance. Never redirect to a newly renumbered peer.
        for item in player.visible_items(world, INTERACTION_RADIUS):
            if item.id == target:
                return item
        return ActionResult("denied", "到达后找不到原来的物品，请核对现场物品。")

    visible = player.visible_items(world, player.look_radius)
    names = player.item_names(visible)
    if action == "eat":
        candidates = [item for item in player.inventory if isinstance(item, Food)]
    elif action == "inspect":
        candidates = [*visible, *player.inventory]
    else:
        candidates = visible

    match = match_item(action, target, candidates, names)
    if match is not None:
        return match
    if action == "get" and any(target in (i.name, names[i.id]) for i in player.inventory):
        return ActionResult("unchanged", "这件物品已经在背包里。")
    if action == "eat":
        return ActionResult("denied", "背包里没有这种食物。用 inventory 查看食物。")
    return ActionResult("denied", "找不到物品。请用 status 或 inventory 查看名称。")


def match_item(action, target, candidates, names):
    """Preserve ambiguous item choices, returning None only when no item matches."""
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

    return None

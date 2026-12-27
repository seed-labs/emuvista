"""Generate an independent playable world from a geographic base and a scenario."""

from collections import Counter
from math import dist
from pathlib import Path
from tempfile import TemporaryDirectory

from ...world.map_objects import (
    CashRegister,
    Classroom,
    Dormitory,
    Item,
    Room,
    Supermarket,
    Surface,
)
from ...world.world_map import WorldMap
from .base import MapBase
from .premises import furnish


def setup_entrances(world: WorldMap, buildings) -> None:
    """补齐室外入口，保留手工设置的门。入口是模拟交互点。"""
    if not buildings:
        return
    nav = world.navigation
    used = {b.entrance for b in world.all_buildings if b.entrance is not None}
    for building in buildings:
        if building.entrance is not None:
            if not nav.route(world.player.position, building.entrance):
                raise ValueError(f"{building.name} 指定的入口不可达。")
            continue
        outline = building.outline_xy()
        shape = Surface(building.id, "building", outline)
        xs, ys = zip(*outline)
        left, right, bottom, top = min(xs), max(xs), min(ys), max(ys)

        # Bound the search by the closest road to the building centre. A road
        # farther by > 2*d cannot win at any candidate within d of the centre.
        origin = building.transform.base_center
        distances = [(r.distance_to(origin, round_caps=True), r) for r in world.roads]
        nearest = min((d for d, _ in distances), default=0)

        # 寻路按轴对齐包围盒避障。若相邻建筑遮挡了整圈候选点，再向外找。
        for offset in range(1, 33):
            candidates = []
            for t in (0.5, 0.2, 0.8):
                x = round(left + t * (right - left))
                y = round(bottom + t * (top - bottom))
                candidates.extend([(round(left) - offset, y, 0), (round(right) + offset, y, 0),
                                   (x, round(bottom) - offset, 0), (x, round(top) + offset, 0)])
            free = [p for p in candidates if p not in used and nav.free(p[:2])]
            if not free:
                continue
            limit = nearest + 2 * max(dist(origin, p) for p in free)
            roads = [r for d, r in distances if d <= limit]

            def score(point, shape=shape, roads=roads):
                road_distance = min((r.distance_to(point, round_caps=True) for r in roads), default=0)
                return shape.distance_to(point) + road_distance

            for point in sorted(free, key=score):
                if nav.route(world.player.position, point):
                    building.entrance = point
                    used.add(point)
                    break
            if building.entrance is not None:
                break
        else:
            raise ValueError(f"{building.name} 周围没有可达入口，请手工指定。")


def setup_dormitories(world: WorldMap):
    """根据 OSM 和模型补全的用途、层数及地图轮廓，生成无人入住的模拟宿舍。"""
    count = 0
    for building in world.all_buildings:
        profile = building.building_profile or {}
        if profile.get("building_type") != "dormitory" or not building.footprint:
            continue
        count += 1
        if building.rooms:
            continue
        # 仿真规模控制在每层 12 间以内，一楼为公共空间留出约三分之一。
        area = Surface(building.id, "building", building.outline_xy()).area
        typical = max(1, min(12, round(area / 50)))
        counts = [max(1, round(typical * 2 / 3))] + [typical] * (profile.get("levels", 1) - 1)
        dorm = Dormitory(building)
        dorm.generate_rooms(rooms_per_floor=counts, beds_per_room=4)
        for name in ("大厅", "宿管室", "洗衣房"):
            dorm.add_room(name, floor=1)
    return count


def setup_classrooms(world: WorldMap, plans: dict | None = None, *, include_defaults=False):
    """默认按楼名识别空教学楼，也可显式指定建筑 ID 或唯一楼名。"""
    if plans is not None and not isinstance(plans, dict):
        raise TypeError("教室配置需要按楼栋保存或提供通用模板。")
    defaults_for = [b for b in world.all_buildings
                    if not b.rooms and ("教学楼" in b.name or "教学大楼" in b.name)]
    if plans is None or plans.keys() & Classroom.PLAN_FIELDS:
        # OSM 的 university 也包括院系办公楼、科研楼等。
        defaults = plans or {}
        plans = {b.id: defaults for b in defaults_for}
        if defaults and not plans:
            raise ValueError("没有可套用模板的空教学楼。请在生成底图时传入 --classrooms，或按建筑 ID 指定教室。")
    targets = list(teaching_buildings(world, plans))
    if include_defaults:
        explicit = {b.id for b, _ in targets}
        targets.extend((b, {}) for b in defaults_for if b.id not in explicit)
    selected = []
    for building, plan in targets:
        classroom = Classroom(building)
        if include_defaults and isinstance(plan, dict) and plan:
            # Merge per-room choices into the floor template before creating any rooms.
            if not plan.keys() & Classroom.PLAN_FIELDS:
                plan = {"rooms": plan}
            if "rooms" in plan and "rooms_per_floor" not in plan:
                plan = {"rooms_per_floor": classroom.template["rooms_per_floor"], **plan}
        if not isinstance(plan, dict) or plan.keys() - Classroom.PLAN_FIELDS:
            raise ValueError(f"{building.name} 的配置只能包含 rooms_per_floor、rooms、seats 和 teacher。")
        try:
            classroom.generate_rooms(**plan)
        except ValueError as exc:
            raise ValueError(f"{building.name}：{exc}") from exc
        selected.append(building)
    return selected


def teaching_buildings(world: WorldMap, plans: dict):
    """按 ID 或唯一楼名定位建筑，拒绝同一栋楼的重复配置。"""
    selected = set()
    for key, plan in plans.items():
        building = world.building(key)
        if building is None:
            matches = [b for b in world.all_buildings if b.name == key]
            if not matches:
                raise ValueError(f"找不到教学楼 {key!r}，请检查建筑 ID 或名称。")
            if len(matches) > 1:
                raise ValueError(f"有多栋建筑名为 {key!r}，请改用建筑 ID：{', '.join(b.id for b in matches)}")
            building = matches[0]
        if building.id in selected:
            raise ValueError(f"{building.name} 的教室配置重复。")
        selected.add(building.id)
        yield building, plan


def check_text(value, limit):
    if not isinstance(value, str) or not value.strip() or not value.isprintable() or len(value) > limit:
        raise ValueError(f"名称或描述需要 1 至 {limit} 个可打印字符。")
    return value


def setup_housing(world, plans, residents):
    """按建筑 OSM ID 查找宿舍，校验并应用床位分配、私人物品和寝室描述。"""
    pending = set(residents)
    if not isinstance(plans, dict) or not plans:
        raise ValueError("需要按建筑 ID 保存室内标注。")
    for key, plan in plans.items():
        building = world.building(key)
        if not building or (building.building_profile or {}).get("building_type") != "dormitory" or not building.rooms:
            raise ValueError(f"{key} 没有已生成的宿舍，请检查建筑用途和层数。")
        if not isinstance(plan, dict) or not all(isinstance(plan.get(k), dict) for k in ("assignments", "descriptions")):
            raise ValueError(f"{key} 的住宿方案格式有误。")
        dorm = Dormitory(building)
        try:
            for number, text in plan["descriptions"].items():
                dorm.get_room(number).description = check_text(text, 160)
            for resident, assignment in plan["assignments"].items():
                if resident not in pending:
                    raise ValueError(f"未知或重复分配的居民：{resident}")
                if not isinstance(assignment, dict) or set(assignment) != {"room", "bed", "item"}:
                    raise ValueError(f"{resident} 的床位标注有误。")
                number, bed = assignment["room"], assignment["bed"]
                if not isinstance(number, str) or not number.isdecimal():
                    raise ValueError(f"{resident} 的房号应为数字字符串。")
                dorm.assign(number, resident, bed=bed)
                room = dorm.get_room(number)
                item_id = f"{key}.{number}.personal_{bed}"
                name = check_text(assignment["item"], 30)
                item = Item(id=item_id, name=name, type="personal", pickable=True, owner=resident)
                room.add_item(item)
                pending.remove(resident)
        except KeyError as exc:
            raise ValueError(f"{building.name} 的房间或床位不存在：{exc}") from exc
    if pending:
        raise ValueError("缺少住宿安排：" + "、".join(sorted(pending)))


def setup_building_names(world: WorldMap) -> None:
    """只为重名建筑编号，按 OSM ID 排序，保留底图已有的独立名称。"""
    counts = Counter(b.name for b in world.all_buildings)
    used = set(counts)
    for building in sorted(world.all_buildings, key=lambda b: b.id):
        name = building.name
        if counts[name] > 1:
            number = 1
            while f"{name}（{number}）" in used:
                number += 1
            building.name = f"{name}（{number}）"
            used.add(building.name)


def setup_supermarket(world, key, *, owner, products, entrance=None):
    shop = world.building(key)
    if shop is None:
        raise ValueError(f"找不到超市 {key}。")
    if entrance is not None:
        side, fraction = entrance
        if not 0 <= fraction <= 1 or side not in ("east", "west", "north", "south"):
            raise ValueError("超市入口需要方位和 0 到 1 的位置比例。")
        xs, ys = zip(*shop.outline_xy())
        x = round(min(xs) + fraction * (max(xs) - min(xs)))
        y = round(min(ys) + fraction * (max(ys) - min(ys)))
        shop.entrance = {
            "east": (round(max(xs)) + 1, y, 0), "west": (round(min(xs)) - 1, y, 0),
            "north": (x, round(max(ys)) + 1, 0), "south": (x, round(min(ys)) - 1, 0),
        }[side]
    shop.add_room(Room(id="sales_floor", name="营业厅",
                       items=[CashRegister(id="checkout", name="收银台", code="checkout")]))
    market = Supermarket(shop, owner=owner)
    for code, product in products.items():
        market.add_product(code, **product)


def build_map(base: MapBase, *, premises=None, interiors=None, housing=None, residents=(), classrooms=None,
              include_default_classrooms=False, supermarkets=None, spawn_road=None,
              unique_names=False, all_entrances=False, floor_defaults=None, output=None) -> WorldMap:
    """Build a fresh world. Only the output file is replaced, after successful generation."""
    world = base._new_world(premises)
    for key, levels in (floor_defaults or {}).items():
        building = world.building(key)
        if building is None or type(levels) is not int or levels < 1:
            raise ValueError(f"请检查建筑 {key} 及其默认层数。")
        building.building_profile = {"levels": levels, **(building.building_profile or {})}
    if spawn_road is not None:
        road = next((r for r in world.roads if r.id == spawn_road), None)
        if road is None:
            raise ValueError(f"找不到出生路段 {spawn_road}。")
        world.player.teleport(road.midpoint, world)
        if not world.navigation.free(road.midpoint[:2]):
            raise ValueError(f"出生路段 {spawn_road} 的中点被建筑遮挡。")
    for key, rooms in (interiors or {}).items():
        building = world.building(key)
        if building is None:
            raise ValueError(f"找不到配置室内空间的建筑 {key}。")
        furnish(building, rooms)
    setup_dormitories(world)
    setup_classrooms(world, classrooms, include_defaults=include_default_classrooms)
    if unique_names:
        setup_building_names(world)
    if housing is not None:
        setup_housing(world, housing, residents)
    for key, spec in (supermarkets or {}).items():
        setup_supermarket(world, key, **spec)
    setup_entrances(world, [b for b in world.all_buildings if all_entrances or b.rooms])
    if output is not None:
        target = Path(output).expanduser().resolve()
        target.parent.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(dir=target.parent) as directory:
            staged = Path(directory) / target.name
            world.save(staged)
            staged.replace(target)
    return world

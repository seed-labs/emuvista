#!/usr/bin/env python3
"""玉泉校区定制示例。为本实验的居民分配宿舍，设置教室、超市和出生点。"""

import argparse
import json
import sys
from collections import Counter
from pathlib import Path
from tempfile import TemporaryDirectory

HERE = Path(__file__).resolve().parent
DEFAULT_MAP = HERE / "map.json"
sys.path.insert(0, str(HERE.parents[1]))
PERSONAS = HERE / "personas.json"

from emuvista.services.EmuVistaSim.world.map_objects import (
    CashRegister,
    Classroom,
    Dormitory,
    Item,
    Room,
    Supermarket,
)
from emuvista.services.EmuVistaSim.world.map_objects.assets import read_object
from emuvista.services.EmuVistaSim.world.world_map import WorldMap
from examples.H40_build_map_from_realworld import build_map

# 底图已生成空寝室和家具。这里只调整 32 舍的三间寝室并分配床位。
HOUSING = {
    "osm_way_252081317": {
        "assignments": {
            "Alice": {"room": "301", "bed": 1, "item": "计算机网络教材"},
            "Bob": {"room": "301", "bed": 2, "item": "篮球"},
            "Carol": {"room": "302", "bed": 1, "item": "吉他"},
            "Dave": {"room": "303", "bed": 1, "item": "相机"},
            "Erin": {"room": "303", "bed": 2, "item": "旅行地图"}
        },
        "descriptions": {
            "301": "三楼的四人寝室。书桌沿窗排开，二号床旁留着一块放球的空地。",
            "302": "三楼的四人寝室。窗帘只拉开一半，靠门的书桌边留出了练琴的位置。",
            "303": "三楼的四人寝室。两张书桌拼在窗下，桌面宽得能摊开一整张地图。"
        }
    }
}

# 第五教学大楼。只修改列出的房间和字段，其他设置沿用底图。
CLASSROOMS = {
    "osm_way_288873567": {
        "101": {"name": "计算机网络教室", "teacher": "Alice", "seats": 30},
        "102": {"name": "操作系统教室", "teacher": "Bob"},
    }
}


def setup_classrooms(world: WorldMap, plans: dict) -> None:
    """按楼栋、房号定制已有教室，也兼容建图时的教室模板。"""
    if not plans:
        return
    buildings = [b for b in world.all_buildings if any(Classroom.is_classroom(r) for r in b.rooms)]
    if not buildings:
        # 旧底图没有教室。建图模板直接生成，逐间定制则先补齐默认教室。
        if plans.keys() & Classroom.PLAN_FIELDS or all(
            isinstance(p, dict) and p.keys() <= Classroom.PLAN_FIELDS for p in plans.values()
        ):
            build_map.setup_classrooms(world, plans)
            return
        build_map.setup_classrooms(world)
    if plans.keys() & Classroom.PLAN_FIELDS:
        plans = {b.id: plans for b in buildings}
    for building, plan in build_map.teaching_buildings(world, plans):
        if not isinstance(plan, dict):
            raise TypeError(f"{building.name} 的教室配置应为 JSON 对象。")
        classroom = Classroom(building)
        existing = {room.id for room in building.rooms if Classroom.is_classroom(room)}
        template = not plan or bool(plan.keys() & Classroom.PLAN_FIELDS)
        if template:
            if plan.keys() - Classroom.PLAN_FIELDS:
                raise ValueError(f"{building.name} 的教室模板含有未知字段。")
            if existing and "rooms" not in plan and "rooms_per_floor" not in plan:
                plan = {**plan, "rooms": {number: {} for number in sorted(existing)}}
        else:
            plan = {"rooms": plan}
        for number, options in classroom.room_plans(**plan):
            try:
                if template and number not in existing:
                    classroom.add_room(number, **options)
                else:
                    classroom.update_room(number, **options)
            except (KeyError, ValueError) as exc:
                raise ValueError(f"{building.name} {number}：{exc}") from exc


def setup_supermarket(world: WorldMap) -> None:
    """为求是生活超市设置入口、营业厅、收银台和商品。"""
    shop = world.building("osm_way_529027115")
    if shop is None:
        raise ValueError("找不到求是生活超市，请使用完整的玉泉底图。")

    # 面向智泉路，沿东侧从南向北四分之一处，距寻路包围盒约一米。
    xs, ys = zip(*shop.outline_xy())
    shop.entrance = (round(max(xs)) + 1, round(min(ys) + (max(ys) - min(ys)) / 4), 0)
    if not any(room.id == "sales_floor" for room in shop.rooms):
        shop.add_room(Room(
            id="sales_floor", name="营业厅",
            items=[CashRegister(id="checkout", name="收银台")],
        ))
    market = Supermarket(shop, owner="求是生活超市店主")
    # 只更新本示例管理的商品，保留其他商品和营业厅内的物品。
    for code, name, price, stock, kind in (
        ("water", "瓶装水", 1, 50, None),
        ("milk", "鲜牛奶", 2.5, 20, None),
        ("bread", "全麦面包", 3, 20, "food"),
    ):
        market.checkout.catalog.pop(code, None)
        market.add_product(code, name, price=price, stock=stock, type=kind)


def setup_spawn(world: WorldMap) -> None:
    """将居民和预览玩家的出生点设在智泉路上。"""
    # Sim 从出生路段的中点向两侧分配居民，每人间隔约 2 米。
    road = next((r for r in world.roads if r.id == "road_468226927_11"), None)
    if road is None:
        raise ValueError("找不到智泉路出生点，请使用完整的玉泉底图。")
    world.player.teleport(road.midpoint, world)


def resident_names():
    """只将居民姓名提供给室内标注流程。"""
    return [p["name"] for p in json.loads(PERSONAS.read_text(encoding="utf-8"))["personas"]]


def check_text(value, limit):
    if not isinstance(value, str) or not value.strip() or not value.isprintable() or len(value) > limit:
        raise ValueError(f"名称或描述需要 1 至 {limit} 个可打印字符。")
    return value


def release_housing(world, residents):
    """先腾出名单内居民的床位，保留物品实例以便复用原 ID。"""
    personal = {}
    for building in world.all_buildings:
        if (building.building_profile or {}).get("building_type") != "dormitory":
            continue
        dorm = Dormitory(building)
        for room in building.rooms:
            for bed in room.get_items(type="bed"):
                if bed.owner not in residents or not bed.local_code.startswith("bed_"):
                    continue
                number = bed.local_code.removeprefix("bed_")
                resident = bed.owner
                for spec in dorm.template["bedspace"]:
                    item = room.get_item(f"{spec['type']}_{number}")
                    if item.owner == resident:
                        item.owner = "public"
                item_id = f"{building.id}.{room.id}.personal_{number}"
                for item in room.get_items(type="personal", owner=resident):
                    if item.id == item_id:
                        personal[item_id] = room.remove_item(item_id)
    return personal


def setup_housing(world, plans, residents):
    """按建筑 OSM ID 查找宿舍，校验并应用床位分配、私人物品和寝室描述。"""
    pending = set(residents)
    if not isinstance(plans, dict) or not plans:
        raise ValueError("需要按建筑 ID 保存室内标注。")
    personal = release_housing(world, pending)
    for key, plan in plans.items():
        building = world.building(key)
        if not building or (building.building_profile or {}).get("building_type") != "dormitory" or not building.rooms:
            raise ValueError(f"{key} 没有已生成的宿舍，请检查 H40 底图。")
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
                item = personal.get(item_id) or Item(id=item_id, name=name, type="personal", pickable=True)
                item.name, item.owner = name, resident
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


def customize_map(source=DEFAULT_MAP, target=None, *, annotations=None, classrooms=None):
    source = source.expanduser().resolve()
    target = source if target is None else target.expanduser().resolve()
    annotations = annotations.expanduser() if annotations else None
    classrooms = classrooms.expanduser() if classrooms else None
    protected = (PERSONAS, HERE / "map.example.json", annotations, classrooms)
    if target in {path.resolve() for path in protected if path is not None}:
        raise ValueError("地图输出路径不能覆盖示例地图、居民名单或配置文件。")
    world = WorldMap.load(source)
    setup_classrooms(world, CLASSROOMS if classrooms is None else read_object(classrooms))
    setup_building_names(world)
    setup_supermarket(world)
    plans = HOUSING if annotations is None else read_object(annotations)
    setup_housing(world, plans, resident_names())
    setup_spawn(world)
    build_map.setup_entrances(world, world.all_buildings)
    target.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=target.parent) as directory:
        staged = Path(directory) / target.name
        world.save(staged)
        staged.replace(target)
    print(f"{world.name} · 校园定制地图 → {target}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, default=DEFAULT_MAP, help="输入地图，默认使用脚本目录的 map.json")
    parser.add_argument("--output", type=Path, help="另存为指定文件，默认直接更新输入地图")
    parser.add_argument("--annotations", type=Path, help="外部住宿方案 JSON 文件，结构与 HOUSING 相同")
    parser.add_argument("--classrooms", type=Path, help="替代 CLASSROOMS 的教室定制 JSON，也支持建图模板")
    args = parser.parse_args()
    try:
        customize_map(args.input, args.output, annotations=args.annotations, classrooms=args.classrooms)
    except (OSError, KeyError, TypeError, ValueError) as exc:
        parser.exit(1, f"地图生成失败：{exc}\n")


if __name__ == "__main__":
    main()

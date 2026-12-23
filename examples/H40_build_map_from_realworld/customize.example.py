#!/usr/bin/env python3
"""玉泉校区定制示例。为 E99 的居民分配宿舍，设置超市和出生点。"""

import argparse
import json
import sys
from collections import Counter
from pathlib import Path
from tempfile import TemporaryDirectory

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
E99 = HERE.parents[1] / "experiments/E99_virtual_world_with_agents"

from examples.H40_build_map_from_realworld.build_map import setup_entrances
from emuvista.services.EmuVistaSim.world.map_objects import (
    CashRegister,
    Dormitory,
    Item,
    Room,
    Supermarket,
)
from emuvista.services.EmuVistaSim.world.map_objects.assets.catalog import read_object
from emuvista.services.EmuVistaSim.world.world_map import WorldMap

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


def setup_supermarket(world: WorldMap) -> None:
    """为求是生活超市设置入口、营业厅、收银台和商品。"""
    shop = world.building("osm_way_529027115")
    if shop is None:
        raise ValueError("找不到求是生活超市，请使用完整的玉泉底图。")

    # 东侧的交互入口位于建筑寻路包围盒外，面向智泉路。
    shop.entrance = (208, 412, 0)
    shop.add_room(Room(
        id="sales_floor", name="营业厅",
        items=[CashRegister(id="checkout", name="收银台")],
    ))
    market = Supermarket(shop, owner="求是生活超市店主")
    market.add_product("water", "瓶装水", price=1, stock=50)
    market.add_product("milk", "鲜牛奶", price=2.5, stock=20)
    market.add_product("bread", "全麦面包", type="food", price=3, stock=20)


def setup_spawn(world: WorldMap) -> None:
    """将居民和预览玩家的出生点设在智泉路上。"""
    # Sim 从出生路段的中点向两侧分配居民，每人间隔约 2 米。
    road = next((r for r in world.roads if r.id == "road_468226927_11"), None)
    if road is None:
        raise ValueError("找不到智泉路出生点，请使用完整的玉泉底图。")
    world.player.teleport(road.midpoint, world)


def resident_names():
    """只将居民姓名提供给室内标注流程。"""
    path = E99 / "personas.json"
    return [p["name"] for p in json.loads(path.read_text(encoding="utf-8"))["personas"]]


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
                room.add_item(Item(id=f"{key}.{number}.personal_{bed}", name=check_text(assignment["item"], 30),
                                   type="personal", owner=resident, pickable=True))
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


def customize_map(target, *, base_map, annotations=None):
    if target.resolve() in (base_map.resolve(), E99 / "personas.json") or (
        annotations and target.resolve() == annotations.resolve()
    ):
        raise ValueError("地图输出路径不能覆盖输入文件。")
    world = WorldMap.load(base_map)
    setup_building_names(world)
    setup_supermarket(world)
    plans = HOUSING if annotations is None else read_object(annotations)
    setup_housing(world, plans, resident_names())
    setup_spawn(world)
    setup_entrances(world, world.all_buildings)
    target.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=target.parent) as directory:
        staged = Path(directory) / target.name
        world.save(staged)
        staged.replace(target)
    print(f"{world.name} · 求是生活超市和宿舍 → {target}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-map", type=Path, required=True, help="用 build_map.py 生成的玉泉底图")
    parser.add_argument("--output", type=Path, required=True, help="定制后的地图路径")
    parser.add_argument("--annotations", type=Path, help="外部住宿方案 JSON 文件，结构与 HOUSING 相同")
    args = parser.parse_args()
    target = args.output.expanduser().resolve()
    try:
        customize_map(target, base_map=args.base_map, annotations=args.annotations)
    except (OSError, KeyError, TypeError, ValueError) as exc:
        parser.exit(1, f"地图生成失败：{exc}\n")


if __name__ == "__main__":
    main()

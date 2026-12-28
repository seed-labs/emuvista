"""玉泉场景配置。住宿、教学安排和模拟设施由实验指定。"""

import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
if __name__ == "__main__":
    sys.path.insert(0, str(HERE.parents[1]))

from map.prepare_world_map import export_map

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

# 第五教学大楼。其他房间使用教学楼模板。
CLASSROOMS = {
    "osm_way_288873567": {
        "101": {"name": "计算机网络教室", "teacher": "Alice", "seats": 30},
        "102": {"name": "操作系统教室", "teacher": "Bob"},
    }
}

SCENARIO = {
    "base": HERE.parents[1] / "map/regions/yuquan/base_map.json",
    "housing": HOUSING,
    "classrooms": CLASSROOMS,
    # 底图只有校医院用地。院内楼栋由实验生成，靓园使用餐馆布局覆盖默认食堂。
    "premises": {"osm_way_252081342": {"prefab": "hospital", "name": "浙江大学校医院", "prefix": "校医院"}},
    "interiors": {"osm_way_196957598": {"prefab": "restaurant"}},  # 靓园
    # 校区形心在楼体内，选最近的可通行路段中点（智泉路中段）。
    "spawn_road": "road_468226927_1",
    "floor_defaults": {"osm_way_252081317": 6, "osm_way_288873567": 4},
    "unique_names": True,
    "all_entrances": True,
    "include_default_classrooms": True,
    "supermarkets": {
        "osm_way_529027115": {
            "owner": "求是生活超市店主", "entrance": ["east", 0.25],
            "products": {
                "water": {"name": "瓶装水", "price": 1, "stock": 50, "type": "food", "satiety_hours": 0.25},
                "milk": {"name": "鲜牛奶", "price": 2.5, "stock": 20, "type": "food", "satiety_hours": 1},
                "bread": {"name": "全麦面包", "price": 3, "stock": 20, "type": "food", "satiety_hours": 2},
            },
        },
    },
}


def validate_housing(scenario, personas):
    """玉泉实验编译时，每名居民恰好分配一个床位。"""
    housing = scenario.get("housing")
    if housing is None:
        return
    pending = {person["name"] for person in personas}
    if len(pending) != len(personas):
        raise ValueError("按姓名分配床位时，居民姓名不能重复。")
    if not isinstance(housing, dict):
        raise ValueError("请按宿舍建筑 ID 配置住宿安排。")
    for building, plan in housing.items():
        if not isinstance(plan, dict) or not isinstance(plan.get("assignments", {}), dict):
            raise ValueError(f"{building} 的住宿方案格式有误。")
        for name in plan.get("assignments", {}):
            if name not in pending:
                raise ValueError(f"未知或重复分配的居民：{name}")
            pending.remove(name)
    if pending:
        raise ValueError("缺少住宿安排：" + "、".join(sorted(pending)))


def export_campus_map(here, scenario):
    """单独导出地图时只使用场景配置，保护实验数据免遭覆盖。"""
    export_map(here, scenario, protected=(here / "personas.json", here / "initial.json"))


if __name__ == "__main__":
    export_campus_map(HERE, SCENARIO)

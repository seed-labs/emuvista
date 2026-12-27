"""Optional simulation features shared by Yuquan experiments."""

from pathlib import Path

DIRECTORY = Path(__file__).resolve().parent

# The Overpass clinic is a site only. These buildings and interiors are fictional.
CAMPUS = {
    "premises": {"osm_way_252081342": {"prefab": "hospital", "name": "浙江大学校医院", "prefix": "校医院"}},
    "interiors": {
        "osm_way_196957598": {"prefab": "restaurant"},  # 靓园
        "osm_way_253573020": {"prefab": "canteen"},     # 一食堂
        "osm_way_28907119": {"prefab": "canteen"},      # 二食堂
        "osm_way_196956259": {"prefab": "canteen"},     # 四食堂
        "osm_way_529027112": {"prefab": "canteen"},     # 清真食堂
        "osm_way_196957135": {"prefab": "canteen"},     # 怡膳堂
    },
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

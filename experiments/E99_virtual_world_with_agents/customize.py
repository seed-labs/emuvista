"""玉泉场景配置。按实验指定居民和课程，公共设施从校园描述继承。"""

import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
if __name__ == "__main__":
    sys.path.insert(0, str(HERE.parents[1]))

from map.experiment import export_map
from map.yuquan import CAMPUS, DIRECTORY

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

SCENARIO = {**CAMPUS, "housing": HOUSING, "classrooms": CLASSROOMS}


if __name__ == "__main__":
    export_map(HERE, DIRECTORY, SCENARIO)

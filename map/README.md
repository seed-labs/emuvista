# 共享地图

在项目根目录执行下文命令。一个地区只维护一份地理底图。每个实验在编译时加载同一份底图，按场景描述实例化单独的 `WorldMap`。多个部署分别挂载自己的文件。

```text
raw.json → build_base_map.py → base_map.json
                                   ↓
customize.py → 场景配置 → prepare_world_map.py
                                   ↓
                           world_generator.py → map.json → EmuVistaSim
```

| 文件 | 职责 |
| --- | --- |
| [build_base_map.py](build_base_map.py) | 命令行生成可复用的地理底图，选择离线导入或模型补全。 |
| [osm/](osm/) | 读取 Overpass 数据、投影地物、补全属性，用 [MapBase](osm/base_map.py) 保存和加载底图。 |
| [prepare_world_map.py](prepare_world_map.py) | 选择地图来源，合并默认室内配置与实验配置，确定预览或部署的输出路径。 |
| [world_generator.py](world_generator.py) | 从底图生成独立的可玩世界，配置出生点、房间、床位、商品和入口。 |
| [building_placement.py](building_placement.py) | 在场所边界内放置建筑，为新建或已有建筑布置室内空间。 |

## 准备地理底图

按 [Overpass 导出说明](regions/README.md)下载原始 JSON。每个地区在 `map/regions/<地区名>/` 下保存查询语句 `query.overpassql`、原始数据 `raw.json` 和生成的底图 `base_map.json`。每份数据可保存在任意目录，构建时只需给出输入路径。默认使用模型补全缺失属性，首次运行请先检查[模型配置](regions/README.md#模型配置)。

```sh
python3 map/build_base_map.py --input map/regions/yuquan/raw.json --name 浙江大学玉泉校区
python3 map/build_base_map.py --input map/regions/zijingang/raw.json --name 浙江大学紫金港校区
```

`--input` 是唯一必填参数。脚本取文件中第一个有效经纬度为投影原点，导入所有受支持的地物。范围由 Overpass 查询决定，跨越选区的道路或建筑会保留完整几何。重新导出时，地物顺序变化可能导致原点变化。

默认输出到输入文件同目录的 `base_map.json`。指定 `--output` 可以另存一份。省略 `--name` 时使用原点坐标命名。新街区无需注册，也无需额外配置文件。

```sh
python3 map/build_base_map.py --input /tmp/area.json --output /tmp/area.base.json
```

默认读取 `map/.env`。未命中缓存时会向模型服务发送地物摘要，可能产生费用。加 `--offline` 可以跳过模型补全。已有底图时可跳过建图步骤。重新构建会替换目标底图，建议跨机器复现实验时复制同一份 `base_map.json`。本地原始数据、底图和模型缓存均由 Git 忽略。

## 加载和定制

[地图存储格式](../emuvista/services/EmuVistaSim/world/map_format.py)使用带缩进的 UTF-8 JSON。`MapBase.load()` 读取地理底图，`WorldMap.load()` 读取成品地图。两者都可以离线加载，不需要原始数据或模型。

```python
from map.osm import MapBase

base = MapBase.load("map/regions/yuquan/base_map.json")
world = base.instantiate(
    premises={
        "osm_way_252081342": {"prefab": "hospital", "name": "浙江大学校医院", "prefix": "校医院"},
    },
    interiors={
        "osm_way_196957598": {"prefab": "restaurant", "tables": 4, "seats": 4},
        "osm_way_253573020": {"prefab": "canteen", "tables": 8, "seats": 6},
    },
    output="campus.json",
)
```

`premises` 按场所 ID 放置楼栋。底图保留 OSM 诊所用地的边界和类型。只有场景显式指定 `hospital` 时，才会在院内生成门诊楼、医技楼和留观楼。`name` 是门诊楼的名称，`prefix` 用于另外两栋楼的名称。

`interiors` 按已有建筑 ID 配置房间，保留原来的建筑轮廓。可以直接列出房间，也可以选择以下预制件。若 OSM 已包含院内楼栋，可省略整个院区的生成步骤，给每栋楼单独指定 `wing`。

| 预制件 | 房间和参数 |
| --- | --- |
| [Hospital](../emuvista/services/EmuVistaSim/world/map_objects/prefabs/hospital/) | `wing` 可选 `outpatient`（默认门诊楼）、`diagnostics`（医技楼）或 `observation`（留观楼）。 |
| [Restaurant](../emuvista/services/EmuVistaSim/world/map_objects/prefabs/restaurant/) | 用餐大厅默认 4 桌，每桌 4 座，另有 8 座包间。 |
| [Canteen](../emuvista/services/EmuVistaSim/world/map_objects/prefabs/canteen/) | 取餐区和就餐区，默认 8 桌，每桌 6 座。 |

餐饮预制件的 `tables` 和 `seats` 分别控制大厅桌数和每桌座位数，均为正整数。各目录的 `template.json` 保存房间、陈设和默认值。食堂取餐区支持购买，餐馆包间和医院保留座椅、床位等交互。

[共享建图规则](prepare_world_map.py)在生成可玩地图时根据建筑的 `building_type` 为 `canteen` 和 `restaurant` 选择默认室内模板。用途缺失或为 `generic` 时，楼名以“食堂”或“膳堂”结尾的建筑也会匹配食堂。已有房间的建筑跳过自动匹配。实验显式指定的 `interiors` 优先。

[E99 的 customize.py](../experiments/E99_virtual_world_with_agents/customize.py) 指定校医院、靓园的餐馆布局、超市、出生点、层数补充和教学安排。E41 和 E42 复用这些设置，各自保留住宿和课程配置。

修改住宿安排时，直接编辑对应实验的 `HOUSING`。每栋宿舍可提供 `assignments` 和可选的 `descriptions`，也可单独设置寝室描述。下面的配置只分配床位。需要私人物品时，在房号和床号旁加上 `"item": "篮球"`。

```python
HOUSING = {
    "osm_way_252081317": {
        "assignments": {"Alice": {"room": "301", "bed": 1}}
    }
}
```

单独导出地图无需 `personas.json`。生成器检查宿舍、房间、床位和占用冲突，把姓名写入床位和配套家具的 `owner`。玉泉实验从底图编译时，实验代码再用已加载的居民名单检查每人恰好分配一个床位。

### 出生位置和饮料

玉泉场景的出生点在校园中心附近的智泉路中段（`road_468226927_1`）。校区几何中心位于建筑避障范围内，所选路段中点距它约 42 米。居民从中点向两侧按约 2 米间距分配位置。

求是生活超市的瓶装水和鲜牛奶都使用 `food` 类型。购买后可用 `eat 瓶装水` 或 `eat 鲜牛奶` 消耗一份，分别回退 0.25 和 1 个模拟小时的饥饿累计时间。全麦面包仍为 2 小时。共享示例街区使用相同商品设置。

### 食堂供餐

E41、E42、E99 的一食堂、二食堂、四食堂、清真食堂和怡膳堂各有一个收银台、一家 Shop 店铺和一个收款钱包。默认菜单来自[食堂模板](../emuvista/services/EmuVistaSim/world/map_objects/prefabs/canteen/template.json)，价格、库存和饱食时长均为仿真参数。单人预览可以查看菜单，付款需要启用 Shop 和 Payment 的多人部署。

| 餐品 | 单价（USD） | 每店初始库存 | 饱食时长 |
| --- | ---: | ---: | ---: |
| 小米粥 | 1 | 40 | 1.5 小时 |
| 茶叶蛋 | 1 | 50 | 1 小时 |
| 番茄鸡蛋面 | 3 | 30 | 3 小时 |
| 香菇青菜盖饭 | 4 | 30 | 4 小时 |

在 Play 或游戏工具中逐条执行。步行时等待到达，再用 `status` 确认已进入取餐区并查看价格和库存。

```text
enter 一食堂 取餐区
status
buy 番茄鸡蛋面
inventory
enter 一食堂 就餐区
sit 1号桌座位
eat 番茄鸡蛋面
```

付款成功后食物进入背包。可以带走，也可以在就餐区入座。只有成功执行 `eat` 才会消耗一份食物，并向 AgentSoul 发送饱食时长。若结果待确认，请先查询背包、商城订单和付款记录。

可在场景的 `interiors` 中用 `products` 替换单个食堂的整份菜单。餐品自动使用 `food` 类型。以下示例只修改一食堂。

```python
from experiments.E99_virtual_world_with_agents.customize import SCENARIO

interiors = {
    **SCENARIO["interiors"],
    "osm_way_253573020": {
        "prefab": "canteen",
        "products": {"rice": {"name": "豆腐盖饭", "price": 3, "stock": 40, "satiety_hours": 4}},
    },
}
```

从旧配置升级时重新编译并构建实验。若使用 `--state`，首次启用食堂或重置菜单请指定新的状态目录，已有商户和库存由商城存档保留。

## 部署地图

H40、E41、E42 和 E99 编译时统一调用 [prepare_world_map.py](prepare_world_map.py)，将成品地图写到项目的 `map/.runtime/worlds/<部署标识>/map.json`。部署标识取决于实验和 `--output` 的绝对路径。EmuVistaSim 在启动时读取挂载文件，部署存续期间请保留对应文件。

| 编译选项 | 效果 |
| --- | --- |
| 省略地图参数 | 使用实验在 `customize.py` 的 `SCENARIO["base"]` 中指定的底图。未指定或本地缺少该文件时，加载[共享示例街区](example.json)。H40 直接使用示例街区。 |
| `--base PATH` | 强制使用这份地理底图，文件缺失或不兼容时停止。 |
| `--map PATH` | 直接挂载指定的成品地图，跳过场景生成。 |

E41、E42 和 E99 在各自的 `customize.py` 中用 `"base": HERE.parents[1] / "map/regions/yuquan/base_map.json"` 选择玉泉。切换地区时，需同步调整场景中的建筑和道路 ID。单独导出时需要有效底图或 `--input` 指定的原始数据。

在 E41、E42 或 E99 的 `customize.py` 中修改 `HOUSING`（住宿）和 `CLASSROOMS`（教室），重新编译即可应用。也可以在实验目录运行 `python3 customize.py`，单独导出到 `map/.runtime/previews/<实验目录名>/map.json`，或用 `--output` 另存。H40 用 `python3 start.py play` 预览，支持 `--base` 和 `--map`。

## 文件格式和兼容性

| 文件 | 新格式 | 可读取的旧格式 |
| --- | --- | --- |
| `base_map.json` | `emuvista.osm.v3` | v1、v2 |
| `map.json` | `emuvista.world.v2` | 原有的展开式 JSON |

- 保存时省略可以从默认值恢复的字段，例如空房间列表、公共所有者、零旋转和单位缩放。显式的库存 0、禁用座位、非默认缩放等会保留。
- 同一条 OSM 道路中，只有编号连续、端点相接、名称与宽度等属性一致的路段才合并。地面折点使用 `[x, y]`，有高度的折点使用 `[x, y, z]`。`first_segment` 省略时为 0。下例展开后仍然是 `road_42_3` 和 `road_42_4`，实验继续使用原路段 ID。
- 多个房间共用的固定陈设放在本文件的 `room_prefabs` 中。房间的 `prefab` 引用对应布局，`owners` 记录每件家具的归属，`items` 保留额外物品。恢复时按楼栋 ID、房间 ID 和物品局部 ID 重建全局 ID。各房间的物品实例互相独立。
- 重复的房间描述和推断字段列表分别保存在 `room_descriptions`、`inferred_field_sets` 中。地图保存了本次生成的实际结果。加载成品时无需重跑 prefab 或重新抽取随机布局。

```json
{
  "id": "road_42", "name": "示例路", "width": 6,
  "first_segment": 3,
  "points": [[0, 0], [10, 5], [20, 8]]
}
```

新版加载器读取旧文件后，再调用 `save()` 即可用新格式另存。旧服务镜像需要重新编译并构建后才能读取新格式。若外部工具需要每段道路、每件物品都单独列出的旧结构，可从项目根目录运行以下代码。Play 和 UE 的场景接口始终返回展开后的数据。

```python
from pathlib import Path
from emuvista.services.EmuVistaSim.world.world_map import WorldMap

world = WorldMap.load(Path("map/.runtime/previews/E41_yuquan/map.json"))
world.save("/tmp/yuquan.expanded.json", expanded=True)
```

地图数据 © [OpenStreetMap contributors](https://www.openstreetmap.org/copyright)，采用 [ODbL 1.0](https://opendatacommons.org/licenses/odbl/1-0/)。

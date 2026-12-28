# H40 · 预览和使用 EmuVistaSim 地图

H40 提供单人预览和 SEED 网络实验两种运行方式。可以直接用仓库自带的示例地图体验 [EmuVistaSim](../../emuvista/services/EmuVistaSim/README.md)，也可以加载自己生成的街区地图。

| 你想做什么 | 从哪里开始 | 所需环境 |
| --- | --- | --- |
| 试用自带地图或已有地图 | [快速预览](#快速预览) | Python 3.10+，只用标准库 |
| 用 OpenStreetMap 生成街区或校园底图 | [下载数据并生成底图](../../map/regions/README.md) | Python 3.10+，补全缺失属性时需要文本模型 |
| 添加房间、家具或教室 | [定制地图](#定制地图) | 已生成的地图或原始街区数据 |
| 将地图部署到模拟网络 | [启动实验](#启动实验) | SEED Emulator、Docker 和 Docker Compose |
| 为玉泉校区的居民分配床位、设置授课人和超市 | [E99 地图定制说明](../../experiments/E99_virtual_world_with_agents/README.md#prepare-the-yuquan-map) | 玉泉底图和场景配置 |

下文命令均在 H40 目录执行。如果当前位于仓库根目录，先运行以下命令。

```bash
cd examples/H40_build_map_from_realworld
```

## 快速预览

在 H40 目录选择一条命令。省略地图参数时，预览和编译都使用[共享示例街区](../../map/example.json)。使用 `--base` 指定要预览的地区。

```bash
# 使用示例街区
python3 start.py play

# 指定一份共享底图，离线生成房间和入口
python3 start.py play --base ../../map/regions/zijingang/base_map.json

# 直接加载已有的可玩地图
python3 start.py play --map ../../map/example.json
```

预览和编译使用同一套地图选择规则。H40 使用通用的宿舍、教室和[餐饮模板匹配规则](../../map/prepare_world_map.py)，E41、E42、E99 还会应用各自的实验配置。H40 的预览文件和部署地图分别保存在项目 `map/.runtime/previews/` 和 `map/.runtime/worlds/` 下。

打开 <http://127.0.0.1:8088/>，用「全图」检查覆盖范围，用「定位」回到角色附近。滚轮或双指可缩放，拖动可平移，悬停可查看地物名称。

在示例街区输入 `look`，再输入 `enter 求是生活超市`。角色会走到入口并进入营业厅。单人预览未接入支付服务。

| Play 指令 | 用途 |
| --- | --- |
| `look` | 查看当前位置、附近道路、建筑和地表 |
| `move 灯光球场`、`move 篮球场` | 按名称走到指定场地，或按类型寻找附近可达的场地 |
| `move 25 -18 0` | 前往示例坐标，实际目标请选地图上的可达位置 |
| `stop` | 停止行走 |
| `rooms 建筑名` | 查看已配置的房间，使用地图中的实际建筑名 |
| `enter 建筑名 房间名` | 自动走到入口并进入房间 |
| `exit` | 离开房间 |

坐标单位为米，向东为 +X，向北为 +Y，地面为 Z = 0。玩家出生点可能与地图原点不同。

预览结束或切换地图前，先停止当前服务。

```bash
python3 start.py play --stop
```

## 定制地图

### 从场景描述生成地图

[地图生成器](../../map/world_generator.py) 接收一份 `MapBase` 和场景参数。基础文件保存 OSM 地物、投影参数、来源信息及可选的模型补全结果。多个实验可以复用同一份文件。每次调用都会新建世界，房间、床位、库存、玩家与入口互相独立。

从 [Overpass 数据](../../map/regions/README.md)生成[共享底图](../../map/)。以下命令在 H40 目录运行，已有底图时只需第二条。第一条命令默认读取 [map/.env](../../map/regions/README.md#模型配置) 补全缺失属性，使用 `--offline` 可跳过补全。

```bash
python3 ../../map/build_base_map.py --input ../../map/regions/yuquan/raw.json --name 浙江大学玉泉校区
python3 start.py play --base ../../map/regions/yuquan/base_map.json
```

在仓库根目录运行以下 Python 示例。校医院在 OSM 中只有场所边界。示例在边界内生成一座模拟门诊楼，并指定候诊椅的容量。

```python
from map.osm import MapBase
from map.world_generator import generate_world

base = MapBase.load("map/regions/yuquan/base_map.json")
clinic = {
    "type": "医院",
    "buildings": {
        "outpatient": {
            "name": "浙江大学校医院", "size": [22, 14], "building_type": "hospital",
            "rooms": {
                "101": {"name": "挂号大厅", "items": {
                    "bench": {"name": "候诊椅", "type": "bench", "seats": 6}
                }}
            },
        }
    },
}
world = generate_world(base, premises={"osm_way_252081342": clinic}, output="campus.json")
```

也可用 `MapBase.from_overpass("area.json", name="街区")` 直接读取原始数据。它默认离线运行。投影原点取首个有效坐标，范围由 Overpass 查询控制。

| 生成参数 | 作用 |
| --- | --- |
| `premises` | 按场所 ID 组织楼栋。`size` 指宽度和进深（米），`levels` 默认为 1。每栋楼的 `rooms` 按房号组织，每个房间可提供 `items`。 |
| `interiors` | 按建筑 ID 指定房间，可使用[医院、餐馆和食堂预制件](../../map/README.md#加载和定制)，例如 `{"prefab": "canteen", "tables": 6, "seats": 4}`。 |
| `classrooms` | 使用下文的教学楼模板。打开 `include_default_classrooms` 会保留其他教学楼的默认教室，并支持按房号指定个别教室。 |
| `housing` | 按宿舍 ID 提供床位分配 `assignments` 或寝室描述 `descriptions`。床位按姓名分配，`room` 和 `bed` 必填，`item` 可选。 |
| `supermarkets` | 按建筑 ID 指定 `owner`、`products` 和可选的入口，例如 `["east", 0.25]` 表示东侧从南向北四分之一处。 |
| `spawn_road`、`all_entrances` | 在指定路段中点出生。默认只为带房间的建筑生成入口，打开此选项可为所有建筑生成入口。 |
| `floor_defaults`、`unique_names` | 按建筑 ID 补充缺失层数，或给重名的楼栋依次编号。 |

场所内的楼栋按描述顺序放置，生成器从场所中心向外以 2 米为间隔搜索，预留通道，避开边界、内环、道路、水面和建筑。楼栋使用轴对齐矩形，房间是虚拟空间。该算法不会回溯重排，空间不足时可优先放置大楼或调小尺寸。楼栋 ID 由场所 ID 和楼栋键拼接而成，例如 `osm_way_252081342.outpatient`。生成失败时会保留原输出文件。

### 教学楼

建图时，名称含“教学楼”或“教学大楼”且尚无房间的建筑会自动套用[教室模板](../../emuvista/services/EmuVistaSim/world/map_objects/prefabs/classroom/template.json)。默认每层两间，每间六座，配有讲台和黑板。层数取自 `building_profile.levels`，缺失时按一层生成。

要调整实验中的教学楼，直接修改实验目录下的 [customize.py](../../experiments/E99_virtual_world_with_agents/customize.py)。例如，要给所有自动识别的教学楼应用相同布局，设置以下变量。

```python
CLASSROOMS = {
  "rooms_per_floor": 3,
  "seats": 20,
  "teacher": "public"
}
```

也可以按建筑 ID 或唯一楼名指定布局。例如，下面的配置只定制第五教学大楼。启用 `include_default_classrooms` 时，其他教学楼沿用默认模板。

```python
CLASSROOMS = {
  "第五教学大楼": {
    "rooms_per_floor": [2, 1],
    "seats": 24,
    "rooms": {
      "101": {"name": "网络实验室", "seats": 12, "teacher": "Alice"}
    }
  }
}
```

这个方案在一楼生成 101 和 102，二楼生成 201。101 限 Alice 授课，另外两间使用公开讲台。数组中填 `0` 可跳过某层。

修改后重新编译实验即可生效。若想先在 H40 预览 E99 的修改，在 E99 目录运行 `python3 customize.py`，再回到 H40 目录加载导出的地图。

```bash
python3 start.py play --map ../../map/.runtime/previews/E99_virtual_world_with_agents/map.json
```

进入教室后可用 `teach 讲台` 开课。学生坐下后用 `attend` 听课。详见[课堂与活动](../../emuvista/services/EmuVistaSim/README.md#classrooms-and-activities)。

### 宿舍

有轮廓且 `building_type` 为 `dormitory` 的建筑会自动生成寝室、大厅、宿管室和洗衣房。每间寝室有四套床、桌、椅和衣柜，默认没有居民。楼层和面积决定房间数量。房号、室内布局和入口均为模拟设定。

## 启动实验

浏览器单人预览可跳过本节。要在 SEED 模拟网络中运行 EmuVistaSim，先按[仓库说明](../../README.md)准备 SEED Emulator、Python 依赖、Docker 和支持 `additional_contexts` 的 Docker Compose。停止占用同一端口的预览服务后运行以下命令。

```bash
python3 experiment.py
docker compose -f output/docker-compose.yml build
python3 start.py
```

服务就绪后，打开 <http://127.0.0.1:8088/> 加入玩家。使用 `python3 start.py --stop` 停止服务并清理本次启动的网络和容器。日常重启只需运行 `python3 start.py`。

| 操作 | 单人预览 | 网络实验 |
| --- | --- | --- |
| 指定共享底图 | `python3 start.py play --base 文件路径` | 编译时使用 `python3 experiment.py --base 文件路径` |
| 指定成品地图 | `python3 start.py play --map 文件路径` | 编译时使用 `python3 experiment.py --map 文件路径` |
| 更换网页端口 | `python3 start.py play --port 8089` | `python3 start.py --port 8089` |
| 停止默认服务 | `python3 start.py play --stop` | `python3 start.py --stop` |

自定义预览端口时，停止命令也要带相同的 `--port`。两种模式都支持 `--foreground`，可在前台查看日志并按 Ctrl+C 停止。网络实验切换地图路径时，需重新编译和构建。地图文件应放在部署目录之外。

<details>
<summary>网络拓扑与部署目录</summary>

[experiment.py](experiment.py) 用 H00 的 compact 拓扑在 AS171 部署一台 Sim 主机（`10.171.0.78`）。地图只读挂载到 `/opt/world/map.json`。宿主机的 [Play 客户端](../../emuvista/services/EmuVistaSim/plugins/play/) 通过 `output/sim/api.sock` 与容器通信。

默认编译产物包括 `output/docker-compose.yml` 和 `output/hnode_171_emuvistasim/Dockerfile`。使用自定义部署目录时，编译、启动和停止命令都要指定相同的 `--output`，构建时使用该目录的 Compose 文件。H40 和使用相同网段及容器名的实验无法同时部署。切换实验前请先停止上一个网络。

</details>

## 用 UE 查看街区

如果已有兼容的 EmuVistaSim Unreal Engine 客户端，先启动 Play 并在浏览器中加入玩家，再启动客户端或在编辑器中进入 Play。

- 客户端从 `/api/map` 加载地图，从 `/api/agents` 读取角色位置和路径。浏览器中执行移动指令后，可在 UE 中观察角色行走。
- 默认连接 `http://127.0.0.1:8088`。更换端口时给客户端传入对应的启动参数，例如 `-PlayPort=8089`。
- 按 **F** 定位玩家，按 **Tab** 查看玩家列表。切换地图后重新进入 UE 场景。
- `building_profile` 提供层数、高度、材质、屋顶和窗户等外观属性。楼体外观与交互入口分别生成，虚拟房间不会在 UE 中绘制室内场景。

## 常见问题

- **打开后仍是示例街道**　确认建图成功，并用 `python3 start.py play --base ../../map/regions/yuquan/base_map.json` 显式加载底图。`--map` 只接受成品地图。
- **地图上有建筑但进不去**　先用 `rooms 建筑名` 查看房间。多数建筑只生成外观，需另外配置房间和可达入口。
- **道路超出选区或地图显得很小**　检查原始数据里是否有很长的道路或大面积地块。可以[缩小查询范围后重新导出](../../map/regions/README.md#下载原始数据)，或在 Play 中用「定位」查看角色附近。

## 数据许可

OpenStreetMap 地图数据 © [OpenStreetMap contributors](https://www.openstreetmap.org/copyright)，按 [ODbL 1.0](https://opendatacommons.org/licenses/odbl/1-0/) 提供。公开展示或分发地图时请保留署名和许可信息。

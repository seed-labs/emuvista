# H40 · 预览和使用 EmuVistaSim 地图

H40 提供单人预览和 SEED 网络实验两种运行方式。可以直接用仓库自带的示例地图体验 [EmuVistaSim](../../emuvista/services/EmuVistaSim/README.md)，也可以加载自己生成的街区地图。

| 你想做什么 | 从哪里开始 | 所需环境 |
| --- | --- | --- |
| 试用自带地图或已有地图 | [快速预览](#快速预览) | Python 3.10+，只用标准库 |
| 用 OpenStreetMap 生成街区或校园底图 | [下载数据并生成底图](data/README.md) | Python 3.10+，补全缺失属性时需要文本模型 |
| 添加房间、家具或教室 | [定制地图](#定制地图) | 已生成的地图或原始街区数据 |
| 将地图部署到模拟网络 | [启动实验](#启动实验) | SEED Emulator、Docker 和 Docker Compose |
| 为玉泉校区的居民分配床位、设置授课人和超市 | [E99 地图定制说明](../../experiments/E99_virtual_world_with_agents/README.md#prepare-the-yuquan-map) | 玉泉底图和 E99 居民名单 |

下文命令均在 H40 目录执行。如果当前位于仓库根目录，先运行以下命令。

```bash
cd examples/H40_build_map_from_realworld
```

## 快速预览

在 H40 目录中，按地图文件选择一条命令。

```bash
# 仓库自带的示例街区
python3 start.py play --map map.example.json

# 自己生成的街区或紫金港底图
python3 start.py play --map map.json

# 玉泉底图
python3 start.py play --map map_yuquan.json
```

省略 `--map` 时，启动器优先读取当前目录的 `map.json`，文件不存在时使用 [map.example.json](map.example.json)。

打开 <http://127.0.0.1:8088/>，用「全图」检查覆盖范围，用「定位」回到角色附近。滚轮或双指可缩放，拖动可平移，悬停可查看地物名称。

在示例街区输入 `look`，再输入 `enter 求是生活超市`。角色会走到入口并进入营业厅。单人预览未接入支付服务。

| Play 指令 | 用途 |
| --- | --- |
| `look` | 查看当前位置、附近道路、建筑和地表 |
| `move 25 -18 0` | 前往示例坐标，实际目标请选地图上的可达位置 |
| `stop` | 停止行走 |
| `rooms 建筑名` | 查看已配置的房间，使用地图中的实际建筑名 |
| `enter 建筑名 房间号` | 自动走到入口并进入房间 |
| `exit` | 离开房间 |

坐标单位为米，向东为 +X，向北为 +Y，地面为 Z = 0。玩家出生点可能与地图原点不同。

预览结束或切换地图前，先停止当前服务。

```bash
python3 start.py play --stop
```

## 定制地图

下文以 `map.json` 为例。使用玉泉底图时，把示例中的文件名换成 `map_yuquan.json`。下面的命令会列出所有建筑的 ID、名称和房间数，楼名重复时用 ID 定位。

```bash
python3 - <<'PY'
import json
from pathlib import Path

world = json.loads(Path("map.json").read_text(encoding="utf-8"))
for building in world["buildings"]:
    print(building["id"], building["name"], len(building.get("rooms", [])))
PY
```

### 为街边建筑添加房间

例如，给一栋空楼加一个可进入的阅览室。将以下代码保存为本目录下的 `customize.py`，把 `osm_way_123456` 换成上一步查到的建筑 ID。

```python
from pathlib import Path

from build_map import WorldMap, setup_entrances
from emuvista.services.EmuVistaSim.world.map_objects import Room

world = WorldMap.load(Path("map.json"))
building = world.building("osm_way_123456")
if building is None:
    raise ValueError("请检查 map.json 中的建筑 ID")

building.add_room(Room(id="reading", name="阅览室", description="窗边摆着一排书架。"))
setup_entrances(world, [building])
world.save("custom.json")
```

```bash
python3 customize.py
python3 start.py play --map custom.json
```

在 Play 中输入 `enter osm_way_123456 reading`，同样换成实际 ID。这个例子离线运行，保留原来的 `map.json`。更多操作见 [地图对象](../../emuvista/services/EmuVistaSim/README.md#map-objects)和[超市配置](../../emuvista/services/EmuVistaSim/README.md#stocking-a-supermarket)。

### 教学楼

建图时，名称含“教学楼”或“教学大楼”且尚无房间的建筑会自动套用[教室模板](../../emuvista/services/EmuVistaSim/world/map_objects/prefabs/classroom/template.json)。默认每层两间，每间六座，配有讲台和黑板。层数取自 `building_profile.levels`，缺失时按一层生成。

要统一调整所有自动识别的教学楼，可以新建 `classrooms.json`，写入以下配置。

```json
{
  "rooms_per_floor": 3,
  "seats": 20,
  "teacher": "public"
}
```

要在特定建筑内生成教室，也可以将该文件改成按建筑 ID 或唯一楼名组织的方案。此时只处理列出的建筑。请把下面的 `osm_way_123456` 换成自己地图中的 ID。

```json
{
  "osm_way_123456": {
    "rooms_per_floor": [2, 1],
    "seats": 24,
    "rooms": {
      "101": {"name": "网络实验室", "seats": 12, "teacher": "Alice"}
    }
  }
}
```

这个方案在一楼生成 101 和 102，二楼生成 201。101 限 Alice 授课，另外两间使用公开讲台。数组中填 `0` 可跳过某层。只配置 `rooms` 时，脚本只创建列出的房间。

将方案保存到 H40 目录的 `classrooms.json`，按[生成底图](data/README.md#生成底图)中的教室配置示例生成 `school.json`，再回到 H40 目录预览。

```bash
python3 start.py play --map school.json
```

进入教室后可用 `teach 讲台` 开课。学生坐下后用 `attend` 听课。详见[课堂与活动](../../emuvista/services/EmuVistaSim/README.md#classrooms-and-activities)。

### 宿舍

有轮廓且 `building_type` 为 `dormitory` 的建筑会自动生成寝室、大厅、宿管室和洗衣房。每间寝室有四套床、桌、椅和衣柜，默认没有居民。楼层和面积决定房间数量。房号、室内布局和入口均为模拟设定。

## 启动实验

浏览器单人预览可跳过本节。要在 SEED 模拟网络中运行 EmuVistaSim，先按[仓库说明](../../README.md)准备 SEED Emulator、Python 依赖、Docker 和支持 `additional_contexts` 的 Docker Compose。停止占用同一端口的预览服务后运行以下命令。

```bash
python3 experiment.py --map map.json
docker compose -f output/docker-compose.yml build
python3 start.py
```

服务就绪后，打开 <http://127.0.0.1:8088/> 加入玩家。使用 `python3 start.py --stop` 停止服务并清理本次启动的网络和容器。日常重启只需运行 `python3 start.py`。

| 操作 | 单人预览 | 网络实验 |
| --- | --- | --- |
| 指定地图 | `python3 start.py play --map 文件路径` | 编译时使用 `python3 experiment.py --map 文件路径` |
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

- **打开后仍是示例街道**　确认建图成功，并用 `python3 start.py play --map map.json` 显式加载输出文件。不要把原始 Overpass JSON 传给 `--map`。
- **地图上有建筑但进不去**　先用 `rooms 建筑名` 查看房间。多数建筑只生成外观，需另外配置房间和可达入口。
- **道路超出选区或地图显得很小**　检查原始数据里是否有很长的道路或大面积地块。可以[缩小查询范围后重新导出](data/README.md#下载原始数据)，或在 Play 中用「定位」查看角色附近。

## 数据许可

OpenStreetMap 地图数据 © [OpenStreetMap contributors](https://www.openstreetmap.org/copyright)，按 [ODbL 1.0](https://opendatacommons.org/licenses/odbl/1-0/) 提供。公开展示或分发地图时请保留署名和许可信息。

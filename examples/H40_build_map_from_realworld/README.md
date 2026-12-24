# H40 · 从 OpenStreetMap 生成 EmuVistaSim 地图

在地图上选一片街区，导出 OpenStreetMap 数据，用 [build_map.py](build_map.py) 生成 [EmuVistaSim](../../emuvista/services/EmuVistaSim/README.md) 的 `map.json`。打开浏览器里的 Play，就能沿街行走、查看建筑和地表，进入已配置的房间。

| 你想做什么 | 从哪里开始 | 所需环境 |
| --- | --- | --- |
| 试用自带地图或已有地图 | [快速预览](#快速预览) | Python 3.10+，只用标准库 |
| 把自己的街区做成地图 | [生成街区地图](#生成街区地图) | Python 3.10+，补全缺失属性时需要文本模型 |
| 添加房间、家具或居民 | [定制地图](#定制地图) | 已生成的地图或原始街区数据 |
| 将地图部署到模拟网络 | [启动实验](#启动实验) | SEED Emulator、Docker 和 Docker Compose |

从仓库根目录进入本示例。下文命令都在这个目录执行。

```bash
cd examples/H40_build_map_from_realworld
```

## 快速预览

仓库自带一条街道和一家超市，可以直接试用。

```bash
python3 start.py play --map map.example.json
```

打开 <http://127.0.0.1:8088/>，输入 `look` 查看附近地点，再输入 `enter 求是生活超市`。角色会走到入口并进入营业厅。这个示例展示地图和物品交互，未接入支付服务。

预览结束或切换地图前，先停止当前服务。

```bash
python3 start.py play --stop
```

已有 EmuVistaSim 地图时，把 `--map` 后的路径换成自己的文件。省略 `--map` 时，启动器优先读取当前目录的 `map.json`，文件不存在时使用 [map.example.json](map.example.json)。

## 生成街区地图

### 1. 导出原始数据

打开 [Overpass Turbo](https://overpass-turbo.eu/)，搜索目标地点，平移和缩放地图，让视野覆盖想要的街区。首次尝试建议只选几条街道。将下面的查询粘贴到编辑器并运行，`{{bbox}}` 会使用当前地图视野。

```text
[out:json][timeout:25];
(
  way[highway]({{bbox}});
  wr[natural~"^(water|wetland|wood|grassland|scrub|sand|beach)$"]({{bbox}});
  wr[landuse~"^(grass|meadow|forest)$"]({{bbox}});
  wr[leisure~"^(park|garden|pitch|track)$"]({{bbox}});
  wr[surface]({{bbox}});
  wr["area:highway"]({{bbox}});
  wr[waterway=riverbank]({{bbox}});
  node[barrier=gate]({{bbox}});
  nwr[building][building!=no]({{bbox}});
  nwr[shop]({{bbox}});
  nwr[amenity]({{bbox}});
  nwr[tourism~"^(hotel|hostel|museum|guest_house)$"]({{bbox}});
  nwr[office]({{bbox}});
);
out geom;
```

在导出菜单中选择 **原始 OSM 数据**，将 JSON 文件保存为 `data/area.json`。文件名可以自行更换，下文沿用这个名字。

- 原始文件顶层应有 `elements` 数组，道路和建筑轮廓应包含 `geometry`。GeoJSON 无法直接导入。
- 查询超时或文件中有非空的 `remark` 时，缩小视野后重试。
- Overpass 可能返回延伸到视野外的完整道路和地块。建图脚本会转换文件中所有支持的地物，保留这些延伸部分。

### 2. 生成底图

常见的 OSM 数据会缺少建筑层数、外观或地表描述。首次建图前请先完成[模型配置](#模型配置)。输入数据已经完整时，脚本会跳过模型请求。

```bash
python3 build_map.py --input data/area.json
```

只有 `--input` 必填。脚本会打印坐标原点、地物数量和输出路径，默认将结果写到本目录的 `map.json`。原始 JSON 保持不变。再次运行时，只有地图成功生成后才会替换输出文件。

### 3. 在浏览器中检查地图

```bash
python3 start.py play --map map.json
```

打开 <http://127.0.0.1:8088/>，先用「全图」检查覆盖范围，再用「定位」回到角色附近。滚轮或双指可缩放，拖动可平移，悬停可查看地物名称。

| Play 指令 | 用途 |
| --- | --- |
| `look` | 查看当前位置、附近道路、建筑和地表 |
| `move 25 -18 0` | 前往示例坐标，实际目标请选地图上的可达位置 |
| `stop` | 停止行走 |
| `rooms 建筑名` | 查看已配置的房间，使用地图中的实际建筑名 |
| `enter 建筑名 房间号` | 自动走到入口并进入房间 |
| `exit` | 离开房间 |

坐标单位为米，向东为 +X，向北为 +Y，地面为 Z = 0。脚本用输入中**第一个有效经纬度**作为原点。玩家出生点另行选择。若重新导出后地物顺序变化，同一地点的地图坐标也可能改变。

预览结束后运行 `python3 start.py play --stop`。要保留多份地图，建图时可用 `--name "示例街区" --output neighborhood.json` 指定名称和输出路径，预览时对应使用 `--map neighborhood.json`。

### 模型配置

首次配置时，在 H40 目录复制 [`.env.example`](.env.example)，然后在 `.env` 中填写接口地址 `LLM_BASE_URL`、模型名 `LLM_MODEL` 和密钥 `LLM_API_KEY`。已有 `.env` 时跳过复制。也可以直接设置同名环境变量，环境变量优先。

```bash
cp -n .env.example .env
```

- 接口需要支持 `/chat/completions` 和 JSON 对象响应。脚本会在 `LLM_BASE_URL` 后追加 `/chat/completions`。请勿提交密钥。
- 读取 `.env` 需要 [python-dotenv](../../requirements.txt)，可用 `python3 -m pip install python-dotenv` 安装。通过 `--env-file 路径` 可指定其他配置文件。
- 模型会收到区域背景、地物标识、相关标签、已有属性和尺寸等摘要。`--region` 可指定背景，默认使用 `--name`。脚本不会发送完整几何或图片。
- 建筑和地表分批处理，`--batch-size` 默认是 8。完整批次缓存在 `.runtime/buildings/` 和 `.runtime/surfaces/`。校验失败时每批最多补问两次。中断后可重跑原命令，复用已完成的批次。

生成后的地图可离线预览。建筑描述和外观包含模型估计值，适合仿真，实地信息请另行核实。

## 定制地图

在 `map.json` 的 `buildings` 中查找目标建筑的 `id`、`name`、`building_profile` 和 `rooms`。楼名重复时用 ID 定位。下面的命令可列出所有建筑及房间数。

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

选好一种方案后，从原始数据生成新地图。

```bash
python3 build_map.py --input data/area.json --classrooms classrooms.json --output school.json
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

## 转换规则

[OSM 导入器](../../emuvista/services/EmuVistaSim/plugins/osm/) 使用适合街区尺度的局部平面投影。H40 按以下规则处理数据。

| 地物 | 处理方式 |
| --- | --- |
| 道路 | 按折点分段，优先读取米制 `width`，缺失时按道路等级估算。路段使用圆形端部。跳过 `tunnel=yes`，桥梁与地面道路处在同一平面。 |
| 建筑 | 保留外轮廓，多边形关系按外环拆分。暂不处理建筑内院空洞。寻路按轴对齐包围盒避障，部分狭窄通道可能无法通行。 |
| 兴趣点 | 建筑内的商店等地点归入包含它的最小建筑。独立的已识别地点缺少轮廓时，用 4 m × 4 m 占位。 |
| 场所 | 有已识别用途的非建筑闭合区域存入 `sites`，保留外环和内环。Play 用虚线标出边界，场所范围不阻挡通行。 |
| 地表 | 水域、草地、铺装等存入 `ground_surfaces`。优先采用 OSM 描述，缺失时可由模型补全。地表不影响寻路。 |

## 常见问题

- **打开后仍是示例街道**　确认建图成功，并用 `python3 start.py play --map map.json` 显式加载输出文件。不要把原始 Overpass JSON 传给 `--map`。
- **地图上有建筑但进不去**　先用 `rooms 建筑名` 查看房间。多数建筑只生成外观，需另外配置房间和可达入口。
- **道路超出选区或地图显得很小**　检查原始数据里是否有很长的道路或大面积地块。可以缩小查询范围后重新导出，或在 Play 中用「定位」查看角色附近。
- **需要复现实验**　保留原始 JSON、`osm3s.timestamp_osm_base`、建图参数和最终地图。再次查询时，地物顺序、属性和模型补全结果都可能变化。

## 可选的校园示例

[data/README.md](data/README.md) 提供玉泉和紫金港两份固定范围的查询与运行命令。也可以直接使用自己的街区数据完成上面的流程。

H40 生成的底图可以单独预览。要为居民分配床位、设置授课人和超市，请在 [E99 实验目录](../../experiments/E99_virtual_world_with_agents/README.md#prepare-the-yuquan-map) 运行定制脚本。居民名单和定制结果都保存在实验目录中。

## 数据许可

OpenStreetMap 地图数据 © [OpenStreetMap contributors](https://www.openstreetmap.org/copyright)，按 [ODbL 1.0](https://opendatacommons.org/licenses/odbl/1-0/) 提供。公开展示或分发地图时请保留署名和许可信息。

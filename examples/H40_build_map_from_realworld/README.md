# H40 · 从真实街区生成 EmuVistaSim 地图

H40 用 [build_map.py](build_map.py) 将任意街区的 OpenStreetMap 数据转换为 EmuVistaSim 底图。只想在浏览器中步行时，生成底图后即可预览。需要居民、商店等交互时，可以参照 [customize.example.py](customize.example.py) 编写自己的定制脚本。

以下命令在 `emuvista/examples/H40_build_map_from_realworld/` 下运行。如果已进入 `data/`，请使用 [data/README.md](data/README.md) 中的命令。使用 Python 3.10+。建图时补全缺失的建筑属性和描述需要文本模型，预览已有地图只需 Python 标准库。下载的 JSON、生成的地图和本地 `customize.py` 均由用户保存在本机。

## 快速预览

首次使用可以直接运行以下命令，无需下载地图、配置模型或安装 Docker。

```bash
python3 start.py play
# 打开 http://127.0.0.1:8088/ ，预览结束后停止服务
python3 start.py play --stop
```

单人预览和 `experiment.py` 编译都优先使用本目录的 `map.json`。文件缺失时，二者直接读取 [map.example.json](map.example.json)，其中有一条道路、一个出生点和一家出售瓶装水的超市。可用 `look` 和 `enter 求是生活超市` 探索。H40 不提供支付服务。

用 `--map` 可明确指定地图，例如 `python3 start.py play --map map.example.json`。指定的文件缺失或本地地图格式有误时，程序会报错。联机部署按编译时的路径只读挂载地图，从示例切换到自建地图后请重新编译部署。

## 从 OpenStreetMap 搭建地图

### 1. 查询并保存原始数据

| 选区 | Overpass QL | WGS84 纬度、经度 | 半径 | 保存路径 |
| --- | --- | --- | --- | --- |
| 浙江大学玉泉校区 | [yuquan.overpassql](data/yuquan.overpassql) | `30.26655 120.11692` | 700 米 | `data/yuquan.json` |
| 浙江大学紫金港校区 | [zijingang.overpassql](data/zijingang.overpassql) | `30.306 120.08075` | 700 米 | `data/zijingang.json` |

1. 打开 [Overpass Turbo](https://overpass-turbo.eu/)，把表中所选查询的完整内容粘贴到编辑器，执行查询。E99 使用玉泉。
2. 在导出菜单中选择原始 OSM 数据，按表中的路径保存 JSON。保留查询开头的 `[out:json]` 和末尾的 `out geom;`。GeoJSON 无法直接导入。
3. 检查文件的顶层包含 `elements` 数组，道路和建筑轮廓带有 `geometry`。若出现超时或非空的 `remark`，请重新查询。建议保留原始文件和 `osm3s.timestamp_osm_base`，方便复现实验。

要换成自己的街区，复制任一查询，将其中**每一处** `(around:半径,纬度,经度)` 替换为目标范围。下一步让 `--center` 和 `--radius` 与查询一致。只选取局部时，确保新范围位于下载区域内。

### 2. 生成底图

在本目录的 `.env` 中配置 `LLM_BASE_URL`、`LLM_MODEL` 和 `LLM_API_KEY`，或直接设置同名环境变量。读取 `.env` 需要 `python-dotenv`。如已配置 E99，可在建图命令末尾加 `--env-file ../../experiments/E99_virtual_world_with_agents/.env`。详见[模型配置](#模型配置)。

根据下载的数据选择一条命令。脚本只读原始文件，重新运行会替换指定的输出。

```bash
# 玉泉校区
python3 build_map.py --input data/yuquan.json --center 30.26655 120.11692 \
    --radius 700 --name 浙江大学玉泉校区 --output map_yuquan.json

# 紫金港校区
python3 build_map.py --input data/zijingang.json --center 30.306 120.08075 \
    --radius 700 --name 浙江大学紫金港校区 --output map.json
```

`--input` 和 `--center` 必填。`--radius` 默认 700 米，`--output` 默认指向脚本目录的 `map.json`。底图包含道路、建筑、地表和空宿舍。可直接用 Play 检查道路、入口和房间，无需 Docker。

```bash
python3 start.py play --map map_yuquan.json
# 打开 http://127.0.0.1:8088/ ，预览结束后停止服务
python3 start.py play --stop
```

### 3. 为 E99 定制玉泉地图（可选）

[customize.example.py](customize.example.py) 展示如何给同名建筑编号、设置超市和出生点，并按 [E99 的居民名单](../../experiments/E99_virtual_world_with_agents/personas.json) 分配床位和私人物品。只用 H40 预览底图时可以跳过这一步。

```bash
python3 customize.example.py --base-map map_yuquan.json \
    --output ../../experiments/E99_virtual_world_with_agents/map.json
```

定制过程离线运行，底图保持不变。生成后按 [E99 README](../../experiments/E99_virtual_world_with_agents/) 编译实验。修改住宿安排后也要重新编译，居民的初始住址才会更新。

要调整示例，先用 `cp customize.example.py customize.py` 建立本地副本，在副本中修改下列设置，再把命令里的脚本名换成 `customize.py`。

- `HOUSING` 指定 32 舍（`osm_way_252081317`）的房号、床号、私人物品和描述。也可把同结构的 JSON 用 `--annotations housing.json` 传给脚本。每位居民须分配一次。
- `setup_supermarket` 为求是生活超市（`osm_way_529027115`）设置入口、收银台和商品。E99 的 [PhysicalWorld](../../emuvista/services/EmuVistaSim/plugins/physical_world.py) 也通过此 ID 查找超市。
- `setup_spawn` 将出生点设在智泉路的 `road_468226927_11` 路段。查询结果、中心坐标或建筑用途改变时，检查底图的 `roads`、`buildings` 和宿舍房间，再调整路段 ID、建筑 ID 和入口坐标。

## 网络拓扑

`experiment.py` 调用 `build_emulator(topology="compact", service_asns=(171,))`。IX100 和 AS3 连接 DNS 基础设施、AS171 与 IPv4 出口。AS171 的 `net0` 上只有路由器和 Sim 主机。

| 编译产物 | 作用 |
| --- | --- |
| `output/hnode_171_emuvistasim/` | Sim 主机 `10.171.0.78`，只读挂载地图到 `/opt/world/map.json`。 |
| `output/brdnode_171_router0/` | AS171 网关 `10.171.0.254`。 |
| 其他 `brdnode_*` 和 `hnode_*_dns_*` | H00 提供的路由和 DNS 基础设施。 |
| `output/dummies/` | SEED 编译器生成的基础镜像构建文件。 |

`start.py` 启动 8 个路由节点、6 个 DNS 节点和 1 个 Sim 节点。SEED 编译器自动附带的流量观察器不随启动器运行。宿主机上的 [Play 客户端](../../emuvista/services/EmuVistaSim/plugins/play/) 通过 `output/sim/api.sock` 与容器通信。网页、地图、角色、世界状态和游戏指令共用宿主机的 `8088` 端口。

## 启动实验

```bash
python3 experiment.py
docker compose -f output/docker-compose.yml build
python3 start.py
```

网络实验需要 SEED Emulator、Docker 和 Docker Compose。可用 `python3 experiment.py --map map_yuquan.json` 指定已生成的玉泉底图。每次重新编译后，请在部署目录执行 `docker compose build`。新配置通过 `additional_contexts` 声明构建依赖，请使用支持该选项的 Compose 和 BuildKit。平时重启只运行 `start.py`，它只使用本地镜像。Play 就绪后命令会返回，服务在后台运行。打开 <http://127.0.0.1:8088/>，鼠标悬停可查看建筑名称。输入 `look` 观察附近地点，`move 25 -18 0` 步行，`stop` 停下。

在地图上滚动鼠标滚轮或双击可放大到指针附近，按住拖动可平移。触屏支持双指缩放和单指拖动。地图下方的 `−` 和 `+` 可在 1 到 32 倍之间缩放。「定位」放大到玩家附近，「全图」恢复初始视野。地图获得键盘焦点后也可按 `+`、`-`、方向键和 `0` 操作。

室外执行 `look` 默认观察周围 50 米，地图中的 `player.look_radius` 可单独调整。道路按名称合并，显示段数和最近一段。地表会显示所在区域或最近点的坐标、距离和描述，鼠标悬停在地表上也能查看描述。在紫金港地图的出生点附近可以看到启真湖和林地。听觉范围仍为 10 米，拾取物品和坐下仍需靠近到 1.5 米内。

打开网页后加入一名玩家，多个标签页共用同一角色。运行 `python3 start.py --stop` 关闭 Play 并移除本次启动的网络和容器。自定义部署在停止时传入相同的 `--output`。切换地图或昵称前请先停止原服务。重启会重置玩家位置和历史记录。若后台进程异常退出，可用 `docker compose -f output/docker-compose.yml down` 清理默认部署。

```bash
# 更改昵称
python3 start.py --name 小河

# 单人预览，无需 Docker
python3 start.py play
python3 start.py play --stop
```

单人预览按网页端口区分，使用自定义端口时请在停止命令中也传入相同的 `--port`。要在前台查看日志并用 Ctrl+C 停止，可运行 `python3 start.py --foreground` 或 `python3 start.py play --foreground`。

H40、E40 和 E41 使用相同的 SEED 网段和容器名，切换网络实验前请先关闭另一套网络。三个实验的 Play 和单人预览都默认使用 `8088`。若只有网页端口被占用，可加 `--port 8089`。

## 用 UE 查看街区

使用支持 `building_profile` 的 EmuvistaSim 编辑器或打包版。

1. 在 H40 目录运行 `python3 start.py` 并打开 <http://127.0.0.1:8088/> 加入玩家。只想预览时也可以运行 `python3 start.py play`，无需 Docker。
2. 在 Windows 打开 `C:\UE\EmuvistaSimWalkPreview\Windows\EmuvistaSim.exe`，或在 UE 编辑器中进入 Play。地图通过 `http://127.0.0.1:8088/api/map` 加载。Play 尚未就绪时 UE 会重试，工程和打包目录里的本地地图都不会被读取。
3. UE 自动从 `/api/agents` 读取玩家位置和路径。在浏览器输入 `move 25 -18 0` 可观察模型行走。按 **F** 定位玩家，按 **Tab** 查看玩家列表。H40 没有 Agent 工具调用。
4. 关闭 UE 后运行 `python3 start.py --stop`。单人预览用 `python3 start.py play --stop` 停止。切换地图后需重新进入 UE 场景。

若 Play 使用了 `--port 8089`，给 UE 添加启动参数 `-PlayPort=8089`。

更新地图时，请沿用原来的输入、中心和半径[重新生成底图](#2-生成底图)。旧部署若不支持 `building_profile` 或 `round_road_caps`，请先停止旧部署，按上面的三步更新 Sim 节点。自定义地图路径传给 `experiment.py --map`。

### 建筑外观

UE 工程的 `Source/EmuvistaSim/JsonProfileBuildings.cpp` 按建筑外轮廓、总高和层数生成楼体，按 `roof_shape` 生成平顶、坡顶或近似弧顶。较大的平顶会在轮廓内布置屋面设备。立面使用 `M_CampusFacade` 和 `M_CampusWindow` 材质。窗墙比用于估算窗宽，排窗另受建筑风格、墙长和窗宽上限约束。教学楼每组约四扇窗，组间留出实墙。入口默认布置在最长墙段，窗户、阳台、雨棚和入口均为外观细节，不能通行。

蓝图建筑优先使用指定资产。没有可用属性的建筑沿用 `SM_SimpleHouse`。紫金港样例启动后，UE 日志应显示 `JsonBuilding: built 115 of 115 buildings, 111 from profiles.`。另外 4 条是无轮廓的地点占位。建筑外观包含模型估计值，角色的 Sim 导航仍按包围盒避障。

## 紫金港地图示例

以下统计来自 2026-12-16 的紫金港查询和 2026-12-18 的玉泉查询。重新查询或更换模型后，建筑数量、描述和宿舍布局可能不同。

地图以[浙江大学紫金港校区](https://www.openstreetmap.org/#map=16/30.30600/120.08075)内的 `30.306, 120.08075` 为中心，半径 700 米。生成 1,443 段道路、115 条建筑记录和 2 处场所范围。其中 111 栋有建筑轮廓，另有 4 个无轮廓的地点占位。默认覆盖本目录的 `map.json`。

在 Play 中输入以下指令可步行到地标附近。坐标相对于新地图中心，单位为米。

| 目的地 | 指令 |
| --- | --- |
| 月牙楼南侧 | `move 96 120 0` |
| 东校门南侧通道 | `move 596 125 0` |
| 东校门北侧通道 | `move 596 136 0` |

东校门在 OSM 中名为“浙江大学紫金港校区东大门”。两条通道各有一个固定标记，到达后可用 `look` 查看。标记不阻挡通行，未配置 UE 门楼模型。

### 建筑名称、属性和描述

脚本检查输入中所有带有效轮廓的建筑，包括地图半径外的建筑。紫金港样例共有 117 条这样的记录。其中 111 栋位于默认地图范围内，可以在 `map.json` 的 `buildings` 中查看。

- `name` 优先保留 OSM 建筑名称或楼内唯一地点的名称。对无名建筑，模型根据用途或外观生成中文短名，如“攀岩馆”或“三层红砖楼”。这些短名仅供辨认。
- `building_profile` 保存下表中的外观属性，供 UE 渲染。
- `description` 用一两句中文介绍建筑的用途或辨认特征。例如月牙楼北侧呈弧形，南侧近乎笔直。转换时会追加落在轮廓内的商户等地点信息。没有描述时沿用原先的类别和地点信息。

| 字段 | 含义 |
|---|---|
| `building_type`、`levels`、`height` | 建筑类别、地上层数、总高（米）。`building=yes` 没有具体类别，交由模型根据用途标签、名称等信息推断。 |
| `wall_material`、`wall_color`、`roof_shape` | 外墙材质、颜色和屋顶形状。和上面三个字段一样，优先使用能解析的 OSM 标注。 |
| `style`、`window_type`、`window_ratio`、`balcony`、`entrance_type` | 模型选择的风格、窗型、窗墙面积比、是否有阳台和入口形式。 |
| `inferred_fields` | 模型推断的字段名列表。这些值仅供仿真参考。例如月牙楼的 5 层来自 OSM，高度由模型估计。 |

描述和外观中的推断仅供仿真参考。UE 从 Play 的 `/api/map` 读取数据，渲染时无需访问模型。

### 宿舍室内

[build_map.py](build_map.py) 在生成地图时为所有有轮廓、用途为 `dormitory` 的建筑布置虚拟寝室、公共房间和可步行到达的模拟入口。建筑用途和层数优先采用 OSM 标注，缺失时由前面的模型补全过程估计。室内生成复用这些属性，不再逐间请求模型。

为控制仿真规模，标准层的寝室数按建筑占地面积除以 50 平方米取整，最少 1 间，最多 12 间。一楼保留约三分之二的寝室数，另设大厅、宿管室和洗衣房。每间寝室有四套床、桌、椅和衣柜。房号和布局均为模拟设定。

| 底图 | 宿舍楼 | 寝室 | 公共房间 | 床位 |
| --- | ---: | ---: | ---: | ---: |
| 紫金港 | 29 | 1,636 | 87 | 6,544 |
| 玉泉 | 37 | 1,773 | 111 | 7,092 |

底图不分配居民。用 `rooms 32舍` 在玉泉地图查看目录，用 `enter 32舍 301` 步行到入口并进入，用 `exit` 返回室外。虚拟房间在 UE 中不绘制室内场景。[customize.example.py](customize.example.py) 在玉泉底图上为居民安排床位和私人物品。

### 地表观察

紫金港地图包含 103 块地表。导入器优先保留 OSM 的 `description:zh` 或 `description`。对于缺少描述的地表，构建脚本将地表 ID、类别、名称、材质、东西及南北跨度和相关标签分批交给模型，在 `ground_surfaces[].description` 保存结果。描述供仿真使用，运行 `look` 无需模型。

观察按玩家到地表多边形的最短距离判断。站在湖心岛上时，脚下是岛上的草地，湖水的距离从最近的岸线算起。地表不影响寻路。旧的联机部署需要先停止，再按[启动实验](#启动实验)的步骤重新编译、构建和启动。

### 模型配置

设置 `LLM_BASE_URL`、`LLM_MODEL`、`LLM_API_KEY` 环境变量，或用 `--env-file` 指定本地配置文件。同名环境变量优先。默认读取 `build_map.py` 所在目录的 `.env`。读取配置文件需要 `python-dotenv`，脚本会在当前 Python 缺少依赖时尝试仓库的 `.venv/bin/python`。
脚本向模型的 `/chat/completions` 接口发送区域、建筑标识、相关标签、已知属性、待补全字段和轮廓面积，不发送完整几何或图片。
默认每批 8 条，建筑和地表分开请求。首次请求一并补全建筑属性、描述和短名（`display_name`）。数据齐全时跳过模型配置和请求。

脚本逐项校验模型回答和旧缓存。若有遗漏或格式错误，每批最多再向模型补问两次。已通过校验的属性会作为上下文保留，模型只需填写仍缺失的字段。例如某栋楼缺少 `style` 时，模型会看到已知的层数、墙面和屋顶等信息，只需推断建筑风格。地表仅补问缺少有效描述的记录。

完整批次分别缓存在 `.runtime/buildings/` 和 `.runtime/surfaces/`。如果补问后仍有缺项，脚本会列出地物 ID 和字段，保留原地图。重跑相同命令可复用已完成的批次。所有批次校验通过且地图成功生成后，脚本才会替换地图输出文件。

## 编译和切换地图

```bash
# 从原始数据生成主图书馆片区，另存到 .runtime/
python3 build_map.py --input data/zijingang.json --center 30.3048 120.0755 \
    --radius 150 --output .runtime/small.json
python3 experiment.py --map .runtime/small.json --output .runtime/small-world
docker compose -f .runtime/small-world/docker-compose.yml build
python3 start.py --output .runtime/small-world
```

编译和启动使用相同的 `--output`，构建时用 `-f` 指向该目录中的 `docker-compose.yml`。切回已构建的默认部署时，先停止自定义部署，再运行 `python3 start.py`。地图要放在部署目录外。同一路径上的地图更新后，重启即可加载。单人预览使用 `python3 start.py play --map .runtime/small.json`，不会修改部署。

## 转换规则

[EmuVistaSim 的 OSM 插件](../../emuvista/services/EmuVistaSim/plugins/osm/) 负责读取本地数据、坐标投影、道路和建筑转换及出生点选择。H40 提供紫金港、玉泉的查询示例。其他示例可直接调用 [`osm.load_map()`](../../emuvista/services/EmuVistaSim/README.md#openstreetmap-import)。

- 以查询中心为原点，按 WGS84 中心点的经纬度比例换算米制坐标。+X 向东，+Y 向北，Z 为 0。
  此近似适用于街区。道路按折点分段并裁到圆内，宽度优先使用米制 `width`，缺失时按道路等级估算。
  地图启用 `round_road_caps`。每段中心线两端以半个路宽为半径补圆，路口和弯道外侧连续，断头路和裁剪边界也会伸出半个路宽。
  Play 和位置查询使用同一轮廓。UE 将所有路面取并集后再三角化，保留环路内的空地。道路 ID、中心线和出生点计算不变。
  忽略标为 `tunnel=yes` 的道路。校内桥梁与地面道路仍在同一平面。
- 建筑按外轮廓包围盒中心筛选，保留完整外轮廓。多边形关系按外环拆分，暂不处理内院空洞。
  导航模块按轴对齐包围盒避障，狭窄通道可能无法通行。
- 对于带有已识别用途的闭合区域，若未标为建筑，则在 `sites` 中保留场所外环和内环。面积按投影后的外环面积扣除内环计算。Play 用虚线标出边界，悬停在边界上或在附近执行 `look` 可查看用地面积。场所不生成 UE 楼体，不改变地表和寻路。例如玉泉地图中的校医院用地约 3,790 平方米，医院楼体轮廓仍需单独提供。
- 优先读取 `shop`、`office`、`amenity`、`tourism` 和 `building:use`。
  仅有点坐标的商店等兴趣点（POI）归入包含它的最小建筑，地点的名称和用途会保留在地图的 `description` 中。
  没有建筑轮廓的地点若未标注名称，则使用已有用途或具体建筑类别。两者都缺失时保留地物 ID 作为名称。
  没有轮廓的已识别地点采用 4 m × 4 m 占位，位置来自 OSM，占地可能与周边重叠。
- 底图仅为宿舍生成室内。超市、商品和经营者由 `customize.example.py` 添加。
  没有建筑轮廓也没有地点标记的空白区域会保持空白。

## 数据许可

样例数据和基于 OSM 生成的地图数据 © [OpenStreetMap contributors](https://www.openstreetmap.org/copyright)，
按 [ODbL 1.0](https://opendatacommons.org/licenses/odbl/1-0/) 提供。
公开展示或分发时请保留署名和许可信息，并遵守衍生数据库共享要求。

## 检查生成结果

先用 `python3 start.py play --map map_yuquan.json` 预览玉泉底图，在网页中执行 `look` 和 `rooms 32舍`。停止预览后，用 `python3 experiment.py --map map_yuquan.json` 编译，检查 `output/docker-compose.yml` 和 `output/hnode_171_emuvistasim/Dockerfile` 是否生成。

在仓库根目录运行 `python3 tests/run_examples.py compile H40` 或 `python3 tests/run_examples.py compile E99`。测试工具在独立目录中运行，不会复制 Git 忽略的本地地图。H40 使用 [map.example.json](map.example.json)，E99 使用自己的 [example.json](../../experiments/E99_virtual_world_with_agents/example.json)。

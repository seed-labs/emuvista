# 下载街区数据并生成底图

下文命令从项目根目录执行，使用 Python 3.10+。已有 Overpass 原始 JSON 时可直接[生成底图](#生成底图)。默认启用模型补全，首次使用请查看[模型配置](#模型配置)。使用 `--offline` 时只需 Python 标准库。

## 下载原始数据

打开 Overpass Turbo（<https://overpass-turbo.eu/>），按下列两种方式之一准备查询。

### 查询任意街区

搜索目标地点，平移和缩放地图，让视野覆盖目标街区。首次尝试建议只选几条街道。把下面的查询粘贴到编辑器中，`{{bbox}}` 会使用当前地图视野。导出时将文件保存为 `/tmp/area.json`。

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

### 查询指定校区

打开表中的查询文件，复制全文到编辑器。查询使用固定的中心和半径，无需调整地图视野。

| 校区 | 查询文件 | 中心纬度、经度 | 半径 | 保存路径 |
| --- | --- | --- | --- | --- |
| 玉泉 | [yuquan/query.overpassql](yuquan/query.overpassql) | `30.26655 120.11692` | 700 米 | `map/regions/yuquan/raw.json` |
| 紫金港 | [zijingang/query.overpassql](zijingang/query.overpassql) | `30.306 120.08075` | 700 米 | `map/regions/zijingang/raw.json` |

要查询其他圆形区域，复制一份查询文件，替换其中所有的范围表达式。例如 `(around:700,30.26655,120.11692)` 中的三个数字依次是半径（米）、WGS84 纬度、经度。

### 导出和检查

1. 点击「运行」。查询超时可缩小范围后重试。
2. 点击「导出」，下载**原始 OSM 数据**，按上表保存，缺少的目录可自行创建。建图脚本无法直接导入 GeoJSON。
3. 确认文件顶层有 `elements` 数组，道路和建筑轮廓有 `geometry` 坐标。若文件含非空的 `remark`，请检查查询错误并重新下载。

## 生成底图

只需指定 `--input`，输入可以是任意目录中的原始导出。省略 `--output` 时写入输入文件旁的 `base_map.json`。同一目录存放多份输入时，请指定各自的输出文件名。省略 `--name` 时使用原点坐标命名。

```sh
python3 map/build_base_map.py --input /tmp/area.json --output /tmp/area.base.json
python3 map/build_base_map.py --input map/regions/yuquan/raw.json --name 浙江大学玉泉校区
python3 map/build_base_map.py --input map/regions/zijingang/raw.json --name 浙江大学紫金港校区
```

构建成功后，E41 和 E99 可直接复用[玉泉底图](../README.md#加载和定制)。H40 可以直接预览同一份底图。

```sh
cd examples/H40_build_map_from_realworld
python3 start.py play --base ../../map/regions/yuquan/base_map.json
```

## 模型配置

脚本默认读取 `map/.env`，估计建筑缺失属性并生成地表描述。首次配置可复制[配置模板](../.env.example)，在 `map/.env` 中填写 `LLM_BASE_URL`、`LLM_MODEL` 和 `LLM_API_KEY`。环境变量优先。请勿提交密钥。以下命令从项目根目录执行。

```sh
cp -n map/.env.example map/.env
python3 -m pip install python-dotenv
# 填写 map/.env 后运行
python3 map/build_base_map.py --input map/regions/yuquan/raw.json --name 浙江大学玉泉校区
```

可通过 `--env-file 路径` 指定其他配置文件。缓存未命中时会请求模型服务，可能产生费用。使用 `--offline` 跳过模型调用和补全缓存，已有底图的加载与实验定制始终离线运行。

模型接口需要支持 `/chat/completions` 和 JSON 对象响应。模型收到地图名称、地物 ID、标签、已有属性和尺寸摘要。默认每批 8 个地物，可用 `--batch-size` 调整。成功的结果缓存在 `map/.runtime/buildings/` 和 `map/.runtime/surfaces/`，校验失败时每批最多补问两次。

## 转换规则

脚本以原始数据中第一个有效经纬度为原点，按输入顺序检查节点、几何顶点和关系成员。范围由查询语句控制，导入时保留所有支持的地物，包括延伸到选区外的完整道路和轮廓。重新下载后，数据顺序变化可能导致原点变化。

[OSM 导入器](../osm/) 使用适合街区尺度的局部平面投影。

| 地物 | 处理方式 |
| --- | --- |
| 道路 | 按折点分段，优先读取米制 `width`，缺失时按道路等级估算。路段使用圆形端部。跳过 `tunnel=yes`，桥梁与地面道路处在同一平面。 |
| 建筑 | 保留外轮廓，多边形关系按外环拆分。暂不处理建筑内院空洞。寻路按轴对齐包围盒避障，部分狭窄通道可能无法通行。 |
| 兴趣点 | 建筑内的商店等地点归入包含它的最小建筑。独立的已识别地点缺少轮廓时，用 4 m × 4 m 占位。 |
| 场所 | 有已识别用途的非建筑闭合区域存入 `sites`，保留外环和内环。Play 用虚线标出边界，场所范围不阻挡通行。 |
| 地表 | 水域、草地、铺装等存入 `ground_surfaces`。优先采用 OSM 描述，缺失时可由模型补全。地表不影响寻路。 |

Git 忽略示例路径下的原始 JSON 和底图文件。为便于复现，请保留原始 JSON、其中的 `osm3s.timestamp_osm_base`、建图参数和最终地图。建筑描述和外观可能包含模型估计值，实地信息请另行核实。

地图数据许可和署名要求见 [共享地图说明](../README.md)。

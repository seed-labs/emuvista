# 下载街区数据并生成底图

使用 Python 3.10+。下文的命令都在 H40 的 `data/` 目录执行。在 H40 目录下运行 `cd data` 即可进入。如果从仓库根目录开始，请运行以下命令。

```bash
cd examples/H40_build_map_from_realworld/data
```

已有 Overpass 原始 JSON 时，可跳到[模型配置](#模型配置)或[生成底图](#生成底图)。

## 下载原始数据

打开 Overpass Turbo（<https://overpass-turbo.eu/>），按下列两种方式之一准备查询。

### 查询任意街区

搜索目标地点，平移和缩放地图，让视野覆盖目标街区。首次尝试建议只选几条街道。把下面的查询粘贴到编辑器中，`{{bbox}}` 会使用当前地图视野。导出时将文件保存为 `area.json`。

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

| 校区 | 查询文件 | 中心纬度、经度 | 半径 | 在本目录保存为 |
| --- | --- | --- | --- | --- |
| 玉泉 | [yuquan.overpassql](yuquan.overpassql) | `30.26655 120.11692` | 700 米 | `yuquan.json` |
| 紫金港 | [zijingang.overpassql](zijingang.overpassql) | `30.306 120.08075` | 700 米 | `zijingang.json` |

要查询其他圆形区域，复制一份查询文件，替换其中所有的范围表达式。例如 `(around:700,30.26655,120.11692)` 中的三个数字依次是半径（米）、WGS84 纬度、经度。

### 导出和检查

1. 点击「运行」。查询超时可缩小范围后重试。
2. 点击「导出」，下载**原始 OSM 数据**，按上文的文件名存入当前目录。建图脚本无法直接导入 GeoJSON。
3. 确认文件顶层有 `elements` 数组，道路和建筑轮廓有 `geometry` 坐标。若文件含非空的 `remark`，请检查查询错误并重新下载。

## 模型配置

如果原始数据缺少建筑属性或地表描述，[build_map.py](../build_map.py) 会调用文本模型补全。输入数据已完整时可跳过本节。

首次配置时，复制[配置模板](../.env.example)到 H40 目录并安装 [python-dotenv](../../../requirements.txt)。已有 `../.env` 时无需再次复制。

```bash
cp -n ../.env.example ../.env
python3 -m pip install python-dotenv
```

在 `../.env` 中填写接口地址 `LLM_BASE_URL`、模型名 `LLM_MODEL` 和密钥 `LLM_API_KEY`。脚本会在地址后追加 `/chat/completions`，接口需支持 JSON 对象响应。请勿提交密钥。

- 可用 `--env-file 路径` 指定其他配置文件。同名环境变量优先。
- 模型会收到区域背景、地物标识、相关标签、已有属性和尺寸等摘要。脚本不会发送完整几何或图片。`--region` 可指定区域背景，默认使用 `--name`。
- 建筑和地表分批处理，`--batch-size` 默认为 8。完整批次缓存在 `../.runtime/buildings/` 和 `../.runtime/surfaces/`。校验失败时每批最多补问两次。中断后可重跑原命令，复用已完成的批次。

## 生成底图

按输入文件选择一条命令。只有 `--input` 必填。默认输出为 H40 目录的 `map.json`。要保留多份底图，请用 `--output` 指定不同文件名。

```bash
# 任意街区
python3 ../build_map.py --input area.json

# 玉泉
python3 ../build_map.py --input yuquan.json \
    --name 浙江大学玉泉校区 --output ../map_yuquan.json

# 紫金港
python3 ../build_map.py --input zijingang.json \
    --name 浙江大学紫金港校区 --output ../map.json
```

如果已按[教学楼说明](../README.md#教学楼)在 H40 目录准备了 `classrooms.json`，可以在建图时应用教室配置。

```bash
python3 ../build_map.py --input area.json --classrooms ../classrooms.json --output ../school.json
```

脚本只读原始 JSON，生成成功后才替换输出文件，并打印坐标原点、地物数量和底图路径。完成后执行 `cd ..`，按[快速预览](../README.md#快速预览)检查地图。

## 转换规则

查询范围只用于下载。脚本以原始 JSON 中第一个有效经纬度为原点，转换所有支持的地物，保留延伸到查询范围外的完整道路和轮廓。重新导出后，地物顺序变化可能导致同一地点的地图坐标改变。

[OSM 导入器](../../../emuvista/services/EmuVistaSim/plugins/osm/) 使用适合街区尺度的局部平面投影。H40 按以下规则处理数据。

| 地物 | 处理方式 |
| --- | --- |
| 道路 | 按折点分段，优先读取米制 `width`，缺失时按道路等级估算。路段使用圆形端部。跳过 `tunnel=yes`，桥梁与地面道路处在同一平面。 |
| 建筑 | 保留外轮廓，多边形关系按外环拆分。暂不处理建筑内院空洞。寻路按轴对齐包围盒避障，部分狭窄通道可能无法通行。 |
| 兴趣点 | 建筑内的商店等地点归入包含它的最小建筑。独立的已识别地点缺少轮廓时，用 4 m × 4 m 占位。 |
| 场所 | 有已识别用途的非建筑闭合区域存入 `sites`，保留外环和内环。Play 用虚线标出边界，场所范围不阻挡通行。 |
| 地表 | 水域、草地、铺装等存入 `ground_surfaces`。优先采用 OSM 描述，缺失时可由模型补全。地表不影响寻路。 |

Git 忽略本目录下载的 JSON 和默认底图文件。为便于复现，请保留原始 JSON、其中的 `osm3s.timestamp_osm_base`、建图参数和最终地图。建筑描述和外观可能包含模型估计值，实地信息请另行核实。

地图数据许可和署名要求见 [H40 数据许可](../README.md#数据许可)。

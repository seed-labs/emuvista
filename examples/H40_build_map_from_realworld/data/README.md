# 下载街区数据并生成地图

**以下命令都在 `examples/H40_build_map_from_realworld/data/` 目录执行。** [H40](../map.example.json) 和 [E99](../../../experiments/E99_virtual_world_with_agents/example.json) 各自附带示例地图，可直接运行。需要为 E99 搭建真实校园时选玉泉校区。已有原始 JSON 时可以跳过下载，已有底图时可以直接定制。

## 1. 用 Overpass Turbo 下载原始 JSON

| 校区 | 查询文件 | 中心纬度、经度 | 半径 | 在本目录保存为 |
| --- | --- | --- | --- | --- |
| 玉泉（E99） | [yuquan.overpassql](yuquan.overpassql) | `30.26655 120.11692` | 700 米 | `yuquan.json` |
| 紫金港 | [zijingang.overpassql](zijingang.overpassql) | `30.306 120.08075` | 700 米 | `zijingang.json` |

1. 打开表中的查询文件，复制全文，包含开头的 `[out:json]` 和末尾的 `out geom;`。
2. 打开 [Overpass Turbo](https://overpass-turbo.eu/)，用复制的内容替换编辑器中的查询，点击「运行」。
3. 查询完成后，点击「导出」，下载**原始 OSM 数据**，按表中的文件名保存。建图脚本读取 Overpass JSON，无法直接导入 GeoJSON。
4. 确认文件顶层有 `elements` 数组，道路和建筑轮廓有 `geometry` 坐标。若文件含非空的 `remark`，请检查查询错误并重新下载。

要查询其他街区，复制一份查询文件，把其中**所有** `(around:700,30.26655,120.11692)`（以玉泉为例）替换为目标范围。三个数字依次是半径（米）、WGS84 纬度、经度。建图时使用相同的中心和半径。

## 2. 生成底图

使用 Python 3.10+。如果原始数据缺少建筑属性或地表描述，[build_map.py](../build_map.py) 会调用文本模型补全。请设置 `LLM_BASE_URL`、`LLM_MODEL` 和 `LLM_API_KEY` 环境变量，或将它们写入上一级目录的 `../.env`。读取配置文件需要 `python-dotenv`。已有 E99 配置时，可在下方命令末尾加 `--env-file ../../../experiments/E99_virtual_world_with_agents/.env`。详见[模型配置](../README.md#模型配置)。

根据下载的校区选择一条命令。脚本只读原始 JSON，重复运行会替换指定的输出文件。

```bash
# 玉泉
python3 ../build_map.py --input yuquan.json --center 30.26655 120.11692 \
    --radius 700 --name 浙江大学玉泉校区 --output ../map_yuquan.json

# 紫金港
python3 ../build_map.py --input zijingang.json --center 30.306 120.08075 \
    --radius 700 --name 浙江大学紫金港校区 --output ../map.json
```

预览玉泉底图时运行下方命令，打开 <http://127.0.0.1:8088/>。预览紫金港时把地图路径换成 `../map.json`。

```bash
python3 ../start.py play --map ../map_yuquan.json
# 预览结束后停止服务
python3 ../start.py play --stop
```

## 3. 为 E99 定制玉泉地图

只预览底图时可跳过此步。[customize.example.py](../customize.example.py) 读取玉泉底图和 [E99 居民名单](../../../experiments/E99_virtual_world_with_agents/personas.json)，离线分配床位和私人物品，设置求是生活超市与出生点。

```bash
python3 ../customize.example.py --base-map ../map_yuquan.json \
    --output ../../../experiments/E99_virtual_world_with_agents/map.json
```

完成后按 [E99 README](../../../experiments/E99_virtual_world_with_agents/README.md) 编译实验。日常启动可复用现有地图。调整住宿、商品或出生点时，按 [H40 定制说明](../README.md#3-为-e99-定制玉泉地图可选) 修改本地副本，复用底图重新定制并编译即可。

Git 忽略本目录下载的 JSON 和上述地图输出。建议保留原始 JSON 和其中的 `osm3s.timestamp_osm_base`，方便复现实验。重新查询后若找不到宿舍、超市或出生路段，请核对底图中的建筑和道路 ID。

地图数据 © [OpenStreetMap contributors](https://www.openstreetmap.org/copyright)，按 [ODbL 1.0](https://opendatacommons.org/licenses/odbl/1-0/) 提供。

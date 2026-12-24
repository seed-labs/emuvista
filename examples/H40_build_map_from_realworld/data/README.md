# 下载街区数据并生成底图

**以下命令都在 `examples/H40_build_map_from_realworld/data/` 目录执行。** 已有 Overpass 原始 JSON 时，可直接从第 2 步开始。

## 1. 用 Overpass Turbo 下载原始 JSON

| 校区 | 查询文件 | 中心纬度、经度 | 半径 | 在本目录保存为 |
| --- | --- | --- | --- | --- |
| 玉泉 | [yuquan.overpassql](yuquan.overpassql) | `30.26655 120.11692` | 700 米 | `yuquan.json` |
| 紫金港 | [zijingang.overpassql](zijingang.overpassql) | `30.306 120.08075` | 700 米 | `zijingang.json` |

1. 打开表中的查询文件，复制全文，包含开头的 `[out:json]` 和末尾的 `out geom;`。
2. 打开 Overpass Turbo（<https://overpass-turbo.eu/>），用复制的内容替换编辑器中的查询，点击「运行」。
3. 查询完成后，点击「导出」，下载**原始 OSM 数据**，按表中的文件名保存。建图脚本读取 Overpass JSON，无法直接导入 GeoJSON。
4. 确认文件顶层有 `elements` 数组，道路和建筑轮廓有 `geometry` 坐标。若文件含非空的 `remark`，请检查查询错误并重新下载。

要查询其他街区，复制一份查询文件，把其中**所有** `(around:700,30.26655,120.11692)`（以玉泉为例）替换为目标范围。三个数字依次是半径（米）、WGS84 纬度、经度。中心和半径只用于下载。建图脚本以 JSON 中首个有效坐标为原点，转换所有支持的地物，保留延伸到查询范围外的完整道路和轮廓。

## 2. 生成底图

使用 Python 3.10+。如果原始数据缺少建筑属性或地表描述，[build_map.py](../build_map.py) 会调用文本模型补全。首次配置时，在本目录运行 `cp -n ../.env.example ../.env`，按[配置模板](../.env.example)填写 `../.env` 中的接口地址、模型名和密钥。也可以直接使用环境变量或通过 `--env-file 路径` 指定其他文件。详见[模型配置](../README.md#模型配置)。

根据下载的校区选择一条命令。脚本只读原始 JSON，重复运行会替换指定的输出文件。

```bash
# 玉泉
python3 ../build_map.py --input yuquan.json \
    --name 浙江大学玉泉校区 --output ../map_yuquan.json

# 紫金港
python3 ../build_map.py --input zijingang.json \
    --name 浙江大学紫金港校区 --output ../map.json
```

生成成功后，脚本会打印地物数量和底图路径。Git 忽略本目录下载的 JSON 和上述底图文件。建议保留原始 JSON 和其中的 `osm3s.timestamp_osm_base`，方便复现建图结果。

地图数据 © [OpenStreetMap contributors](https://www.openstreetmap.org/copyright)，按 [ODbL 1.0](https://opendatacommons.org/licenses/odbl/1-0/) 提供。

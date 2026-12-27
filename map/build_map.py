#!/usr/bin/env python3
"""从任意 Overpass 原始 JSON 生成可复用的地理底图。"""

import argparse
import os
import sys
from importlib.util import find_spec
from pathlib import Path

HERE = Path(__file__).resolve().parent
if __name__ == "__main__":
    sys.path.insert(0, str(HERE.parent))

from emuvista.services.EmuVistaSim.plugins.osm import MapBase
from emuvista.services.EmuVistaSim.plugins.osm.model import ModelEnrichment

DEFAULT_ENV = HERE / ".env"


def model_env(env_file=None):
    if env_file is not None:
        return Path(env_file).expanduser()
    return DEFAULT_ENV if DEFAULT_ENV.is_file() else None


def build_base(source, *, name=None, enrich=True, env_file=None, batch_size=8, region=None):
    """Import the full export in its original order. Overpass controls the extent."""
    model = ModelEnrichment(HERE / ".runtime", model_env(env_file), batch_size, region) if enrich else None
    return MapBase.from_overpass(source, name=name, enrichment=model)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, required=True, help="本地 Overpass JSON（out geom）")
    parser.add_argument("--output", type=Path, help="默认写入输入文件同目录的 base_map.json")
    parser.add_argument("--name", help="地图名称，默认使用原点坐标命名")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--offline", dest="enrich", action="store_false", help="跳过模型补全，仅使用原始数据")
    mode.add_argument("--enrich", action="store_true", help="使用模型补全建筑和地表的缺失属性（默认）")
    parser.set_defaults(enrich=True)
    parser.add_argument("--env-file", type=Path, help="默认读取 map/.env，同名环境变量优先")
    parser.add_argument("--batch-size", type=int, default=8, help="每批补全的地物数量，默认 8")
    args = parser.parse_args()
    raw = args.input.expanduser()
    output = args.output.expanduser() if args.output else raw.parent / "base_map.json"
    env = model_env(args.env_file)
    if output.resolve() in {p.resolve() for p in (raw, env, DEFAULT_ENV) if p}:
        parser.error("输出不能覆盖输入。")
    # Use the project's installed python-dotenv when the system Python lacks it.
    python = HERE.parent / ".venv/bin/python"
    if (args.enrich and env and not find_spec("dotenv")
            and python.is_file() and Path(sys.executable) != python):
        os.execv(python, [str(python), *sys.argv])
    try:
        base = build_base(raw, name=args.name, enrich=args.enrich, env_file=env, batch_size=args.batch_size)
        base.save(output)
    except (OSError, ValueError, KeyError, TypeError, IndexError) as exc:
        parser.exit(1, f"底图生成失败：{exc}\n")
    print(f"{base.name} · 原点 {base.center} · {len(base.geometry.roads)} 段道路，"
          f"{len(base.geometry.buildings)} 栋建筑 → {output}")
    print("© OpenStreetMap contributors · ODbL 1.0 · https://www.openstreetmap.org/copyright")


if __name__ == "__main__":
    main()

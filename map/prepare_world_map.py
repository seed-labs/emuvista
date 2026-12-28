"""Select or generate a playable map for export, preview or deployment."""

import argparse
from pathlib import Path

from emuvista.deployment_paths import project_name
from map.osm import MapBase

ROOT = Path(__file__).resolve().parent
EXAMPLE = ROOT / "example.json"
RUNTIME = ROOT / ".runtime"


def add_map_arguments(parser, *, export=False):
    source = parser.add_mutually_exclusive_group()
    source.add_argument("--base", type=Path, help="Shared geographic base (base_map.json)")
    if export:
        source.add_argument("--input", type=Path, help="Raw Overpass export for an offline preview")
    else:
        source.add_argument("--map", type=Path, help="Mount a playable WorldMap directly, skipping customization")


def default_interiors(base: MapBase):
    """Select dining templates from the loaded geography, including offline exports."""
    interiors = {}
    for building in base.geometry.buildings:
        if building.rooms:
            continue
        kind = (building.building_profile or {}).get("building_type")
        if kind in (None, "generic") and building.name.endswith(("食堂", "膳堂")):
            kind = "canteen"
        if kind in ("canteen", "restaurant"):
            interiors[building.id] = {"prefab": kind}
    return interiors


def generate_from_source(here, scenario, args, target, *, protected=()):
    raw = getattr(args, "input", None)
    plan = dict(scenario)
    configured = plan.pop("base", None)
    source = args.base or configured
    if not raw and not source:
        raise ValueError("请在场景中指定底图，或使用 --base 或 --input。")
    protected = {*protected, EXAMPLE, ROOT / ".env", here / ".env", here / "customize.py"}
    for path in (configured, args.base, raw):
        if path:
            path = Path(path).expanduser()
            protected.update((path, path.parent / "raw.json", path.parent / "base_map.json"))
    if target.expanduser().resolve() in {p.expanduser().resolve() for p in protected}:
        raise ValueError("地图输出路径不能覆盖基础数据或配置。")
    base = MapBase.from_overpass(raw) if raw else MapBase.load(source)
    plan["interiors"] = {**default_interiors(base), **plan.get("interiors", {})}
    return base.instantiate(**plan, output=target)


def validate_map_path(map_path, output):
    """Keep a mounted map outside the directory replaced during compilation."""
    path = map_path.expanduser().resolve()
    if path.is_relative_to(output.expanduser().resolve()):
        raise ValueError("请将地图放在部署目录之外。")
    if not path.is_file():
        raise ValueError(f"找不到 {path}，请用 --map 指定已有地图。")
    return path


def prepare_world_map(here, scenario, args, *, preview=False, validate_scenario=None):
    """Keep generated maps outside the directory replaced by emu.compile()."""
    if args.map:
        if preview:
            return args.map.expanduser().resolve()
        return validate_map_path(args.map, args.output)
    configured = scenario.get("base")
    if not args.base and (not configured or not Path(configured).expanduser().exists()):
        return EXAMPLE if preview else validate_map_path(EXAMPLE, args.output)
    if preview:
        path = RUNTIME / "previews" / here.name / f"play-{args.port}.json"
    else:
        path = RUNTIME / "worlds" / project_name(here.name, args.output) / "map.json"
        if path.resolve().is_relative_to(args.output.resolve()):
            raise ValueError("请将部署输出目录与地图目录分开。")
    if validate_scenario:
        validate_scenario(scenario)
    generate_from_source(here, scenario, args, path)
    return path


def export_map(here, scenario, *, protected=()):
    parser = argparse.ArgumentParser(description="Export a playable map without compiling the experiment.")
    add_map_arguments(parser, export=True)
    parser.add_argument("--output", type=Path, default=RUNTIME / "previews" / here.name / "map.json")
    args = parser.parse_args()
    try:
        world = generate_from_source(here, scenario, args, args.output, protected=protected)
    except (KeyError, TypeError, ValueError, OSError) as error:
        parser.exit(1, f"地图生成失败：{error}\n")
    print(f"{world.name} · {len(world.buildings)} 栋建筑 → {args.output}")

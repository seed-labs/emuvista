"""Select the shared geographic base and build an isolated map for one deployment."""

import argparse
from pathlib import Path

from emuvista.services.EmuVistaSim.plugins.osm import MapBase
from emuvista.services.EmuVistaSim.plugins.play.deployment import (
    project_name,
    validate_map,
)
from emuvista.services.EmuVistaSim.world.map_objects.assets import read_object

ROOT = Path(__file__).resolve().parent
EXAMPLE = ROOT / "example.json"
RUNTIME = ROOT / ".runtime"


def add_map_arguments(parser, *, export=False, housing=True):
    source = parser.add_mutually_exclusive_group()
    source.add_argument("--base", type=Path, help="Shared geographic base (base_map.json)")
    if export:
        source.add_argument("--input", type=Path, help="Raw Overpass export for an offline preview")
    else:
        source.add_argument("--map", type=Path, help="Mount a playable WorldMap directly, skipping customization")
    if housing:
        parser.add_argument("--annotations", type=Path, help="Housing assignments (JSON)")
    else:
        parser.set_defaults(annotations=None)
    parser.add_argument("--classrooms", type=Path, help="Classroom plan (JSON)")


def customize(here, region, scenario, args, target):
    raw = getattr(args, "input", None)
    source = args.base or region / "base_map.json"
    personas = here / "personas.json"
    protected = (
        source,
        region / "base_map.json",
        region / "raw.json",
        raw,
        personas,
        here / "initial.json",
        EXAMPLE,
        ROOT / ".env",
        here / ".env",
        here / "customize.py",
        args.annotations,
        args.classrooms,
    )
    if target.expanduser().resolve() in {p.expanduser().resolve() for p in protected if p}:
        raise ValueError("地图输出路径不能覆盖基础数据或配置。")
    if raw:
        base = MapBase.from_overpass(raw)
    else:
        base = MapBase.load(source)
    plan = dict(scenario)
    if args.annotations:
        plan["housing"] = read_object(args.annotations.expanduser())
    if args.classrooms:
        plan["classrooms"] = read_object(args.classrooms.expanduser())
    if "housing" in plan:
        plan["residents"] = [p["name"] for p in read_object(personas)["personas"]]
    return base.instantiate(**plan, output=target)


def experiment_map(here, region, scenario, args, *, preview=False):
    """Keep generated maps outside the directory replaced by emu.compile()."""
    if args.map:
        if args.annotations or args.classrooms:
            raise ValueError("--map 指定成品地图，不能同时指定住宿或教室方案。")
        if preview:
            return args.map.expanduser().resolve()
        return validate_map(args.map, args.output)
    if not args.base and not (region / "base_map.json").exists():
        if args.annotations or args.classrooms:
            raise ValueError("场景定制需要先生成 base_map.json。")
        return EXAMPLE if preview else validate_map(EXAMPLE, args.output)
    if preview:
        path = RUNTIME / "previews" / here.name / f"play-{args.port}.json"
    else:
        path = RUNTIME / "worlds" / project_name(here.name, args.output) / "map.json"
        if path.resolve().is_relative_to(args.output.resolve()):
            raise ValueError("请将部署输出目录与地图目录分开。")
    customize(here, region, scenario, args, path)
    return path


def export_map(here, region, scenario):
    parser = argparse.ArgumentParser(description="Export a playable map without compiling the experiment.")
    add_map_arguments(parser, export=True)
    parser.add_argument("--output", type=Path, default=RUNTIME / "previews" / here.name / "map.json")
    args = parser.parse_args()
    try:
        world = customize(here, region, scenario, args, args.output)
    except (KeyError, TypeError, ValueError, OSError) as error:
        parser.exit(1, f"地图生成失败：{error}\n")
    print(f"{world.name} · {len(world.buildings)} 栋建筑 → {args.output}")

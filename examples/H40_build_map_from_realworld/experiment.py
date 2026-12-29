#!/usr/bin/env python3
"""用 H00 的 compact 拓扑编译 H40，只在 AS171 部署 EmuVistaSim。"""

import argparse
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT))

from emuvista.services.EmuVistaSim.plugins.play import deployment
from emuvista.services.EmuVistaSim.world.world_map import WorldMap

DEFAULT_OUTPUT = HERE / "output"


def default_map():
    local = HERE / "map.json"
    return local if local.exists() else HERE / "map.example.json"


def build_emulator(map_path):
    from examples.H00_mini_internet import build_emulator as mini_internet

    emu = mini_internet(topology="compact", service_asns=(deployment.ASN,))
    deployment.install_game(emu, map_path)
    return emu


def compose_file(output):
    # Also accept the original two-container H40 configuration for migration.
    try:
        return deployment.compose_file("H40", output)
    except ValueError:
        path = output.expanduser().resolve() / "docker-compose.yml"
        if path.is_file():
            try:
                old = json.loads(path.read_text(encoding="utf-8"))
                if old["name"].startswith("h40-") and set(old["services"]) == {"emuvistasim", "play"}:
                    return path
            except (ValueError, KeyError, TypeError, AttributeError):
                pass
        raise


def compile_experiment(map_path, output):
    from seedemu.compiler import Docker, Platform

    compose = compose_file(output)
    output = compose.parent
    map_path = deployment.validate_map(map_path, output)
    world = WorldMap.load(map_path)
    emu = build_emulator(map_path)
    emu.render()
    with deployment.staged_deployment("H40", output) as stage:
        emu.compile(Docker(platform=Platform.AMD64), str(stage))
    print(f"{world.name} → {compose}", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--map", type=Path, default=default_map(), help="默认使用 map.json，缺失时使用 map.example.json")
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT, help="部署目录，默认 output/")
    args = parser.parse_args()
    deployment.require_seedemu(parser, ROOT)
    try:
        compile_experiment(args.map, args.output)
    except (OSError, KeyError, ValueError, TypeError) as exc:
        parser.exit(1, f"部署生成失败：{exc}\n")


if __name__ == "__main__":
    main()

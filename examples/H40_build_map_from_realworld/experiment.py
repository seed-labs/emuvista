#!/usr/bin/env python3
"""用 H00 的 compact 拓扑编译 H40，只在 AS171 部署 EmuVistaSim。"""

import argparse
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT))

from emuvista.services.EmuVistaSim.plugins.play import deployment
from emuvista.services.EmuVistaSim.world.world_map import WorldMap
from map.experiment import add_map_arguments, experiment_map
from map.yuquan import DIRECTORY


def build_emulator(map_path):
    from examples.H00_mini_internet import build_emulator as mini_internet

    emu = mini_internet(topology="compact", service_asns=(deployment.ASN,))
    deployment.install_game(emu, map_path)
    return emu


def compile_experiment(map_path, output):
    from seedemu.compiler import Docker, Platform

    compose = deployment.compose_file("H40", output)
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
    add_map_arguments(parser, housing=False)
    parser.add_argument("--output", type=Path, default=HERE / "output", help="部署目录，默认 output/")
    args = parser.parse_args()
    deployment.require_seedemu(parser, ROOT)
    try:
        path = experiment_map(HERE, DIRECTORY, {}, args)
        compile_experiment(path, args.output)
    except (OSError, KeyError, ValueError, TypeError) as exc:
        parser.exit(1, f"部署生成失败：{exc}\n")


if __name__ == "__main__":
    main()

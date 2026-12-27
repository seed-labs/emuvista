#!/usr/bin/env python3
"""启动 H40 的 Mini Internet、EmuVistaSim 和本机 Play。使用 play 子命令可直接预览地图。"""

import sys
from contextlib import contextmanager
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))

from emuvista.services.EmuVistaSim.plugins.play.client import OnlinePlayer, game_handler
from emuvista.services.EmuVistaSim.plugins.play.launcher import launch, running_world
from map.experiment import add_map_arguments, experiment_map
from map.yuquan import DIRECTORY


@contextmanager
def online(args):
    with running_world(args):
        yield game_handler(online=OnlinePlayer(args.name, args.output), osm=True, experiment="H40")


def configure(parser, preview):
    add_map_arguments(preview, housing=False)
    preview.set_defaults(resolve_map=lambda args: experiment_map(HERE, DIRECTORY, {}, args, preview=True))


def main():
    launch(HERE, "H40", __doc__, online, osm=True, configure=configure)


if __name__ == "__main__":
    main()

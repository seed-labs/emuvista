"""Shared foreground and background lifecycle for Play and its SEED network."""

import argparse
import signal
import subprocess
import sys
from contextlib import contextmanager
from functools import partial
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from emuvista.services.EmuVistaSim.plugins.play.background import announce_ready, manage
from emuvista.services.EmuVistaSim.plugins.play.client import game_handler
from emuvista.services.EmuVistaSim.plugins.play.compose import compiled_world
from emuvista.services.EmuVistaSim.plugins.play.deployment import project_name

DEFAULT_PORT = 8088


def local_map(args):
    path = args.here / "map.json"
    builder = args.here / "build_map.py"
    if args.map is None and not path.exists() and builder.is_file():
        subprocess.run([sys.executable, builder], check=True)
    return (args.map or path).expanduser().resolve()


@contextmanager
def running_world(args, *, start_nodes=None):
    compose, services = compiled_world(args.experiment, args.output)
    if compose("ps", "--quiet", capture=True):
        raise RuntimeError(f"{args.experiment} 已在运行，请先停止该部署：{compose.path}")
    nodes = [name for name in services if name.startswith(("hnode_", "brdnode_", "rnode_"))]
    print(f"启动 {args.experiment} 的 SEED 节点…", flush=True)
    try:
        if start_nodes:
            start_nodes(args, compose, services, nodes)
        else:
            compose.up(nodes, timeout=180)
        yield services
    finally:
        if compose.started:
            compose("down", "--timeout", "5")


def launch(here, experiment, description, online, *, osm, configure=None):
    parser = argparse.ArgumentParser(description=description, allow_abbrev=False,
                                     usage="%(prog)s [选项] | %(prog)s play [选项]",
                                     epilog="首次联机请运行 experiment.py，再到部署目录执行 docker compose build。联机地图由 experiment.py --map 指定。")
    parser.add_argument("--output", type=Path, default=here / "output", help="部署目录，默认 output/")
    parser.add_argument("--name", default="玩家", help="联机昵称")
    preview = parser.add_subparsers(dest="command", prog=parser.prog).add_parser(
        "play", help="单人预览，无需 Docker", allow_abbrev=False)
    preview.add_argument("--map", type=Path, help="指定单人预览地图，默认 map.json")
    for mode in (parser, preview):
        mode.add_argument("--port", type=int, default=DEFAULT_PORT, help="网页端口，默认 %(default)s")
        lifecycle = mode.add_mutually_exclusive_group()
        lifecycle.add_argument("--foreground", action="store_true", help="前台运行，按 Ctrl+C 停止")
        lifecycle.add_argument("--stop", action="store_true", help="停止后台服务，联机时同时关闭本次部署的网络" if mode is parser
                               else "停止指定端口的预览服务")
    parser.set_defaults(here=here, experiment=experiment, runtime=here / ".runtime", osm=osm, after_stop=None)
    if configure:
        configure(parser, preview)
    args = parser.parse_args()
    if args.command and sys.argv[1] != args.command:
        parser.error("请将 play 放在参数之前。")
    if args.after_stop and (args.command or not args.stop):
        parser.error("清理选项仅可与联机部署的 --stop 一起使用。")
    if not 1 <= args.port <= 65535:
        parser.error("端口必须在 1 到 65535 之间。")
    args.name = args.name.strip()
    if not 0 < len(args.name) <= 80 or not args.name.isprintable():
        parser.error("昵称应为 1 至 80 个可显示字符。")
    args.output = args.output.expanduser().resolve()
    if not args.foreground:
        key = f"play-{args.port}" if args.command else project_name(experiment, args.output)
        try:
            manage(args.runtime, key, stop=args.stop, show_startup=args.command is None,
                   after_stop=partial(args.after_stop, args) if args.after_stop else None)
        except KeyboardInterrupt:
            parser.exit(130, "操作已中断。\n")
        except (ImportError, OSError, ValueError, RuntimeError, subprocess.SubprocessError) as exc:
            parser.exit(1, f"{exc}\n")
        return

    # A stop during "compose up" must unwind the network context as well.
    signal.signal(signal.SIGTERM, signal.default_int_handler)
    try:
        server = ThreadingHTTPServer(("127.0.0.1", args.port), BaseHTTPRequestHandler)
    except OSError as exc:
        parser.exit(1, f"无法监听 {args.port}，可用 --port 更换端口。{exc}\n")

    def serve(handler):
        server.RequestHandlerClass = handler
        announce_ready(f"{experiment} Play 已就绪，打开 http://127.0.0.1:{args.port}/")
        server.serve_forever()

    try:
        with server:
            if args.command == "play" and not getattr(args, "online", False):
                serve(game_handler(local_map(args), getattr(args, "actions", None), osm=osm, experiment=experiment))
            else:
                with online(args) as handler:
                    serve(handler)
    except KeyboardInterrupt:
        pass
    except (ImportError, OSError, KeyError, ValueError, TypeError, RuntimeError, subprocess.CalledProcessError) as exc:
        parser.exit(1, f"{experiment} 启动失败：{exc}\n")

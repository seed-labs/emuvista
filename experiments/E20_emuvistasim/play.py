"""Explore the example map in a browser as a single player."""
import argparse
import sys
from collections import deque
from html import escape
from http.server import ThreadingHTTPServer
from pathlib import Path
from string import Template
from threading import Lock
from urllib.parse import parse_qs

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
from services.EmuVistaSim.world.server import ResponseHandler, load_game, render_players_map


def game_handler(path: Path, actions: Path | None = None):
    world, player = load_game(path, actions)
    page = Template(Path(__file__).with_name("play.html").read_text(encoding="utf-8"))
    history = deque([("look", player.look(world))], maxlen=30)
    lock = Lock()

    class Handler(ResponseHandler):
        def do_GET(self):
            if self.path != "/":
                self.send_error(404)
                return
            with lock:
                entries = list(history)
                street_map = render_players_map(world, [("玩家位置", player.position)])
            log = "".join(
                f"<li><code>{escape(command)}</code><p>{escape(reply)}</p></li>"
                for command, reply in entries
            )
            body = page.substitute(name=escape(world.name), player=escape(player.name),
                                   log=log, street_map=street_map).encode("utf-8")
            self.respond(body, "text/html")

        def do_POST(self):
            if self.path != "/command":
                self.send_error(404)
                return
            if self.headers.get("Sec-Fetch-Site") == "cross-site":
                self.send_error(403)
                return
            try:
                length = int(self.headers.get("Content-Length", "0"))
                if not 0 < length <= 8192:
                    raise ValueError
                form = parse_qs(self.rfile.read(length).decode("utf-8"))
                command = form["command"][0].strip()
                if not 0 < len(command) <= 256:
                    raise ValueError
            except (ValueError, KeyError):
                self.send_error(400)
                return
            with lock:
                history.append((command, player.execute(command, world)))
            self.send_response(303)
            self.send_header("Location", "/")
            self.end_headers()

    return Handler


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--map", type=Path, default=HERE / "map.json")
    parser.add_argument("--actions", type=Path, help="Trusted Python file defining setup(world)")
    parser.add_argument("--bind", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8088)
    args = parser.parse_args()
    with ThreadingHTTPServer((args.bind, args.port), game_handler(args.map, args.actions)) as server:
        print(f"游戏页面：http://{args.bind}:{server.server_port}/", flush=True)
        server.serve_forever()


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        pass

"""Browser Play for a local map or the EmuVistaSim HTTP server."""

import json
import os
import socket
from collections import deque
from hashlib import sha256
from html import escape
from http.client import HTTPConnection, HTTPException
from pathlib import Path
from string import Template
from threading import Lock, Timer
from time import monotonic
from urllib.parse import parse_qs, urlsplit
from uuid import uuid4

from emuvista.services.EmuVistaSim.plugins.play.coordinates import (
    osm_avatars,
    osm_scene,
)
from emuvista.services.EmuVistaSim.world.game import load_game
from emuvista.services.EmuVistaSim.world.server import ResponseHandler
from emuvista.services.EmuVistaSim.world.views import (
    play_location,
    render_players_map,
    scene_map,
)

HERE = Path(__file__).resolve().parent


class SimConnection(HTTPConnection):
    """HTTP over the deployment's private socket, shared by Play and the observer."""

    def __init__(self, output, timeout=10):
        super().__init__("localhost", timeout=timeout)
        self.directory = output / "sim"

    def connect(self):
        self.sock = socket.socket(socket.AF_UNIX)
        self.sock.settimeout(self.timeout)
        # Linux limits socket names to 108 bytes even in deep CI workspaces.
        fd = os.open(self.directory, os.O_RDONLY | os.O_DIRECTORY)
        try:
            self.sock.connect(f"/proc/self/fd/{fd}/api.sock")
        finally:
            os.close(fd)


def deployment_id(output):
    return sha256(str(output.resolve()).encode()).hexdigest()[:16]


class OnlinePlayer:
    def __init__(self, name, output, *, key=None, wallet=None):
        self.name = name
        self.output = output.resolve()
        self.key = key or uuid4()
        # Only host Play reads this deployment's observer key. UE needs no credentials.
        speech_file = self.output / "speech.key"
        self.speech_key = speech_file.read_text(encoding="ascii").strip() if speech_file.is_file() else None
        self.wallet = wallet
        self.identity = None
        self.history = deque(maxlen=30)

    def request(self, path, payload=None, *, authorization=None):
        connection = SimConnection(self.output)
        try:
            if payload is None:
                if path == "/api/agents" and self.speech_key and not authorization:
                    authorization = f"Bearer {self.speech_key}"
                connection.request("GET", path, headers={"Authorization": authorization} if authorization else {})
            else:
                connection.request("POST", path, json.dumps(payload).encode(), {
                    "Content-Type": "application/json", "Authorization": f"Bearer {self.key}"})
            response = connection.getresponse()
            if response.status == 503:
                raise RuntimeError(json.load(response)["error"])
            if response.status != 200:
                raise RuntimeError(f"游戏接口 {path} 返回 HTTP {response.status}")
            return json.load(response)
        except (OSError, HTTPException, ValueError) as exc:
            raise RuntimeError(f"无法连接 {self.output} 的游戏服务，请检查 start.py 和 --output。") from exc
        finally:
            connection.close()

    def join(self):
        avatar = self.request("/join", {"name": self.name})
        self.identity = avatar["id"]
        self.history.clear()
        self.history.append(("联机", "已加入街区，输入 look 观察周围，用 move 建筑名 走到入口，用 move 地表名或类型 走进区域，或用 move x y z 步行到坐标。"))

    def execute(self, command=None, *, checkout_walk_id=None):
        # Polling status collects unread speech without interrupting a walk.
        if command and (command.split()[0].lower() == "buy" or command.lower() in ("balance", "orders")):
            if not self.wallet:
                self.history.append((command, "当前角色没有绑定钱包。"))
                return
            try:
                reply = self.wallet.execute(self, command, checkout_walk_id=checkout_walk_id)
            except (OSError, HTTPException, RuntimeError, KeyError, ValueError, TypeError):
                reply = {"result": "暂时无法确认购物或钱包状态，请用 orders 和 inventory 核对，避免重复购买。"}
        else:
            reply = self.request("/command", {"command": command or "status"})
        if command is None or command.lower() != "listen":
            for line in reply.get("heard", []):
                self.history.append((line["name"], line["text"], True))
        if command:
            self.history.append((command, reply["result"]))
        return reply

    def snapshot(self):
        state = self.request("/api/world")
        if not any(p["id"] == self.identity for p in state["agents"]):
            # The world restarted. Rejoin, but never replay an earlier command.
            self.join()
            state = self.request("/api/world")
            if not any(p["id"] == self.identity for p in state["agents"]):
                raise RuntimeError("加入后未在游戏世界中找到当前玩家。")
        self.execute()
        return {**state, "me": self.identity, "history": list(self.history)}


def game_handler(path=None, actions=None, *, online=None, osm=False, monitor=None, monitor_html="", experiment=None):
    if not online:
        world, player = load_game(path, actions)
        scene = scene_map(world)
        session = str(uuid4())
        history = deque([("look", player.look(world))], maxlen=30)

        def local_map():
            return render_players_map(world, [("玩家位置", player.position)], [player.remaining_path()])

        def local_agents():
            with lock:
                player.advance(world, monotonic())
                avatar = {"id": "player", "name": player.name, **player.state.snapshot(include_path=True)}
                if player.room_id:
                    avatar.update(room_id=player.room_id, room_kind=player.current_room(world).kind)
                if not player.in_virtual_room(world) and (speech := player.bubble()):
                    avatar["speech"] = speech
                return {"session": session, "agents": [avatar]}
    page = Template((HERE / "play.html").read_text(encoding="utf-8"))
    map_script = (HERE / "map.js").read_text(encoding="utf-8")
    lock = Lock()

    def finish_checkout(command, walk_id):
        with lock:
            online.execute(command, checkout_walk_id=walk_id)

    class Handler(ResponseHandler):
        def log_request(self, code="-", size="-"):
            if self.path not in ("/live", "/api/agents", "/api/state", "/api/world") or code != 200:
                super().log_request(code, size)

        def viewer_data(self):
            # Read-only requests must not join a browser player or consume messages.
            if self.path == "/api/map":
                data = online.request("/api/map") if online else scene
                return osm_scene(data) if osm else data
            if self.path == "/api/world":
                if online:
                    return online.request("/api/world")
                with lock:
                    player.advance(world, monotonic())
                    avatar = {"id": "player", "name": player.name, **player.state.snapshot(),
                              **play_location(world, player), "inventory": [item.name for item in player.inventory]}
                    return {"world": world.name, "unit": world.unit, "agents": [avatar], "map": local_map()}
            if self.path == "/api/state" and monitor:
                return monitor.state()
            auth = self.headers.get("Authorization") if self.path == "/api/agents" else None
            data = online.request("/api/agents", authorization=auth) if online else local_agents()
            if self.path == "/api/agents":
                return osm_avatars(data) if osm else data
            return {"agents": [{"name": a["id"], "display_name": a["name"], "calls": []}
                               for a in data["agents"]]}

        def do_GET(self):
            if online and self.path == "/api/me/state":
                return self.forward_resident_request()
            if self.path in ("/api/map", "/api/agents", "/api/state", "/api/world"):
                try:
                    host = urlsplit("//" + self.headers.get("Host", "")).hostname
                except ValueError:
                    return self.send_error(400)
                if host not in ("127.0.0.1", "localhost", "::1"):
                    return self.send_error(403)
                try:
                    self.respond_json(self.viewer_data())
                except RuntimeError as exc:
                    self.respond(json.dumps({"error": str(exc)}).encode(), "application/json", 503)
                return
            if self.path == "/health":
                # Startup probes must not join the world or consume chat messages.
                health = {"experiment": experiment, "monitor": monitor is not None, "online": bool(online)}
                if online:
                    health["deployment"] = deployment_id(online.output)
                    try:
                        health["session"] = online.request("/health")["session"]
                    except RuntimeError as exc:
                        return self.respond_json({"error": str(exc)}, 503)
                self.respond_json(health)
                return
            if self.path == "/live":
                try:
                    with lock:
                        if online:
                            state = online.snapshot()
                        else:
                            player.advance(world, monotonic())
                            state = {"walk": None, **player.state.snapshot(), "map": local_map(),
                                     **play_location(world, player)}
                except RuntimeError as exc:
                    self.respond_json({"error": str(exc)})
                    return
                self.respond_json(state)
                return
            if self.path != "/":
                self.send_error(404)
                return
            walking = False
            location = ""
            if online:
                name, username = "EmuVistaSim", online.name
                street_map, entries = "", []
            else:
                with lock:
                    player.advance(world, monotonic())
                    walking = player.walking
                    location = "我的位置 · " + play_location(world, player)["location_name"]
                    if activity := player.state.session:
                        location += " · " + activity.role(player)
                    name, username = world.name, player.name
                    entries = list(history)
                    street_map = local_map()
            log = "".join(
                f"<li><code>{escape(command)}</code><p>{escape(reply)}</p></li>"
                for command, reply in entries
            )
            body = page.substitute(name=escape(name), player=escape(username), online=json.dumps(bool(online)),
                                   walking=json.dumps(walking), location=escape(location),
                                   osm="" if osm else "hidden",
                                   shopping="" if online and online.wallet else "hidden",
                                   log=log, street_map=street_map, map_script=map_script, monitor=monitor_html,
                                   monitor_link='<a href="#monitor">居民监控 ↓</a>' if monitor_html else "").encode("utf-8")
            self.respond(body, "text/html")

        def forward_resident_request(self):
            # External clients supply their own UUID, never the browser player's key or wallet.
            authorization = self.headers.get("Authorization")
            if not authorization:
                return self.send_error(403)
            headers = {"Authorization": authorization}
            body = None
            if self.command == "POST":
                try:
                    length = int(self.headers.get("Content-Length", "0"))
                    if not 0 <= length <= 4096:
                        raise ValueError
                except ValueError:
                    return self.send_error(400)
                headers["Content-Type"] = "application/json"
                body = self.rfile.read(length)
            connection = SimConnection(online.output)
            try:
                connection.request(self.command, self.path, body, headers)
                response = connection.getresponse()
                if self.path == "/command" and response.status == 200:
                    from emuvista.services.EmuVistaSim.tools.game.skills.game.scripts.client import (
                        public_result,
                    )

                    self.respond_json(public_result(json.load(response)))
                else:
                    self.respond(response.read(), response.headers.get_content_type(), response.status)
            except (OSError, HTTPException):
                self.send_error(503)
            finally:
                connection.close()

        def do_POST(self):
            if self.headers.get("Sec-Fetch-Site") == "cross-site":
                return self.send_error(403)
            if online and (self.path == "/join" or
                           (self.path == "/command" and self.headers.get_content_type() == "application/json")):
                return self.forward_resident_request()
            if self.path != "/command":
                return self.send_error(404)
            if online and self.headers.get("X-EmuVista-Play") != "1":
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
            if online:
                try:
                    with lock:
                        if online.identity is None:
                            online.join()
                        reply = online.execute(command)
                        if reply and reply.get("checkout_walk_id"):
                            # Allow status, stop and redirection while approaching the register.
                            timer = Timer(reply["walk"]["remaining_seconds"], finish_checkout,
                                          args=(command, reply["checkout_walk_id"]))
                            timer.daemon = True
                            timer.start()
                except RuntimeError as exc:
                    self.respond_json({"error": str(exc)})
                    return
                self.respond_json({"ok": True})
                return
            with lock:
                history.append((command, player.execute(command, world)))
            self.send_response(303)
            self.send_header("Location", "/")
            self.end_headers()

    return Handler

"""EmuVistaSim HTTP routes, private Play socket and command-line entry point."""

import argparse
import json
import os
import secrets
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread
from uuid import UUID

if __package__:
    from .game import AgentGame, bearer_identity, load_game
    from .views import play_location, render_players_map, scene_map
else:
    from game import AgentGame, bearer_identity, load_game
    from views import play_location, render_players_map, scene_map

# Existing standalone clients also import the game and rendering helpers from here.
__all__ = [
    "AgentGame", "ResponseHandler", "bearer_identity", "load_game", "play_location",
    "play_socket", "render_players_map", "scene_map", "sim_handler",
]


class ResponseHandler(BaseHTTPRequestHandler):
    def respond(self, body, content_type, status=200):
        self.send_response(status)
        self.send_header("Content-Type", content_type + "; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def respond_json(self, data, status=200):
        self.respond(json.dumps(data, ensure_ascii=False, allow_nan=False).encode(), "application/json", status)


def sim_handler(game, *, speech_key=None):
    class Sim(ResponseHandler):
        def do_GET(self):
            if self.path == "/health":
                self.respond_json({"service": "EmuVistaSim", "session": game.session})
            elif self.path == "/api/me/state":
                identity = game.identify(self.client_address[0], self.headers.get("Authorization"))
                if identity not in game.profiles:
                    return self.respond_json({"error": "Forbidden"}, 403)
                state = game.resident_state(identity)
                if state is None:
                    return self.respond_json({"error": "Join the world first with POST /join"}, 409)
                self.respond_json(state)
            elif self.path == "/api/agents":
                authorized = bool(speech_key) and secrets.compare_digest(
                    self.headers.get("Authorization", "").encode(), b"Bearer " + speech_key.encode())
                self.respond_json(game.avatars(include_speech=authorized))
            elif self.path == "/api/map":
                self.respond_json(game.scene)
            elif self.path in ("/api/world", "/api/state"):
                self.respond_json(game.snapshot())
            else:
                self.send_error(404)

        def do_POST(self):
            if self.path == "/join":
                try:
                    size = int(self.headers.get("Content-Length", "0"))
                    if not 0 <= size <= 4096:
                        raise ValueError("Invalid request size")
                    payload = json.loads(self.rfile.read(size)) if size else {}
                    if not isinstance(payload, dict):
                        raise TypeError("Expected a JSON object")
                    appearance = game.join(self.client_address[0], self.headers.get("Authorization"),
                                           payload.get("name"))
                except (ValueError, TypeError) as exc:
                    self.send_error(400, explain=str(exc))
                    return
                self.respond_json(appearance)
                return
            if self.path == "/shop/deliver":
                if not game.shop or not secrets.compare_digest(
                        self.headers.get("X-Shop-Key", "").encode(), game.shop["key"].encode()):
                    self.send_error(403)
                    return
                try:
                    size = int(self.headers.get("Content-Length", "0"))
                    if not 0 < size <= 65536:
                        raise ValueError
                    game.deliver_order(json.loads(self.rfile.read(size)))
                except (KeyError, ValueError, TypeError):
                    self.send_error(400)
                    return
                self.respond_json({"delivered": True})
                return
            if self.path not in ("/command", "/purchase/confirm"):
                self.send_error(404)
                return
            identity = game.identify(self.client_address[0], self.headers.get("Authorization"))
            if identity not in game.profiles:
                self.send_error(403)
                return
            if self.path == "/purchase/confirm" and not (
                game.purchase_token and secrets.compare_digest(
                    self.headers.get("X-Purchase-Key", "").encode(), game.purchase_token.encode())
            ):
                self.send_error(403)
                return
            if self.headers.get_content_type() != "application/json":
                self.send_error(415)
                return
            try:
                size = int(self.headers.get("Content-Length", "0"))
                if not 0 < size <= 4096:
                    raise ValueError
                payload = json.loads(self.rfile.read(size))
                if self.path == "/command":
                    command = payload["command"]
                    sleep_check = payload.get("sleep_check")
                    if sleep_check is not None and (not isinstance(sleep_check, dict)
                            or type(sleep_check.get("allowed")) is not bool
                            or not isinstance(sleep_check.get("wake_id"), (str, type(None)))):
                        raise ValueError
                    budget = payload.get("budget_minor")
                    checkout_walk_id = payload.get("checkout_walk_id")
                    if checkout_walk_id is not None and not isinstance(checkout_walk_id, str):
                        raise ValueError
                    if budget is not None and (type(budget) is not int or budget < 0):
                        raise ValueError
                    if not isinstance(command, str) or not 0 < len(command.strip()) <= 256:
                        raise ValueError
                else:
                    transfer_id = str(UUID(str(payload["id"])))
                    product = payload["product"]
                    if not isinstance(product, str):
                        raise ValueError
            except (KeyError, ValueError, TypeError):
                self.send_error(400)
                return
            try:
                if self.path == "/command":
                    result = game.execute(identity, command.strip(), budget_minor=budget,
                                          checkout_walk_id=checkout_walk_id, sleep_check=sleep_check)
                else:
                    result = game.confirm_purchase(identity, product, transfer_id)
            except (ConnectionError, TimeoutError) as exc:
                self.respond(json.dumps({"error": str(exc)}, ensure_ascii=False).encode(),
                             "application/json", status=503)
                return
            self.respond_json(result)

    return Sim


@contextmanager
def play_socket(path, handler):
    """Serve the same API to host Play without publishing a Docker TCP port."""
    if path is None:
        yield
        return

    from socketserver import ThreadingUnixStreamServer

    class PlayServer(ThreadingUnixStreamServer):
        daemon_threads = True

        def get_request(self):
            # Unix peers have no resident IP. They must authenticate with a bearer key.
            connection, _ = super().get_request()
            return connection, ("play", 0)

    if path.is_socket():
        path.unlink()
    with PlayServer(str(path), handler) as server:
        # The bind directory is private to the host user. Container root owns the socket.
        path.chmod(0o666)
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield
        finally:
            server.shutdown()
            thread.join()
            path.unlink(missing_ok=True)


def main():
    parser = argparse.ArgumentParser(description="启动文字地图游戏")
    parser.add_argument("--map", type=Path, default=Path(__file__).with_name("map.json"))
    parser.add_argument("--actions", type=Path, default=os.getenv("EMUVISTA_ACTIONS"), help="Trusted Python file defining setup(world)")
    parser.add_argument("--bind", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8088)
    parser.add_argument("--agents", type=Path, help="可选的预设居民名册，省略时仅允许持有密钥的玩家加入")
    parser.add_argument("--play-socket", type=Path, default=os.getenv("EMUVISTA_PLAY_SOCKET"),
                        help="Optional private Unix socket for host Play")
    parser.add_argument("--speech-key-file", type=Path, default=os.getenv("EMUVISTA_SPEECH_KEY_FILE"),
                        help="Optional read-only key for avatar speech bubbles")
    args = parser.parse_args()
    speech_key = args.speech_key_file.read_text().strip() if args.speech_key_file else None
    payment_file = os.getenv("EMUVISTA_PAYMENT_FILE")
    payment = json.loads(Path(payment_file).read_text()) if payment_file else None
    roster = json.loads(args.agents.read_text()) if args.agents else []
    game = AgentGame(args.map, roster, payment=payment, actions=args.actions)
    if payment and (income := payment.get("income")):
        from functools import partial
        if __package__:
            from .activity_income import ActivityIncome, transfer_wage
        else:
            from activity_income import ActivityIncome, transfer_wage
        directory = Path("/var/lib/activity-income")
        directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        payroll = ActivityIncome(game, income["rules"], directory / "wages.sqlite")
        game.world.activities.income = payroll
        payroll.start(partial(transfer_wage, income["employer"]))
    handler = sim_handler(game, speech_key=speech_key)
    with ThreadingHTTPServer((args.bind, args.port), handler) as server, play_socket(args.play_socket, handler):
        print(f"EmuVistaSim：http://{args.bind}:{server.server_port}/api/world", flush=True)
        server.serve_forever()


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        pass

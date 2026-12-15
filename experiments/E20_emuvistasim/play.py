"""Explore a local map or join the running E20 experiment from a browser."""
import argparse
import json
import os
import sys
from collections import deque
from functools import partial
from hashlib import sha256
from html import escape
from http.client import HTTPConnection, HTTPException
from http.server import ThreadingHTTPServer
from pathlib import Path
from string import Template
from threading import Lock, Timer
from time import monotonic
from urllib.parse import parse_qs
from uuid import UUID, uuid4

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
from services.EmuVistaSim.world.server import (
    ResponseHandler,
    bearer_identity,
    load_game,
    render_players_map,
)


def player_key(name):
    # Reuse the same avatar after a browser refresh or a play.py restart.
    runtime = HERE / ".runtime"
    runtime.mkdir(mode=0o700, exist_ok=True)
    path = runtime / ("play-" + sha256(name.encode()).hexdigest() + ".key")
    try:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        return UUID(path.read_text().strip())
    key = uuid4()
    with os.fdopen(fd, "w") as stream:
        stream.write(str(key))
    return key


class PlayWallet:
    """Use the deployed Shop and Payment clients locally. Only display results reach the browser."""

    @classmethod
    def load(cls, directory, ports, name, key):
        path = directory / "account.json"
        if not path.is_file():
            return None
        account = json.loads(path.read_text(encoding="utf-8"))
        if name != account["name"] or bearer_identity(key) != account["id"]:
            return None
        sys.path.insert(0, str(directory.resolve()))
        try:
            return cls(account, ports)
        finally:
            sys.path.pop(0)

    def __init__(self, account, ports):
        import payment_client
        import shop_client
        from checkout import shop_purchase
        from emuvista_agent.http import request

        self.identity = account["id"]
        self.name = account["name"]
        accounts = account["accounts"]
        email = accounts["email"]["email"]
        wallet = accounts["payment"]
        payment = f"http://127.0.0.1:{ports.get('payment', 8443)}"
        self.login = partial(payment_client.login, {
            "email": email, "password": wallet["password"], "account": account["wallet"],
            "group": wallet["group"], "authURL": payment + "/auth",
            "accountingURL": payment + "/accounting/" + wallet["group"],
        })
        self.request = request
        self.shop = shop_client
        self.purchase = shop_purchase
        self.online_quotes = {}
        self.store = partial(shop_client.shop_request, {"url": f"http://127.0.0.1:{ports.get('shop', 8449)}"},
                             {"email": email, "password": accounts["shop"]["password"]})

    def execute(self, player, command, *, checkout_walk_id=None):
        if player.identity != self.identity:
            raise RuntimeError("游戏角色与钱包不匹配。")
        if command.lower() == "orders":
            orders = self.shop.orders({}, self.store)["orders"]
            delivered = {order["id"] for order in orders if order.get("delivered")}
            self.online_quotes = {code: quote for code, quote in self.online_quotes.items()
                                  if quote.get("order") not in delivered}
            lines = []
            for order in orders:
                status = "已收货" if order.get("delivered") else "已付款，待收货" if order["paid"] else "待付款"
                items = "、".join(f"{i['title']} ×{i['quantity']}" for i in order["items"])
                lines.append(f"#{order['id']} {items} USD {order['amountMinor'] / 100:.2f}（{status}）")
            return {"result": "\n".join(lines) or "暂无订单。"}
        session = self.login()
        config, headers = session
        account = self.request({"url": config["accountingURL"]}, "/accounts/" + config["account"], headers=headers)
        balance = account["data"]["attributes"]["balance"]
        if command.lower() == "balance":
            return {"result": f"钱包余额 USD {balance / 100:.2f}。"}
        words = command.split()
        if words[0].lower() == "buy_online":
            if len(words) != 2:
                return {"result": "用法：buy_online 商品ID。"}
            return self.buy_online(words[1], balance, session)
        body = {"command": command, "budget_minor": balance}
        if checkout_walk_id:
            body["checkout_walk_id"] = checkout_walk_id
        quote = player.request("/command", body)
        if quote.get("action_status") != "payment_required":
            return quote
        return self.checkout(quote, session)

    def checkout(self, quote, session):
        return self.purchase(quote, self.name, lambda args: self.shop.order(args, self.store),
                             lambda args: self.shop.pay(args, self.store, lambda: session))

    def buy_online(self, code, balance, session):
        """Play-only shortcut. Keep the same Shop request ID if checkout is uncertain."""
        quote = self.online_quotes.get(code)
        if quote is None:
            products = self.shop.catalog({}, self.store)["products"]
            product = next((p for p in products if p.get("item") == code and p["currency"] == "USD"), None)
            if product is None or product["stock"] == 0:
                return {"result": "找不到该商品或已售罄。"}
            if balance < product["priceMinor"]:
                return {"result": "钱包余额不足，未购买。"}
            quote = {"requestId": str(uuid4()), "product": product["id"], "amountMinor": product["priceMinor"]}
            self.online_quotes[code] = quote
        result = self.checkout(quote, session)
        if result["action_status"] != "pending":
            del self.online_quotes[code]
        elif "order" in result:
            quote["order"] = result["order"]
        return result


class OnlinePlayer:
    def __init__(self, name, command_port, state_port, *, output=None, ports=None):
        self.name = name
        self.command_port = command_port
        self.state_port = state_port
        self.key = player_key(name)
        self.wallet = PlayWallet.load(output / "play", ports or {}, name, self.key) if output else None
        self.identity = None
        self.history = deque(maxlen=30)

    def request(self, path, payload=None):
        port = self.state_port if payload is None else self.command_port
        connection = HTTPConnection("127.0.0.1", port, timeout=10)
        try:
            if payload is None:
                connection.request("GET", path)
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
            raise RuntimeError(f"无法连接 E20 游戏服务（端口 {port}），请检查 start.py 和端口映射。") from exc
        finally:
            connection.close()

    def join(self):
        avatar = self.request("/join", {"name": self.name})
        self.identity = avatar["id"]
        self.history.clear()
        self.history.append(("联机", "已加入街区，输入 look 查看附近居民，输入 say 你好 打招呼。"))

    def execute(self, command=None, *, checkout_walk_id=None):
        # Polling status collects unread speech without interrupting a walk.
        if command and (command.split()[0].lower() in ("buy", "buy_online") or command.lower() in ("balance", "orders")):
            if not self.wallet:
                self.history.append((command, "当前角色没有绑定钱包，请使用已配置账号的默认玩家。"))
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
        state = self.request("/api/state")
        if not any(p["id"] == self.identity for p in state["agents"]):
            # The world restarted. Rejoin, but never replay an earlier command.
            self.join()
            state = self.request("/api/state")
            if not any(p["id"] == self.identity for p in state["agents"]):
                raise RuntimeError("指令和状态端口没有连接到同一个世界。")
        self.execute()
        return {**state, "me": self.identity, "history": list(self.history)}


def game_handler(path=None, actions=None, *, online=None):
    if not online:
        world, player = load_game(path, actions)
        history = deque([("look", player.look(world))], maxlen=30)

        def local_map():
            return render_players_map(world, [("玩家位置", player.position)], [player.remaining_path()])
    page = Template((HERE / "play.html").read_text(encoding="utf-8"))
    lock = Lock()

    def finish_checkout(command, walk_id):
        with lock:
            online.execute(command, checkout_walk_id=walk_id)

    class Handler(ResponseHandler):
        def log_request(self, code="-", size="-"):
            if self.path != "/live" or code != 200:
                super().log_request(code, size)

        def do_GET(self):
            if online and self.path == "/health":
                # Startup probes must not join the world or consume chat messages.
                self.respond_json({"state": online.state_port, "command": online.command_port})
                return
            if self.path == "/live":
                try:
                    with lock:
                        if online:
                            state = online.snapshot()
                        else:
                            player.advance(world, monotonic())
                            state = {"position": player.position, "walk": player.walk_info(), "map": local_map()}
                except RuntimeError as exc:
                    self.respond_json({"error": str(exc)})
                    return
                self.respond_json(state)
                return
            if self.path != "/":
                self.send_error(404)
                return
            walking = False
            if online:
                name, username = "E20", online.name
                street_map, entries = "", []
            else:
                with lock:
                    player.advance(world, monotonic())
                    walking = player.walking
                    name, username = world.name, player.name
                    entries = list(history)
                    street_map = local_map()
            log = "".join(
                f"<li><code>{escape(command)}</code><p>{escape(reply)}</p></li>"
                for command, reply in entries
            )
            body = page.substitute(name=escape(name), player=escape(username), online=json.dumps(bool(online)),
                                   walking=json.dumps(walking),
                                   shopping="" if online and online.wallet else "hidden",
                                   log=log, street_map=street_map).encode("utf-8")
            self.respond(body, "text/html")

        def do_POST(self):
            if self.path != "/command":
                self.send_error(404)
                return
            if self.headers.get("Sec-Fetch-Site") == "cross-site":
                self.send_error(403)
                return
            if online and self.headers.get("X-E20-Play") != "1":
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


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--online", action="store_true", help="加入正在运行的 E20 实验")
    deployment = parser.add_mutually_exclusive_group()
    deployment.add_argument("--managed-output", type=Path, help=argparse.SUPPRESS)
    deployment.add_argument("--output", type=Path, help="联机时读取此部署的端口和玩家账号")
    parser.add_argument("--name", default="玩家", help="联机玩家昵称")
    parser.add_argument("--command-port", type=int)
    parser.add_argument("--state-port", type=int)
    parser.add_argument("--map", type=Path, help="单人预览地图")
    parser.add_argument("--actions", type=Path, help="Trusted Python file defining setup(world)")
    parser.add_argument("--bind", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8088)
    args = parser.parse_args()
    online = None
    if args.online:
        if args.map or args.actions:
            parser.error("联机时使用游戏服务的地图和动作，请勿指定 --map 或 --actions。")
        if args.bind != "127.0.0.1":
            parser.error("联机玩家仅允许本机访问。")
        name = args.name.strip()
        if not 0 < len(name) <= 80 or not name.isprintable():
            parser.error("昵称应为 1 至 80 个可显示字符。")
        port_file = (args.managed_output or args.output or HERE / "output") / "e20-ports.json"
        assigned = json.loads(port_file.read_text()) if port_file.exists() else {}
        if args.state_port is None:
            args.state_port = assigned.get("state", 8090)
        if args.command_port is None:
            args.command_port = assigned.get("command", 8092)
        ports = (args.port, args.state_port, args.command_port)
        if len(set(ports)) != 3 or not all(1 <= port <= 65535 for port in ports):
            parser.error("网页、游戏状态和指令端口必须互不相同，范围为 1 至 65535。")
        # Never submit a purchase across two different deployments.
        matches = (args.command_port == assigned.get("command", 8092)
                   and args.state_port == assigned.get("state", 8090))
        online = OnlinePlayer(name, args.command_port, args.state_port,
                              output=port_file.parent if matches else None, ports=assigned)
    handler = game_handler(args.map or HERE / "map.json", args.actions, online=online)
    try:
        server = ThreadingHTTPServer((args.bind, args.port), handler)
    except OSError as exc:
        parser.exit(1, f"无法监听网页端口 {args.port}，可用 --port 更换端口。{exc}\n")
    with server:
        # A background Play server only adds a player on the first browser visit.
        if online and not args.managed_output:
            try:
                online.join()
            except RuntimeError as exc:
                parser.exit(1, f"{exc}\n请先运行 start.py，确认游戏服务已启动。\n")
        print(f"游戏页面：http://{args.bind}:{server.server_port}/", flush=True)
        server.serve_forever()


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        pass

import argparse
import json
import os
import runpy
import secrets
from http.client import HTTPException
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from ipaddress import IPv4Address
from math import dist, isfinite
from pathlib import Path
from threading import Lock, Thread
from time import monotonic
from urllib.request import urlopen
from uuid import NAMESPACE_URL, UUID, uuid4, uuid5
from xml.etree import ElementTree as ET

if __package__:
    from .map_objects import (
        ActionResult,
        CashRegister,
        Player,
        Purchase,
        Road,
        SpatialRoom,
    )
    from .world_map import WorldMap
else:
    from map_objects import (
        ActionResult,
        CashRegister,
        Player,
        Purchase,
        Road,
        SpatialRoom,
    )
    from world_map import WorldMap


class ResponseHandler(BaseHTTPRequestHandler):
    def respond(self, body, content_type, status=200):
        self.send_response(status)
        self.send_header("Content-Type", content_type + "; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def respond_json(self, data):
        self.respond(json.dumps(data, ensure_ascii=False, allow_nan=False).encode(), "application/json")


def load_game(path: Path, actions: Path | None = None):
    world = WorldMap.load(path)
    if actions is not None:
        # Only the operator selects trusted Python code. Map data cannot import handlers.
        setup = runpy.run_path(str(actions), init_globals={"ActionResult": ActionResult})["setup"]
        setup(world)
    world.build_navigation()
    places = {}
    for place in [*world.roads, *world.all_buildings]:
        if place.id in places:
            raise ValueError(f"地点 ID 重复：{place.id}")
        places[place.id] = place
    if world.player is None and not places:
        spawn = world.items[0].transform.base_center if world.items else (0, 0, 0)
        player = Player("玩家", position=spawn)
    else:
        player = world.player or Player("玩家", next(iter(places)))
    position = player.position
    if position is None:
        if player.location_id not in places:
            raise ValueError(f"请指定初始坐标或有效地点：{player.location_id}")
        place = places[player.location_id]
        room = player.current_room(world)
        if isinstance(room, SpatialRoom):
            position = room.entry_point
        else:
            position = place.midpoint if isinstance(place, Road) else place.transform.base_center
    if player.in_virtual_room(world):
        player.position = places[player.location_id].doorway
    else:
        player.teleport(position, world)
    world.player = player
    return world, player


def render_players_map(world: WorldMap, markers, paths=()) -> str:
    svg = ET.Element("svg", {"xmlns": "http://www.w3.org/2000/svg", "class": "street-map",
                             "role": "img", "aria-label": "道路、建筑、物品与玩家位置的 XY 俯视图"})
    # World +Y points up on the map.
    layer = ET.SubElement(svg, "g", transform="scale(1 -1)")
    roads = ET.SubElement(layer, "g", {"class": "roads"})
    centers = ET.SubElement(layer, "g", {"class": "centerlines", "pointer-events": "none"})
    points = [position[:2] for _, position in markers]
    for road in world.roads:
        x1, y1, _ = road.start
        x2, y2, _ = road.end
        line = {"x1": str(x1), "y1": str(y1), "x2": str(x2), "y2": str(y2)}
        segment = ET.SubElement(roads, "line", line, **{"stroke-width": str(road.width)})
        ET.SubElement(segment, "title").text = road.name
        ET.SubElement(centers, "line", line)
        half = road.width / 2
        points.extend([(min(x1, x2) - half, min(y1, y2) - half),
                       (max(x1, x2) + half, max(y1, y2) + half)])

    buildings = ET.SubElement(layer, "g", {"class": "buildings"})
    rooms = ET.SubElement(layer, "g", {"class": "spatial-rooms", "fill": "#71c8ba"})
    for building in world.all_buildings:
        corners = building.outline_xy()
        if corners:
            shape = ET.SubElement(buildings, "polygon", points=" ".join(f"{x},{y}" for x, y in corners))
            points.extend(corners)
        else:
            x, y, _ = building.transform.base_center
            shape = ET.SubElement(buildings, "circle", cx=str(x), cy=str(y), r="1")
            points.append((x, y))
        ET.SubElement(shape, "title").text = building.name
        for room in building.rooms:
            if isinstance(room, SpatialRoom):
                left, bottom, _ = room.bounds_min
                right, top, _ = room.bounds_max
                area = ET.SubElement(rooms, "rect", x=str(left), y=str(bottom),
                                     width=str(right-left), height=str(top-bottom),
                                     attrib={"data-building-id": building.id, "data-room-id": room.id})
                ET.SubElement(area, "title").text = f"{building.name} / {room.name} · {room.bounds_min} 至 {room.bounds_max} {world.unit}"
                points.extend([(left, bottom), (right, top)])

    items = ET.SubElement(layer, "g", {"class": "items"})
    for item in world.items:
        x, y, z = item.transform.base_center
        if item.pickable:
            shape = ET.SubElement(items, "path", {"class": "pickable", "d": f"M {x} {y+1.2} l 1.2 -1.2 -1.2 -1.2 -1.2 1.2 Z"})
        else:
            shape = ET.SubElement(items, "circle", {"class": "fixed-item", "cx": str(x), "cy": str(y), "r": "0.95"})
        ET.SubElement(shape, "title").text = f"{item.name}（{item.id}） · ({x:g}, {y:g}, {z:g})"
        points.extend([(x-1.2, y-1.2), (x+1.2, y+1.2)])

    xs, ys = zip(*(points or [(0, 0)]))
    width, height = max(xs) - min(xs), max(ys) - min(ys)
    padding = max(3, max(width, height) * 0.06)
    svg.set("viewBox", f"{min(xs)-padding} {-max(ys)-padding} {width+2*padding} {height+2*padding}")
    for path in paths:
        if path:
            ET.SubElement(layer, "polyline", {"class": "walk-route", "fill": "none",
                                             "points": " ".join(f"{x},{y}" for x, y in path)})
    for name, position in markers:
        marker = ET.SubElement(layer, "circle", {"class": "player-marker", "cx": str(position[0]),
                                                 "cy": str(position[1]), "r": str(padding * 0.23)})
        ET.SubElement(marker, "title").text = name
    return ET.tostring(svg, encoding="unicode")


def bearer_identity(key: UUID) -> str:
    """Derive a public avatar ID without exposing the private Play credential."""
    return str(uuid5(NAMESPACE_URL, f"emuvista:e20:join:{key}"))


class AgentGame:
    def __init__(self, map_path, roster, *, payment=None, actions=None):
        self.world, self.default_spawn = load_game(map_path, actions)
        self.world.player = None
        self.players = {}
        self.session = str(uuid4())
        self.appearances = {}
        self.addresses = {}
        self.profiles = {}
        for entry in roster:
            identity = entry["id"]
            if not identity or identity in self.profiles:
                raise ValueError("Each player needs a unique identity")
            # Human residents authenticate with their private bearer key only.
            if "address" in entry:
                address = str(IPv4Address(entry["address"]))
                if address in self.addresses:
                    raise ValueError("Each agent needs a unique address")
                self.addresses[address] = identity
            point = entry.get("spawn_position")
            if point is not None and (not isinstance(point, list) or len(point) != 3 or
                                      not all(type(n) in (float, int) and isfinite(n) for n in point)):
                raise ValueError(f"Invalid spawn_position for {identity}")
            self.profiles[identity] = entry
        self.lock = Lock()
        self.checkout_walks = {}
        self.pending = {}
        self.shop = None
        self.purchase_token = None
        if payment:
            self.shop = payment.get("shop")
            if self.shop:
                building = self.world.building(self.shop["building"])
                self.shop_floor = building.get_room("sales_floor")
                self.shop_items = {i.id: i for i in self.shop_floor.items if i.price_minor is not None}
                self.shop_products = {}
                self.delivered_orders = set()
            else:
                self.purchase_token = payment["purchase_token"]
            self.wallets = payment["wallets"]
            self.emails = payment["emails"]
            self.sellers = {self.profiles[i]["name"]: account for i, account in self.wallets.items()}
            if len(self.sellers) != len(self.wallets):
                raise ValueError("Wallet owners must have unique names")
            for building in self.world.all_buildings:
                for room in building.rooms:
                    for item in room.items:
                        if isinstance(item, CashRegister) and (not self.shop or room is self.shop_floor):
                            item.payment_enabled = True

    def automatic_spawn(self):
        # Reserve explicitly configured positions even before those residents arrive.
        occupied = [p["spawn_position"] for p in self.profiles.values() if p.get("spawn_position")]
        occupied.extend(a["spawn_position"] for a in self.appearances.values())

        def available(point):
            return all(dist(point, other) >= 1.99 for other in occupied)

        origin = (self.world.building(self.default_spawn.location_id).doorway
                  if self.default_spawn.in_virtual_room(self.world) else self.default_spawn.position)
        if available(origin):
            return origin
        for road in self.world.roads:
            length = dist(road.start, road.end)
            # Walk outwards from the midpoint along the actual 3-D centerline.
            for step in range(1, int(length / 4) + 1):
                for sign in (1, -1):
                    fraction = 0.5 + sign * 2 * step / length
                    point = tuple(a + fraction * (b - a) for a, b in zip(road.start, road.end))
                    if available(point):
                        return point
            if available(road.midpoint):
                return road.midpoint
        # A map may have no roads, or every road slot may be occupied.
        x, y, z = origin
        while not available((x, y, z)):
            x += 2
        return (x, y, z)

    def _ensure_player(self, identity):
        if identity not in self.players:
            profile = self.profiles[identity]
            point = tuple(profile.get("spawn_position") or self.automatic_spawn())
            player = Player(profile["name"], look_radius=self.default_spawn.look_radius)
            player.teleport(point, self.world)
            appearance = {"id": identity, "name": player.name, "spawn_position": point, "avatar_revision": 0}
            if profile.get("mesh_path"):
                appearance["mesh_path"] = profile["mesh_path"]
            self.players[identity] = player
            self.appearances[identity] = appearance
        return self.players[identity]

    def identify(self, address, authorization):
        if authorization is None:
            return self.addresses.get(address)
        scheme, _, token = authorization.partition(" ")
        try:
            key = UUID(token)
        except ValueError:
            return None
        if scheme.lower() != "bearer" or key.version != 4:
            return None
        return bearer_identity(key)

    def join(self, address, authorization=None, name=None):
        identity = self.identify(address, authorization)
        if identity is None:
            raise ValueError("Unlisted agents need an Authorization: Bearer <private UUIDv4> header")
        with self.lock:
            if identity not in self.profiles:
                if not isinstance(name, str) or not 0 < len(name.strip()) <= 80:
                    raise ValueError("A new agent must provide a name")
                self.profiles[identity] = {"name": name.strip()}
            self._ensure_player(identity)
            return dict(self.appearances[identity])

    def advance_walks(self):
        # Sample everyone at the same instant under the world lock, including listeners.
        now = monotonic()
        for player in self.players.values():
            player.advance(self.world, now)

    def player_state(self, player, *, include_path=False):
        state = {"position": player.position}
        if walk := player.walk_info(include_path=include_path):
            state["walk"] = walk
        seat = self.world.seat_for(player)
        if seat:
            state["seated_on"] = {"id": seat.id, "name": seat.name}
        if player.room_id is not None:
            state.update(building_id=player.location_id, room_id=player.room_id,
                         room_kind=player.current_room(self.world).kind)
        return state

    def avatars(self, *, include_speech=False):
        with self.lock:
            self.advance_walks()
            agents = []
            for identity, avatar in self.appearances.items():
                player = self.players[identity]
                entry = {**avatar, **self.player_state(player, include_path=True)}
                if player.in_virtual_room(self.world):
                    entry["exterior_position"] = self.world.building(player.location_id).doorway
                elif include_speech and (speech := player.bubble()):
                    entry["speech"] = speech
                agents.append(entry)
            return {"session": self.session, "ue_commands": False, "walk_commands": False, "agents": agents}

    def execute_here(self, identity, command):
        player = self.players[identity]
        was_virtual = player.in_virtual_room(self.world)
        outcome = player.execute_local(command, self.world, sampled=True)
        if was_virtual and not player.in_virtual_room(self.world):
            self.appearances[identity]["avatar_revision"] += 1
        message = outcome.result
        if command.startswith("say ") and outcome.status == "completed":
            for listener in self.players.values():
                listener.hear(player, identity)
        if command.lower() == "look" and player.room_id is not None:
            residents = [p.name for p in self.players.values() if p is not player
                         and (p.location_id, p.room_id) == (player.location_id, player.room_id)]
            message += "\n同室居民：" + ("、".join(residents) or "无")
        if command == "look":
            nearby = [p.name for p in self.players.values() if p.can_hear(player)]
            message += "\n能听到你说话的人：" + ("、".join(nearby) or "无")
        return {"action_status": outcome.status, "result": message, **self.player_state(player)}

    def refresh_shop(self, identity, action, arguments):
        # WooCommerce owns prices and stock across game restarts. Never wait for it under the world lock.
        if action != "buy":
            with self.lock:
                player = self.players.get(identity)
                if player:
                    player.advance(self.world, monotonic())
                entering = action == "enter" and arguments[:1] == [self.shop["building"]]
                if not entering and not (action in ("look", "inspect", "get") and player
                                         and player.current_room(self.world) is self.shop_floor):
                    return
        try:
            with urlopen(self.shop["catalog"], timeout=4) as response:
                products = json.load(response)["products"]
        except (OSError, HTTPException, ValueError, KeyError, TypeError):
            if action == "buy":
                raise ConnectionError("暂时无法读取网店商品，未发起付款。") from None
            return
        with self.lock:
            self.shop_products.clear()
            for product in products:
                item = self.shop_items.get(product.get("item"))
                if item is None or product["currency"] != "USD":
                    continue
                self.shop_products[item.id] = product["id"]
                previous = item.offer
                item.price_minor = product["priceMinor"]
                item.stock = product["stock"]
                if previous != item.offer:
                    for fixture in self.shop_floor.items:
                        if fixture.price_minor is None and fixture.description:
                            fixture.description = fixture.description.replace(previous, item.offer)
            for item in self.shop_items.values():
                if item.id not in self.shop_products:
                    item.stock = 0

    def buy(self, identity, code, budget_minor, checkout_walk_id=None):
        player = self.players[identity]
        # Only resume the same product and walk. A cancelled or superseded
        # approach must never start another walk or issue a payment quote.
        if checkout_walk_id is not None and (
            self.checkout_walks.get(identity) != (checkout_walk_id, code)
            or player.walk_id != checkout_walk_id or player.walking
        ):
            return {"action_status": "denied", "result": "前往收银台的步行已取消或未完成，未付款。",
                    **self.player_state(player)}
        if player.walking:
            return {"action_status": "denied", "result": "正在步行，请到达后再购买，或用 stop 原地停下。",
                    **self.player_state(player)}
        self.checkout_walks.pop(identity, None)
        room = player.current_room(self.world)
        if self.shop and room is not self.shop_floor:
            return {"action_status": "denied", "result": "到店购买请先进入超市营业厅。网购请使用 Shop 工具。",
                    **self.player_state(player)}
        register = next((item for item in room.items if isinstance(item, CashRegister)), None) if room else None
        if not register:
            return {"action_status": "denied", "result": "请先进入有收银台的商店。", **self.player_state(player)}
        if not any(i.price_minor is not None and i.matches(code) for i in room.items):
            return {"action_status": "denied", "result": "当前房间没有该商品。用 look 查看商品和价格。",
                    **self.player_state(player)}
        if checkout_walk_id is None and not player.can_reach(register, room):
            outcome = player.move(player.beside(register), self.world)
            reply = {"action_status": outcome.status, "result": outcome.result, **self.player_state(player)}
            if player.walking:
                self.checkout_walks[identity] = (player.walk_id, code)
                reply["checkout_walk_id"] = player.walk_id
                reply["result"] += " 到达收银台后结账，途中可用 stop 取消。"
            return reply
        return register.buy(self, identity, code, budget_minor)

    def deliver_order(self, payload):
        """Only Shop sends this after verifying a paid parent order with Payment."""
        identity, order, items = payload["buyer"], payload["order"], payload["items"]
        if (identity not in self.wallets or type(order) is not int or order <= 0
                or not isinstance(items, dict) or not items or payload["currency"] != "USD"
                or any(code not in self.shop_items or type(qty) is not int or qty < 1
                       for code, qty in items.items())):
            raise ValueError
        with self.lock:
            if order in self.delivered_orders:
                return
            player = self._ensure_player(identity)
            for code, qty in items.items():
                item = self.shop_items[code]
                key = identity, code
                pending = self.pending.get(key)
                if pending and pending.transfer_id == payload.get("requestId"):
                    del self.pending[key]
                for index in range(qty):
                    Purchase(item, f"shop_{order}_{code}_{index}").deliver(player, reduce_stock=False)
            self.delivered_orders.add(order)

    def confirm_purchase(self, identity, product, transfer_id):
        # Only the trusted game tool confirms a verified payment. Consume the
        # reservation under the world lock so a repeated confirmation cannot redeliver.
        with self.lock:
            key = identity, product
            purchase = self.pending.get(key)
            if purchase is None or transfer_id != purchase.transfer_id:
                return {"action_status": "denied", "result": "找不到这笔待确认购买，请检查背包。"}
            del self.pending[key]
            return purchase.deliver(self.players[identity])

    def execute(self, identity, command, *, budget_minor=None, checkout_walk_id=None):
        words = command.split(maxsplit=1)
        action = words[0].lower()
        arguments = words[1:] if action == "say" else command.split()[1:]
        command = " ".join([action, *arguments])
        if self.shop:
            self.refresh_shop(identity, action, arguments)
        # Movement, interaction and the resulting observation share one Python world state.
        with self.lock:
            player = self._ensure_player(identity)
            self.advance_walks()
            if command == "listen":
                return {**self.execute_here(identity, command), "heard": player.messages(history=True)}
            if action == "buy" and (self.purchase_token or self.shop):
                result = self.buy(identity, words[1].strip() if len(words) == 2 else "", budget_minor, checkout_walk_id)
                if result.get("action_status") == "payment_required":
                    return result
            else:
                result = self.execute_here(identity, command)
            messages = player.messages()
            return {**result, "heard": messages} if messages else result

    def snapshot(self):
        with self.lock:
            self.advance_walks()
            agents = [{"id": identity, "name": p.name, **self.player_state(p),
                       "inventory": [item.name for item in p.inventory]} for identity, p in self.players.items()]
            markers = [(p.name, p.position) for p in self.players.values()]
            paths = [p.remaining_path() for p in self.players.values() if p.walking]
            return {"world": self.world.name, "unit": self.world.unit, "agents": agents,
                    "map": render_players_map(self.world, markers, paths)}


def state_handler(game, *, speech_key=None):
    class State(ResponseHandler):
        def do_POST(self):
            self.send_error(404)

        def do_GET(self):
            if self.path == "/api/agents":
                authorized = bool(speech_key) and secrets.compare_digest(
                    self.headers.get("Authorization", "").encode(), b"Bearer " + speech_key.encode())
                self.respond_json(game.avatars(include_speech=authorized))
            elif self.path == "/api/state":
                self.respond_json(game.snapshot())
            else:
                self.send_error(404)

    return State


def command_handler(game):
    class Commands(ResponseHandler):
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
                    result = game.execute(identity, command.strip(), budget_minor=budget, checkout_walk_id=checkout_walk_id)
                else:
                    result = game.confirm_purchase(identity, product, transfer_id)
            except (ConnectionError, TimeoutError) as exc:
                self.respond(json.dumps({"error": str(exc)}, ensure_ascii=False).encode(),
                             "application/json", status=503)
                return
            self.respond_json(result)

    return Commands


def main():
    parser = argparse.ArgumentParser(description="启动文字地图游戏")
    parser.add_argument("--map", type=Path, default=Path(__file__).with_name("map.json"))
    parser.add_argument("--actions", type=Path, default=os.getenv("EMUVISTA_ACTIONS"), help="Trusted Python file defining setup(world)")
    parser.add_argument("--bind", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8088)
    parser.add_argument("--agents", type=Path, required=True, help="多人模式的 Agent 名册，包含 id、name 和 address")
    parser.add_argument("--state-port", "--observer-port", type=int, default=8090)
    parser.add_argument("--speech-key-file", type=Path, default=os.getenv("E20_SPEECH_KEY_FILE"),
                        help="Optional read-only key for avatar speech bubbles")
    args = parser.parse_args()
    speech_key = args.speech_key_file.read_text().strip() if args.speech_key_file else None
    payment_file = os.getenv("E20_PAYMENT_FILE")
    payment = json.loads(Path(payment_file).read_text()) if payment_file else None
    game = AgentGame(args.map, json.loads(args.agents.read_text()), payment=payment, actions=args.actions)
    with ThreadingHTTPServer((args.bind, args.port), command_handler(game)) as commands, \
         ThreadingHTTPServer((args.bind, args.state_port), state_handler(game, speech_key=speech_key)) as state:
        thread = Thread(target=commands.serve_forever, daemon=True)
        thread.start()
        try:
            print(f"游戏状态接口：http://{args.bind}:{state.server_port}/api/state", flush=True)
            state.serve_forever()
        finally:
            commands.shutdown()
            thread.join()


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        pass

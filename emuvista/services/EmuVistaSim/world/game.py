"""World loading, multiplayer sessions, command execution and shop transactions."""

import json
import runpy
from collections import Counter
from http.client import HTTPException
from ipaddress import IPv4Address
from math import dist, isfinite
from pathlib import Path
from threading import Lock
from time import monotonic
from urllib.request import urlopen
from uuid import NAMESPACE_URL, UUID, uuid4, uuid5

if __package__:
    from .map_objects import (
        ActionResult,
        CashRegister,
        Player,
        Purchase,
        Road,
        SpatialRoom,
    )
    from .views import play_location, render_players_map, scene_map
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
    from views import play_location, render_players_map, scene_map
    from world_map import WorldMap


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


def bearer_identity(key: UUID) -> str:
    """Derive a public avatar ID without exposing the private Play credential."""
    return str(uuid5(NAMESPACE_URL, f"emuvista:join:{key}"))


class AgentGame:
    def __init__(self, map_path, roster, *, payment=None, actions=None):
        self.world, self.default_spawn = load_game(map_path, actions)
        self.world.player = None
        self.scene = scene_map(self.world)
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
                self.shop_items = {}
                self.shop_products = {}
                self.delivered_orders = set()
            else:
                self.purchase_token = payment["purchase_token"]
            self.wallets = payment["wallets"]
            self.emails = payment["emails"]
            self.sellers = {self.profiles[i]["name"]: account for i, account in self.wallets.items()}
            if len(self.sellers) != len(self.wallets):
                raise ValueError("Wallet owners must have unique names")
            enabled = set(self.shop["registers"]) if self.shop else set()
            for building in self.world.all_buildings:
                for room in building.rooms:
                    for item in CashRegister.in_room(room):
                        if self.shop and item.id not in enabled:
                            continue
                        item.payment_enabled = True
                        if self.shop:
                            enabled.remove(item.id)
                            for code in item.catalog:
                                key = item.shop_item(code)
                                if key in self.shop_items:
                                    raise ValueError(f"重复的商店商品码 {key}")
                                self.shop_items[key] = (item, code)
            if enabled:
                raise ValueError(f"地图缺少已配置的收银台：{', '.join(sorted(enabled))}")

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
        # A campus spawn may be far from the first road in the source data.
        for road in sorted(self.world.roads, key=lambda road: road.id != self.default_spawn.location_id):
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
        if self.world.activities.income:
            self.world.activities.income.advance()
        now = monotonic()
        for player in self.players.values():
            player.advance(self.world, now)

    def player_state(self, player, *, include_path=False):
        state = player.state.snapshot(include_path=include_path)
        if player.room_id is not None:
            room = player.current_room(self.world)
            building = self.world.building(player.location_id)
            name, destination = self.world.entry_names(building, room)
            state.update(building_id=player.location_id, room_id=player.room_id,
                         building_name=name, room_name=destination, room_kind=room.kind)
        return state

    def resident_state(self, identity):
        """Sample one joined resident without consuming speech or arrival receipts."""
        with self.lock:
            player = self.players.get(identity)
            if player is None:
                return None
            self.advance_walks()
            state = player.state
            current = self.player_state(player)
            walk = current.get("walk", {})
            support = state.bed or state.seat
            activity = current.get("activity", {})
            inventory = Counter(item.name for item in player.inventory)

            # Match the same-room and outdoor hearing scopes of the scene description.
            if player.room_id is not None:
                people = [p.name for p in self.players.values() if p is not player
                          and (p.location_id, p.room_id) == (player.location_id, player.room_id)]
            else:
                people = [p.name for p in self.players.values() if p.can_hear(player)]
            visible = player.visible_items(self.world, player.look_radius)
            names = player.item_names(visible)
            return {
                "session": self.session,
                "location": {
                    "name": play_location(self.world, player)["location_name"],
                    "building": current.get("building_name"),
                    "room": current.get("room_name"),
                    "position": current["position"],
                },
                "movement": {
                    "status": state.movement,
                    "destination": state.walk.destination_name if state.walking else None,
                    "target": walk.get("target"),
                    "remaining_distance": walk.get("remaining_distance", 0),
                    "remaining_seconds": walk.get("remaining_seconds", 0),
                },
                "posture": {"status": state.posture, "object": support.name if support else None},
                "activity": {"status": state.activity, **{
                    k: activity[k] for k in ("kind", "role", "leader", "participants") if k in activity
                }},
                "inventory": [{"name": name, "count": count} for name, count in inventory.items()],
                "surroundings": {"people": people, "objects": [names[item.id] for item in visible]},
            }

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
            return {"session": self.session, "agents": agents}

    def execute_here(self, identity, command):
        player = self.players[identity]
        was_virtual = player.in_virtual_room(self.world)
        outcome = player.execute_local(command, self.world, sampled=True, residents=self.players.values())
        if was_virtual and not player.in_virtual_room(self.world):
            self.appearances[identity]["avatar_revision"] += 1
        if command.startswith("say ") and outcome.status == "completed":
            for listener in self.players.values():
                listener.hear(player, identity)
        reply = {"action_status": outcome.status, "result": outcome.result, **self.player_state(player)}
        if outcome.physical_event is not None:
            reply["physical_event"] = outcome.physical_event
        return reply

    def refresh_shop(self, identity, action, arguments):
        # WooCommerce owns prices and stock across game restarts. Never wait for it under the world lock.
        if action not in ("buy", "enter", "look", "status", "listen", "inspect", "get"):
            return
        with self.lock:
            player = self.players.get(identity)
            if player:
                player.advance(self.world, monotonic())
            if action == "enter":
                destination = Player.resolve_entry(arguments, self.world)
                room = None if isinstance(destination, ActionResult) else destination[1]
            else:
                room = player.current_room(self.world) if player else None
            if not room or not any(isinstance(i, CashRegister) and i.payment_enabled for i in room.items):
                return
        try:
            products = {}
            url = self.shop["catalog"]
            page = 1
            deadline = monotonic() + 4
            while True:
                remaining = deadline - monotonic()
                if remaining <= 0:
                    raise TimeoutError
                with urlopen(url, timeout=remaining) as response:
                    data = json.load(response)
                for product in data["products"]:
                    key = product.get("item")
                    if key in self.shop_items and product["currency"] == "USD":
                        stock = product["stock"] if product.get("available", True) else 0
                        products[key] = (product["id"], product["priceMinor"], stock)
                if not data.get("more") or len(products) == len(self.shop_items):
                    break
                if data.get("page") != page or not data["products"]:
                    raise ValueError("无效的商品分页。")
                page += 1
                separator = "&" if "?" in self.shop["catalog"] else "?"
                url = f"{self.shop['catalog']}{separator}page={page}"
        except (OSError, HTTPException, ValueError, KeyError, TypeError):
            if action == "buy":
                raise ConnectionError("暂时无法读取网店商品，未发起付款。") from None
            return
        with self.lock:
            self.shop_products.clear()
            for key, (register, code) in self.shop_items.items():
                listing = register.catalog[code]
                product = products.get(key)
                if product is None:
                    listing.stock = 0
                    continue
                self.shop_products[key], listing.price_minor, listing.stock = product

    def buy(self, identity, product_name, budget_minor, checkout_walk_id=None):
        player = self.players[identity]
        room = player.current_room(self.world)
        registers = [r for r in CashRegister.in_room(room) if r.payment_enabled] if room else []
        target = " ".join(product_name.split())
        register, code = CashRegister.product_names(registers).get(target, (None, None))
        # Only resume the same product and walk. A cancelled or superseded
        # approach must never start another walk or issue a payment quote.
        if checkout_walk_id is not None and (
            not register or self.checkout_walks.get(identity) != (checkout_walk_id, register.id, code)
            or player.walk_id != checkout_walk_id or player.walking
        ):
            return {"action_status": "denied", "result": "前往收银台的步行已取消或未完成，未付款。",
                    **self.player_state(player)}
        if player.walking:
            return {"action_status": "denied", "result": "正在步行，请到达后再购买，或用 stop 原地停下。",
                    **self.player_state(player)}
        self.checkout_walks.pop(identity, None)
        if not registers:
            return {"action_status": "denied", "result": "请先进入有收银台的房间，例如食堂取餐区或超市营业厅。",
                    **self.player_state(player)}
        if register is None:
            if any(" ".join(entry.name.split()) == target for r in registers for entry in r.catalog.values()):
                return {"action_status": "denied", "result": "有多种同名商品，请按 status 列出的完整名称购买。",
                        **self.player_state(player)}
            return {"action_status": "denied", "result": "当前房间没有该商品。用 status 查看商品和价格。",
                    **self.player_state(player)}
        if checkout_walk_id is None and not player.can_reach(register, room):
            outcome = player.move(player.beside(register), self.world)
            reply = {"action_status": outcome.status, "result": outcome.result, **self.player_state(player)}
            if player.walking:
                self.checkout_walks[identity] = (player.walk_id, register.id, code)
                reply["checkout_walk_id"] = player.walk_id
                reply["result"] += " 到达收银台后结账，途中可用 stop 取消。"
            return reply
        return register.buy(self, identity, code, budget_minor)

    def deliver_order(self, payload):
        """Only Shop sends this after verifying a paid parent order with Payment."""
        identity, order, items = payload["buyer"], payload["order"], payload["items"]
        if (identity not in self.wallets or type(order) is not int or order <= 0
                or not isinstance(items, dict) or not items or payload["currency"] != "USD"
                or any(key not in self.shop_items or type(qty) is not int or qty < 1
                       for key, qty in items.items())):
            raise ValueError
        with self.lock:
            if order in self.delivered_orders:
                return
            player = self._ensure_player(identity)
            for product, qty in items.items():
                register, code = self.shop_items[product]
                key = identity, product
                pending = self.pending.get(key)
                if pending and pending.transfer_id == payload.get("requestId"):
                    del self.pending[key]
                for index in range(qty):
                    unit = Purchase(register, code, f"shop_{order}_{product}_{index}")
                    unit.deliver(player, reduce_stock=False)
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

    def execute(self, identity, command, *, budget_minor=None, checkout_walk_id=None, sleep_check=None):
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
            if action == "sleep" and (self.profiles[identity].get("agentsoul") or sleep_check is not None):
                # A batched wake + sleep can arrive before the client has saved the wake receipt.
                last = player.state.last_wake_id
                if not sleep_check or (last and sleep_check.get("wake_id") != last):
                    return {"action_status": "denied", "result": "睡眠状态尚未同步，暂时无法入睡。",
                            **self.player_state(player)}
                player.state.sleep_allowed = sleep_check["allowed"]
            if command == "listen":
                return {**self.execute_here(identity, command), "heard": player.messages(history=True)}
            if action == "buy" and (self.purchase_token or self.shop) and not player.state.bed:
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
            agents = [{"id": identity, "name": p.name, **self.player_state(p), **play_location(self.world, p),
                       "inventory": [item.name for item in p.inventory]} for identity, p in self.players.items()]
            markers = [(p.name, p.position) for p in self.players.values()]
            paths = [p.remaining_path() for p in self.players.values() if p.walking]
            return {"world": self.world.name, "unit": self.world.unit, "agents": agents,
                    "map": render_players_map(self.world, markers, paths)}

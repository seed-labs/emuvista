"""Server side of the optional UE plugin. Runs without the UnrealCV client library."""

import json
from secrets import compare_digest
from threading import Condition

from .positions import UEPositions


class UEBridge:
    def __init__(self, game, key):
        for identity, entry in game.profiles.items():
            if "mesh_path" in entry and not (isinstance(entry["mesh_path"], str) and
                                             entry["mesh_path"].startswith("/Game/")):
                raise ValueError(f"Invalid mesh_path for {identity}")
        self.game = game
        self.key = key
        self.positions = UEPositions()
        self.walk_finished = Condition(game.lock)
        self.exchanged = Condition(game.lock)

    def status(self, identity):
        walk = self.positions.walks.get(self.positions.latest.get(identity))
        return dict(walk["response"]) if walk else None

    def update_walk(self, movement_id, walk):
        # Called under the world lock, including the initial UE acknowledgement.
        game = self.game
        player = game.players[walk["agent"]]
        status, command = walk["status"], walk["command"]
        if player.in_virtual_room(game.world) and status in ("walking", "arrived"):
            # Another confirmed command may have entered a room while UE handled this job.
            status = walk["status"] = "interrupted"
        if not player.in_virtual_room(game.world):
            point = tuple(walk["position"])
            if status == "walking" or (status == "arrived" and player.position != point):
                game.world.release_seat(player)
            player.set_position(point, game.world)
        if status == "arrived" and command:
            response = game.execute_here(walk["agent"], command, after_walk=True)
        else:
            label = command or "move"
            message = {
                "walking": f"正在步行，抵达后执行 {label}。" if command else f"已开始步行前往 {walk['target']}。",
                "arrived": f"已到达 {walk['target']}。",
                "superseded": f"{label} 已被新的移动指令替代。",
                "blocked": f"前往目标的路径受阻，{label} 未完成。",
                "interrupted": f"步行中断，{label} 未完成。",
            }[status]
            response = {"action_status": status, "result": message, **game.player_state(player)}
        walk["response"] = {**response, "movement_id": movement_id, "movement_status": status,
                            "target": walk["target"]}
        if status != "walking":
            self.walk_finished.notify_all()

    def refresh(self, identity):
        game = self.game
        with game.lock:
            player = game.players[identity]
            if player.in_virtual_room(game.world):
                return
            revision = game.appearances[identity]["avatar_revision"]
        point, _ = self.positions.position(identity, None, revision)
        with game.lock:
            player.move(point, game.world, observation=True)

    def walk_to(self, identity, target):
        """Wait for arrival before a transaction. Never hold the world lock while waiting for UE."""
        game = self.game
        with game.lock:
            if target is None:
                if identity not in self.positions.active:
                    return None
                target = game.players[identity].position
            revision = game.appearances[identity]["avatar_revision"]
        _, movement = self.positions.position(identity, target, revision)
        with self.walk_finished:
            walk = self.positions.walks[movement["movement_id"]]
            if not self.walk_finished.wait_for(lambda: walk["status"] != "walking", timeout=25):
                raise TimeoutError("未能及时到达收银台，未发起付款。")
            if walk["status"] != "arrived":
                return {**walk["response"], "result": "未能到达收银台，未发起付款。"}
        return None

    def execute(self, identity, command, words):
        game = self.game
        player = game.players[identity]
        action = words[0].lower()
        with game.lock:
            if player.in_virtual_room(game.world):
                return game.execute_here(identity, command)
            revision = game.appearances[identity]["avatar_revision"]
            if action == "move":
                try:
                    target = player.move_target(words)
                except ValueError:
                    return {"action_status": "denied", "result": player.MOVE_USAGE, **game.player_state(player)}
            elif ((action in ("look", "exit") and len(words) == 1) or
                  len(words) == 2):
                target = None
                active = self.positions.walks.get(self.positions.active.get(identity))
                if active and active["command"] == command:
                    return dict(active["response"])
            else:
                return game.execute_here(identity, command)
        if target is not None:
            return self.positions.position(identity, target, revision)[1]

        point, _ = self.positions.position(identity, None, revision)
        with game.lock:
            if player.in_virtual_room(game.world):
                return game.execute_here(identity, command)
            player.move(point, game.world, observation=True)
            target = player.approach(command, game.world, redirect=identity in self.positions.active)
            if hasattr(target, "status"):
                return {"action_status": target.status, "result": target.result, **game.player_state(player)}
            if target is None:
                return game.execute_here(identity, command)
        return self.positions.position(identity, target, revision, command)[1]

    def state_handler(self, base):
        game = self.game
        bridge = self

        class UEState(base):
            def authorized(self):
                return compare_digest(self.headers.get("Authorization", "").encode(),
                                      b"Bearer " + bridge.key.encode())

            def log_request(self, code="-", size="-"):
                if self.path != "/api/ue/exchange" or code != 200:
                    super().log_request(code, size)

            def do_POST(self):
                if self.path != "/api/ue/exchange":
                    self.send_error(404)
                    return
                if not self.authorized():
                    self.send_error(403)
                    return
                try:
                    size = int(self.headers.get("Content-Length", "0"))
                    if not 0 < size <= 128 * 1024:
                        raise ValueError
                    body = json.loads(self.rfile.read(size))
                    if body["session"] != game.session:
                        self.send_error(409)
                        return
                    if body.get("walking") is not True:
                        self.send_error(409, "A walking-capable UE bridge is required")
                        return
                    replies = body["replies"]
                    if not isinstance(replies, list) or not all(
                            isinstance(r, dict) and isinstance(r.get("id"), str) for r in replies):
                        raise ValueError
                    with bridge.exchanged:
                        batch = bridge.positions.exchange(replies, bridge.update_walk)
                        bridge.exchanged.notify_all()
                except (ValueError, TypeError, KeyError, OverflowError):
                    self.send_error(400)
                    return
                self.respond_json(batch)

            def do_GET(self):
                if self.path == "/api/ue/ready":
                    # Require a new authenticated exchange even when reusing a bridge.
                    # Waiting releases the world lock so the bridge can connect.
                    with bridge.exchanged:
                        previous = bridge.positions.last_seen
                        ready = bridge.exchanged.wait_for(
                            lambda: bridge.positions.last_seen != previous, timeout=1)
                    self.respond_json({"ready": ready})
                elif self.path == "/api/agents":
                    self.respond_json(game.avatars(include_speech=self.authorized()))
                elif self.path == "/api/movements":
                    self.respond_json(bridge.positions.history())
                else:
                    super().do_GET()

        return UEState

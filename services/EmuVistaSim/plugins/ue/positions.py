"""Bounded position requests and movement tracking for the UnrealCV host client."""

from math import isfinite
from threading import Event, Lock
from time import monotonic
from uuid import uuid4


class UEPositions:
    """Hand a bounded position request to the connected UE bridge and await its reply."""
    def __init__(self):
        self.lock = Lock()
        self.pending = {}
        self.walks = {}
        self.latest = {}
        self.active = {}
        self.last_seen = float("-inf")

    def position(self, identity, target, avatar_revision=0, command=None):
        call_id = uuid4().hex
        ready = Event()
        job = {"id": call_id, "agent": identity, "target": target, "avatar_revision": avatar_revision}
        with self.lock:
            if monotonic() - self.last_seen > 3:
                raise ConnectionError("UE 场景尚未连接，请在 EmuvistaSim 中开始 Play。")
            self.pending[call_id] = entry = {"job": job, "ready": ready, "sent": False,
                                             "command": command, "deadline": monotonic() + 8}
        try:
            if not ready.wait(8):
                raise TimeoutError("UE 未及时确认坐标。重新连接后请用 look 查询实际位置。")
            if "error" in entry:
                raise ConnectionError(entry["error"])
            return entry["position"], entry.get("movement", {})
        finally:
            with self.lock:
                self.pending.pop(call_id, None)

    def exchange(self, replies, update_walk):
        with self.lock:
            self.last_seen = monotonic()
            for reply in replies:
                call_id = reply["id"]
                point = reply.get("position")
                valid = (isinstance(point, list) and len(point) == 3 and
                         all(type(n) in (int, float) and isfinite(n) for n in point))
                status = reply.get("movement_status")
                if reply.get("progress"):
                    walk = self.walks.get(call_id)
                    if (valid and walk and self.active.get(walk["agent"]) == call_id and
                            status in ("walking", "arrived", "blocked", "interrupted")):
                        walk.update(status=status, position=point)
                        update_walk(call_id, walk)
                        if walk["status"] != "walking":
                            self.active.pop(walk["agent"], None)
                    continue
                entry = self.pending.get(call_id)
                if not entry or not entry["sent"] or entry["ready"].is_set():
                    continue
                has_target = entry["job"]["target"] is not None
                if valid and (not has_target or status in ("walking", "arrived", "blocked")):
                    entry["position"] = tuple(point)
                    if has_target:
                        agent = entry["job"]["agent"]
                        if status != "blocked":
                            previous = self.active.pop(agent, None)
                            if previous:
                                old = self.walks[previous]
                                old.update(status="superseded", position=point)
                                update_walk(previous, old)
                        walk = self.walks[call_id] = {
                            "agent": agent, "target": entry["job"]["target"], "command": entry["command"],
                            "status": status, "position": point,
                        }
                        self.latest[agent] = call_id
                        update_walk(call_id, walk)
                        if walk["status"] == "walking":
                            self.active[agent] = call_id
                        entry["movement"] = walk["response"]
                        if len(self.walks) > 1024 + len(self.active):
                            oldest = next(k for k, v in self.walks.items() if v["status"] != "walking")
                            del self.walks[oldest]
                else:
                    entry["error"] = str(reply.get("error") or "UE 未返回有效坐标。")[:512]
                entry["ready"].set()
            for entry in self.pending.values():
                if not entry["sent"] and monotonic() < entry["deadline"]:
                    entry["sent"] = True
                    return {"jobs": [entry["job"]], "tracking": dict(self.active)}
            return {"jobs": [], "tracking": dict(self.active)}

    def history(self):
        with self.lock:
            return {key: dict(walk) for key, walk in self.walks.items()}

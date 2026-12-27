"""Timed travel along a planned route and an optional action at its destination."""

from bisect import bisect_right
from dataclasses import dataclass, field
from itertools import accumulate, pairwise
from math import dist, hypot
from uuid import uuid4

from ..actions import ActionResult
from ..transform import Vector3, format_coords


@dataclass
class Walk:
    origin: Vector3
    target: Vector3
    path: list[tuple[float, float]]
    speed: float
    started: float
    on_arrival: str | None = None
    destination_name: str | None = None
    outcome: ActionResult | None = field(default=None, init=False)
    arrival_pending: bool = field(default=False, init=False)

    def __post_init__(self):
        self.id = uuid4().hex
        self.distances = list(accumulate((dist(a, b) for a, b in pairwise(self.path)), initial=0.0))
        self.length = hypot(self.distances[-1], self.target[2] - self.origin[2])
        self.duration = self.length / self.speed
        self.progress = 0.0 if self.duration else 1.0
        self.next_index = 1

    def height(self, progress: float) -> float:
        return self.origin[2] + (self.target[2] - self.origin[2]) * progress

    def remaining_points(self, position: Vector3) -> list[Vector3]:
        # Preserve the same slope at every turn, including a mid-walk viewer join.
        points = [position]
        for i in range(self.next_index, len(self.path) - 1):
            points.append((*self.path[i], self.height(self.distances[i] / self.distances[-1])))
        points.append(self.target)
        return points

    def position_at(self, now: float) -> Vector3:
        self.progress = min(1.0, max(0.0, now - self.started) / self.duration) if self.duration else 1.0
        if self.progress >= 1:
            return self.target
        # Interpolate height across the whole route and XY along the current segment.
        z = self.height(self.progress)
        if not self.distances[-1]:
            return self.origin[0], self.origin[1], z
        distance = self.progress * self.distances[-1]
        i = self.next_index = bisect_right(self.distances, distance, hi=len(self.path) - 1)
        t = (distance - self.distances[i - 1]) / (self.distances[i] - self.distances[i - 1])
        (x, y), (u, v) = self.path[i - 1], self.path[i]
        return x + (u - x) * t, y + (v - y) * t, z

    def info(self, position: Vector3, *, include_path=False) -> dict:
        info = {"target": self.target, "speed": self.speed,
                "remaining_distance": self.length * (1 - self.progress),
                "remaining_seconds": self.duration * (1 - self.progress)}
        if include_path:
            info.update(id=self.id, path=self.remaining_points(position))
        return info

    def status(self, position: Vector3) -> ActionResult:
        if self.outcome is not None:
            return self.outcome
        destination = format_coords(self.target)
        if self.destination_name:
            destination = f"{self.destination_name} {destination}"
        if self.progress >= 1:
            return ActionResult("arrived", f"已到达 {destination}。")
        info = self.info(position)
        return ActionResult(
            "walking",
            f"正以 {info['speed']:g} 米/秒走向 {destination}，"
            f"剩余 {info['remaining_distance']:.1f} 米，预计还需 {info['remaining_seconds']:.1f} 秒。",
        )

from dataclasses import dataclass
from math import dist, hypot

from ..transform import Vector3


@dataclass
class RoadSurface:
    road_id: str
    start: Vector3
    end: Vector3
    width: float

    @classmethod
    def from_dict(cls, record: dict) -> "RoadSurface":
        return cls(**record)


@dataclass
class Road:
    """A straight road segment described by its centerline and full width."""

    id: str
    name: str
    start: Vector3
    end: Vector3
    width: float
    description: str | None = None

    @classmethod
    def from_dict(cls, record: dict) -> "Road":
        return cls(**record)

    @property
    def midpoint(self) -> Vector3:
        return tuple((a + b) / 2 for a, b in zip(self.start, self.end))

    def distance_to(self, point: Vector3, *, round_caps: bool | None = None) -> float:
        """Distance to the finite road surface, including width and slope."""
        dx, dy, dz = (b - a for a, b in zip(self.start, self.end))
        horizontal = hypot(dx, dy)
        if horizontal == 0:
            raise ValueError(f"道路 {self.id} 的起终点应有不同的水平坐标")
        x, y, z = (p - a for p, a in zip(point, self.start))
        along = (x * dx + y * dy + z * dz) / (dx * dx + dy * dy + dz * dz)
        along = min(1, max(0, along))
        if round_caps:
            # A flat round-ended strip covers points within half a road width of the segment.
            offset = hypot(x - along * dx, y - along * dy)
            return hypot(max(0, offset - self.width / 2), z)
        across = (-x * dy + y * dx) / horizontal
        across = min(self.width / 2, max(-self.width / 2, across))
        nearest = (along * dx - across * dy / horizontal, along * dy + across * dx / horizontal, along * dz)
        return dist((x, y, z), nearest)

    @classmethod
    def generate_roads(
        cls,
        intersections: int,
        road_width: float = 8,
        seed: int | None = None,
        description: str | None = None,
        *,
        road_surfaces: list[RoadSurface] | None = None,
        block_length: float = 40.0,
    ) -> list["Road"]:
        """Generate a connected grid and optionally append its pavement segments to road_surfaces."""
        from ..generation.roads import layout_roads

        return layout_roads(
            cls,
            intersections,
            road_width,
            seed,
            description,
            road_surfaces=road_surfaces,
            block_length=block_length,
        )

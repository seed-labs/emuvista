"""A ground polygon in world XY metres, independent of a particular renderer."""

from dataclasses import dataclass, field
from math import dist, isfinite

from ..transform import Vector3

Ring = list[list[float]]

SURFACE_LABELS = {
    "water": "水域", "wetland": "湿地", "wood": "林地", "grass": "草地", "scrub": "灌木丛",
    "sand": "沙地", "park": "公园", "garden": "花园", "pitch": "运动场", "track": "跑道",
    "parking": "停车区", "pavement": "铺装地面", "ground": "地面",
}


SPORT_LABELS = {
    "basketball": "篮球场", "soccer": "足球场", "tennis": "网球场", "volleyball": "排球场",
    "badminton": "羽毛球场", "baseball": "棒球场", "table_tennis": "乒乓球场",
}


def _ring_area(ring):
    return abs(sum(ring[i-1][0] * y - ring[i-1][1] * x for i, (x, y) in enumerate(ring))) / 2


def _ring(points) -> Ring:
    ring = []
    for point in points:
        if (not isinstance(point, (list, tuple)) or len(point) != 2
                or not all(type(v) in (int, float) and isfinite(v) for v in point)):
            raise ValueError("地表轮廓需要有限的 XY 坐标。")
        if not ring or ring[-1] != list(point):
            ring.append(list(point))
    if ring and ring[0] == ring[-1]:
        ring.pop()
    if len(ring) < 3 or not _ring_area(ring):
        raise ValueError("地表轮廓需要至少三个不共线的点。")
    return ring


def contains_point(ring, point):
    """Even/odd crossing test, including edges. Accept open and closed rings."""
    x, y = point
    inside = False
    a, b = ring[-1]
    for c, d in ring:
        if (min(a, c) <= x <= max(a, c) and min(b, d) <= y <= max(b, d)
                and abs((c - a) * (y - b) - (d - b) * (x - a)) < 1e-7):
            return True
        if (b > y) != (d > y) and x < a + (c - a) * (y - b) / (d - b):
            inside = not inside
        a, b = c, d
    return inside


@dataclass
class Surface:
    """One outer boundary with optional cutouts. asset_path is a UE override."""

    id: str
    type: str
    footprint: Ring
    name: str | None = None
    holes: list[Ring] = field(default_factory=list)
    material: str | None = None
    asset_path: str | None = None
    description: str | None = None
    sport: str | None = None

    def __post_init__(self):
        if any(not isinstance(v, str) or not v.strip() for v in (self.id, self.type)):
            raise ValueError("地表需要非空的 id 和 type。")
        for value in (self.name, self.material, self.asset_path, self.description, self.sport):
            if value is not None and not isinstance(value, str):
                raise ValueError("地表名称、材质、资产路径和描述应为字符串。")
        self.footprint = _ring(self.footprint)
        self.holes = [_ring(hole) for hole in self.holes]
        if any(not contains_point(self.footprint, p) for hole in self.holes for p in hole):
            raise ValueError(f"地表 {self.id} 的内环超出外轮廓。")

    def contains(self, point) -> bool:
        return contains_point(self.footprint, point) and not any(contains_point(h, point) for h in self.holes)

    @property
    def area(self) -> float:
        """Planar area in square metres, independent of ring orientation."""
        return _ring_area(self.footprint) - sum(_ring_area(hole) for hole in self.holes)

    @property
    def type_label(self) -> str:
        return SURFACE_LABELS.get(self.type, self.type)

    @property
    def sport_labels(self) -> list[str]:
        if self.type != "pitch":
            return []
        if self.sport:
            return [SPORT_LABELS[key] for key in self.sport.split(";") if key in SPORT_LABELS]
        # Earlier exports included the sport only in the name or description.
        text = (self.name or "") + (self.description or "")
        return [label for label in SPORT_LABELS.values() if label.removesuffix("场") in text]

    @property
    def label(self) -> str:
        return self.name or next(iter(self.sport_labels), self.type_label)

    def nearest_point(self, position: Vector3) -> Vector3:
        """Project onto the ground polygon, including the shores of any cutouts."""
        x, y, _ = position
        if self.contains((x, y)):
            return x, y, 0
        best = float("inf")
        for ring in (self.footprint, *self.holes):
            a, b = ring[-1]
            for c, d in ring:
                dx, dy = c - a, d - b
                t = ((x - a) * dx + (y - b) * dy) / (dx * dx + dy * dy)
                t = min(1, max(0, t))
                u, v = a + t * dx, b + t * dy
                squared = (x - u) ** 2 + (y - v) ** 2
                if squared < best:
                    best, point = squared, (u, v, 0)
                a, b = c, d
        return point

    def distance_to(self, position: Vector3) -> float:
        return dist(position, self.nearest_point(position))

    @classmethod
    def from_dict(cls, record: dict) -> "Surface":
        return cls(**record)

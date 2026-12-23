import random
from collections.abc import Callable
from dataclasses import dataclass
from math import cos, isfinite, radians, sin

from ..models.building import HasRooms
from ..models.room import Room
from ..models.transform import Transform
from .catalog import load_record

Layout = Callable[[tuple[Room, ...], random.Random], tuple[Room, ...]]


# Placement quotas belong to individual loads, even for identical templates.
@dataclass(eq=False)
class BuildingAsset(HasRooms):
    """Unscaled footprint in map units; front_yaw is the local facade direction."""

    name: str
    width: float  # parallel to the street
    depth: float  # perpendicular to the street
    asset_path: str | None = None
    description: str | None = None
    front_yaw: float = 0  # degrees from the asset's local +X axis
    max_count: int | None = None  # per generated map

    rooms: tuple[Room, ...] = ()
    count: int | None = None
    min_count: int | None = None
    id_prefix: str | None = None
    layout: Layout | None = None
    owner: str = "public"

    @classmethod
    def load(cls, key: str, *, layout: str | Layout | None = None, **overrides) -> "BuildingAsset":
        """Load an independent template and select its interior layout for this experiment."""
        from ..prefabs import BUILDING_PREFABS

        if key in BUILDING_PREFABS:
            return BUILDING_PREFABS[key].load(layout=layout, **overrides)

        fields = load_record("buildings", key)
        layout_key = fields.pop("layout", None)
        if not callable(layout):
            if layout_key is not None:
                if layout_key not in BUILDING_PREFABS:
                    raise ValueError(f"未知的建筑布局 {layout_key!r}。")
                layout = BUILDING_PREFABS[layout_key].resolve_layout(layout)
            elif layout in (None, "standard"):
                layout = None
            else:
                raise ValueError(f"建筑素材 {key!r} 不支持 {layout!r} 模式。")
        return cls.from_dict(fields, layout=layout, **overrides)

    @classmethod
    def from_dict(cls, record: dict, **overrides) -> "BuildingAsset":
        """Build an independent template from local room and fixture definitions."""
        fields = {**record, **overrides}
        if "rooms" not in overrides:
            fields["rooms"] = tuple(Room.from_dict(room) for room in record.get("rooms", ()))
        return cls(**fields)

    @property
    def minimum(self) -> int:
        return self.count if self.count is not None else (self.min_count or 0)

    @property
    def maximum(self) -> int | None:
        return self.count if self.count is not None else self.max_count

    def local_rooms(self, rng: random.Random) -> tuple[Room, ...]:
        # Layouts may edit rooms in place. Give each placement its own local objects.
        if self.layout is None:
            return self.rooms
        rooms = tuple(room.clone() for room in self.rooms)
        for room in rooms:
            self._bind_room(room)
        return self.layout(rooms, rng)

    def place_rooms(self, transform: Transform, rng: random.Random) -> tuple[Room, ...]:
        return tuple(room.placed(transform) for room in self.local_rooms(rng))

    def __post_init__(self):
        self._bind_rooms()
        self.validate()

    def validate(self):
        if len({room.id for room in self.rooms}) != len(self.rooms):
            raise ValueError(f"{self.name} 的房间 ID 重复。")
        if not all(isfinite(value) and value > 0 for value in (self.width, self.depth)):
            raise ValueError("建筑的临街宽度和进深必须是正的有限数值。")
        if not isfinite(self.front_yaw):
            raise ValueError("素材的正面朝向必须是有限角度。")
        for key in ("count", "min_count", "max_count"):
            value = getattr(self, key)
            if value is not None and (type(value) is not int or value < 0):
                raise ValueError(f"{key} 必须是非负整数或 None。")
        if self.count is not None and (self.min_count is not None or self.max_count is not None):
            raise ValueError("固定 count 和范围 min_count、max_count 不能同时指定。")
        if self.maximum is not None and self.minimum > self.maximum:
            raise ValueError("min_count 不能超过 max_count。")
        if self.id_prefix is not None and (not self.id_prefix or any(c.isspace() for c in self.id_prefix)):
            raise ValueError("建筑 ID 前缀不能为空或包含空白。")

    def footprint(self) -> list[list[float]]:
        """Ground corners relative to the base center, in unscaled asset axes."""
        angle = radians(self.front_yaw)
        c, s = cos(angle), sin(angle)
        return [
            [d * c - w * s, d * s + w * c]
            for d, w in (
                (-self.depth / 2, -self.width / 2),
                (self.depth / 2, -self.width / 2),
                (self.depth / 2, self.width / 2),
                (-self.depth / 2, self.width / 2),
            )
        ]

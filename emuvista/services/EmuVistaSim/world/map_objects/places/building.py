from dataclasses import dataclass, field
from math import cos, isfinite, radians, sin
from typing import TYPE_CHECKING

from ..identifiers import assign_ids, available_id, bind_items, display_names, name_id
from ..transform import Transform, Vector3
from .road import Road
from .room import Room, SpatialRoom

if TYPE_CHECKING:
    from ..assets import BuildingAsset


class HasRooms:
    """Shared editing operations for templates and placed buildings."""

    name: str
    rooms: tuple[Room, ...]
    owner: str
    _item_ids = None

    def _bind_rooms(self):
        assign_ids(self.rooms, set(), strict=True)
        for room in self.rooms:
            self._bind_room(room)

    def get_room(self, room_id: str) -> Room:
        for room in self.rooms:
            if room.id == room_id:
                return room
        raise KeyError(f"{self.name} 没有房间 {room_id!r}。")

    def add_room(self, room: Room) -> Room:
        if room._building is not None:
            raise ValueError("该房间已属于一栋建筑。")
        if room._auto_base:
            room.id = available_id(room._auto_base, {r.id for r in self.rooms})
        elif any(r.id == room.id for r in self.rooms):
            raise ValueError(f"房间 {room.id!r} 已存在。")
        if self._item_ids is not None:
            bind_items(room.items, self._item_ids)
            room._item_ids = self._item_ids
        self.rooms = (*self.rooms, room)
        self._bind_room(room)
        return room

    def remove_room(self, room_id: str) -> Room:
        room = self.get_room(room_id)
        self.rooms = tuple(r for r in self.rooms if r is not room)
        room._building = None
        return room

    def _bind_room(self, room: Room):
        room._building = self

    def set_owner(self, owner: str):
        """Transfer the building and everything currently inside it."""
        self.owner = owner
        for room in self.rooms:
            room.owner = owner
            for item in room.items:
                item.owner = owner


@dataclass
class Building(HasRooms):
    """A building positioned and rotated about the center of its base."""

    id: str = ""
    name: str = ""
    transform: Transform = field(default_factory=lambda: Transform((0, 0, 0)))
    asset_path: str | None = None
    description: str | None = None
    footprint: list[list[float]] | None = None

    rooms: tuple[Room, ...] = ()
    entrance: Vector3 | None = None
    owner: str = "public"
    building_profile: dict | None = None

    @classmethod
    def from_dict(cls, record: dict) -> "Building":
        fields = record.copy()
        fields.pop("size", None)  # Legacy maps included explicit bounds.
        fields["rooms"] = tuple(Room.from_dict(room) for room in fields.get("rooms", ()))
        if fields.get("entrance") is not None:
            fields["entrance"] = tuple(fields["entrance"])
        transform = Transform.pop_from(fields)
        if transform is None:
            raise KeyError("base_center")
        return cls(**fields, transform=transform)

    def _bind_room(self, room: Room):
        super()._bind_room(room)
        if self.owner != "public" and room.owner is None:
            room.owner = self.owner
        if room.owner:
            for item in room.items:
                if item.owner == "public":
                    item.owner = room.owner

    def __post_init__(self):
        self._auto_base = None if self.id else name_id(self.name, "building")
        self.id = self.id or self._auto_base
        self._bind_rooms()
        if self.entrance is not None and (len(self.entrance) != 3 or not all(isfinite(n) for n in self.entrance)):
            raise ValueError(f"{self.id} 的入口需要三个有限坐标。")

    @property
    def doorway(self) -> Vector3:
        return self.entrance or self.transform.base_center

    def room_list(self) -> str:
        labels = "、".join(
            label + (" [空间房间]" if isinstance(room, SpatialRoom) else "")
            for room, label in zip(self.rooms, display_names(self.rooms))
        )
        return f"{len(self.rooms)} 个房间" + (f"：{labels}" if labels else "。")

    def outline_xy(self) -> list[tuple[float, float]]:
        """Project the transformed base onto the map's XY plane."""
        x, y, _ = self.transform.base_center
        sx, sy, _ = self.transform.scale
        rotation = self.transform.rotation
        pitch, yaw, roll = map(radians, (rotation.pitch, rotation.yaw, rotation.roll))
        outline = []
        for u, v in self.footprint or ():
            dx = u * sx * cos(pitch) + v * sy * sin(roll) * sin(pitch)
            dy = v * sy * cos(roll)
            outline.append((x + dx * cos(yaw) - dy * sin(yaw), y + dx * sin(yaw) + dy * cos(yaw)))
        return outline

    @classmethod
    def generate_buildings(
        cls,
        roads: list[Road],
        assets: list["BuildingAsset"],
        *,
        setback: float = 2,
        gap: float = 3,
        junction_margin: float = 5,
        seed: int | None = None,
        interior_seed: int | None = None,
    ) -> list["Building"]:
        """Fill street frontages with randomly chosen buildings facing their road."""
        from ..generation.buildings import place_buildings

        return place_buildings(
            cls,
            roads,
            assets,
            setback=setback,
            gap=gap,
            junction_margin=junction_margin,
            seed=seed,
            interior_seed=interior_seed,
        )

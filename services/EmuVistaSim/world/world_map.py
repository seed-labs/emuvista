import json
from dataclasses import asdict, dataclass, field
from math import ceil, dist, isclose, isfinite
from pathlib import Path

if __package__:
    from .map_objects import (
        Building,
        BuildingAsset,
        BuildingCapacityError,
        Item,
        ItemAsset,
        Player,
        Road,
        RoadSurface,
        SpatialRoom,
        Vector3,
    )
    from .map_objects.models.identifiers import assign_ids, bind_items
    from .navigation import Navigation
else:
    from map_objects import (
        Building,
        BuildingAsset,
        BuildingCapacityError,
        Item,
        ItemAsset,
        Player,
        Road,
        RoadSurface,
        SpatialRoom,
        Vector3,
    )
    from map_objects.models.identifiers import assign_ids, bind_items
    from navigation import Navigation


def format_map(value, indent=""):
    """Keep coordinate vectors and footprints inline, and give each object field its own line."""
    inner = indent + "  "
    if isinstance(value, dict) and value:
        entries = (json.dumps(k, ensure_ascii=False) + ": " + format_map(v, inner) for k, v in value.items())
        left, right = "{", "}"
    elif isinstance(value, (list, tuple)) and any(isinstance(item, dict) for item in value):
        entries = (format_map(item, inner) for item in value)
        left, right = "[", "]"
    else:
        return json.dumps(value, ensure_ascii=False, allow_nan=False)
    return left + "\n" + inner + (",\n" + inner).join(entries) + "\n" + indent + right


DEFAULT_WALK_SPEED = 1.75  # metres per real second, matching E20Avatar's 175 cm/s


@dataclass
class WorldMap:
    name: str
    unit: str = "m"
    roads: list[Road] = field(default_factory=list)
    buildings: list[Building] = field(default_factory=list)
    items: list[Item] = field(default_factory=list)
    player: Player | None = None
    road_surfaces: list[RoadSurface] | None = None

    # The UE level already contains the meshes for these buildings.
    level_buildings: list[Building] = field(default_factory=list)
    walk_speed: float = DEFAULT_WALK_SPEED

    @classmethod
    def generate(cls, name: str, assets: list[BuildingAsset], *, item_assets: tuple[ItemAsset, ...] = (),
                 seed: int | None = None,
                 interior_seed: int | None = None, road_width: float = 8, road_description: str | None = None,
                 setback: float = 2, gap: float = 3, junction_margin: float = 5) -> "WorldMap":
        """Size a connected grid from required frontage, then verify the actual placements."""
        if not isfinite(road_width) or road_width <= 0:
            raise ValueError("道路宽度必须是正的有限数值。")
        if not all(isfinite(v) and v >= 0 for v in (setback, gap, junction_margin)):
            raise ValueError("建筑退距、楼间距和路口预留距离必须是非负的有限数值。")
        for asset in assets:
            asset.validate()
        required = [asset for asset in assets if asset.minimum]
        demand = sum(asset.minimum * (asset.width + gap) for asset in required)
        widest = max((asset.width for asset in required), default=0)
        margin = max(junction_margin, road_width / 2 + setback)
        block = max(40.0, 4 * road_width, widest + 2 * margin)
        # Budget one usable side per link. Junctions and neighbouring streets can block the other.
        intersections = max(2, 1 + ceil(demand / (block - 2 * margin))) if required else 2
        for attempt in range(6):
            surfaces = []
            roads = Road.generate_roads(intersections, road_width, seed, road_description,
                                        road_surfaces=surfaces, block_length=block)
            try:
                buildings = Building.generate_buildings(
                    roads, assets, setback=setback, gap=gap, junction_margin=margin,
                    seed=seed, interior_seed=interior_seed,
                )
            except BuildingCapacityError:
                if attempt == 5:
                    raise
                intersections += max(1, intersections // 2)
                continue
            items = Item.generate_items(roads, buildings, list(item_assets), seed=seed)
            return cls(name, roads=roads, buildings=buildings, items=items, road_surfaces=surfaces)

    @property
    def all_buildings(self) -> list[Building]:
        return self.buildings + self.level_buildings

    def spatial_room_at(self, point: Vector3) -> tuple[Building, SpatialRoom] | None:
        return next(((b, room) for b in self.all_buildings for room in b.rooms
                     if isinstance(room, SpatialRoom) and room.contains(point)), None)

    def __post_init__(self):
        if type(self.walk_speed) not in (int, float) or not isfinite(self.walk_speed) or self.walk_speed <= 0:
            raise ValueError("walk_speed 必须是正的有限数值（米/秒）。")
        self._navigation: Navigation | None = None
        # Session state. Only seat capacities belong in the saved map.
        self._seating: list[tuple[Player, Item]] = []
        if any(item.transform is None for item in self.items):
            raise ValueError("街道上的物品需要坐标。")
        buildings = self.all_buildings
        assign_ids(buildings, {road.id for road in self.roads}, strict=True)
        # Keep IDs reserved even when an item leaves its room or enters a bag.
        self._item_ids = set()
        rooms = [room for building in buildings for room in building.rooms]
        inventory = self.player.inventory if self.player else []
        bind_items([*self.items, *inventory, *(item for room in rooms for item in room.items)], self._item_ids)
        for building in buildings:
            building._item_ids = self._item_ids
        for room in rooms:
            room._item_ids = self._item_ids

    def build_navigation(self):
        """Rebuild after setup or changes to static geometry. Never serialize the graph."""
        self._navigation = Navigation(self.all_buildings, self.items)

    @property
    def navigation(self) -> Navigation:
        if self._navigation is None:
            self.build_navigation()
        return self._navigation

    def seat_for(self, player: Player) -> Item | None:
        return next((item for occupant, item in self._seating if occupant is player), None)

    def occupants(self, item: Item) -> list[str]:
        return [player.name for player, seat in self._seating if seat is item]

    def release_seat(self, player: Player) -> None:
        self._seating = [(occupant, item) for occupant, item in self._seating if occupant is not player]

    def try_take_seat(self, player: Player, item: Item) -> bool:
        if len(self.occupants(item)) >= item.seats:
            return False
        self.release_seat(player)
        self._seating.append((player, item))
        return True

    def building(self, building_id: str) -> Building | None:
        return next((b for b in self.all_buildings if b.id == building_id), None)

    @classmethod
    def load(cls, path: Path) -> "WorldMap":
        return cls.from_dict(json.loads(path.read_text(encoding="utf-8")))

    @classmethod
    def from_dict(cls, data: dict) -> "WorldMap":
        return cls(
            name=data["name"], unit=data.get("unit", "m"),
            walk_speed=data.get("walk_speed", DEFAULT_WALK_SPEED),
            roads=[Road.from_dict(record) for record in data.get("roads", [])],
            road_surfaces=([RoadSurface.from_dict(record) for record in data["road_surfaces"]]
                           if "road_surfaces" in data else None),
            buildings=[Building.from_dict(record) for record in data.get("buildings", [])],
            level_buildings=[Building.from_dict(record) for record in data.get("level_buildings", [])],
            items=[Item.from_dict(record) for record in data.get("items", [])],
            player=Player.from_dict(data["player"]) if data.get("player") is not None else None,
        )

    def locate(self, position: Vector3) -> tuple[Building | Road | None, SpatialRoom | None]:
        """Find the enclosing room, a building anchor, or a road at a world position."""
        room = self.spatial_room_at(position)
        if room:
            return room
        for building in self.all_buildings:
            if dist(position, building.transform.base_center) <= 1e-9:
                return building, None
        for road in self.roads:
            if road.distance_to(position) <= 1e-9:
                return road, None
        return None, None

    def place_at(self, position: Vector3) -> Building | Road | None:
        return self.locate(position)[0]

    def nearby(self, position: Vector3, radius: float) -> list[tuple[float, str, str]]:
        return [(distance, kind, obj.name) for distance, kind, obj in self.nearby_objects(position, radius)]

    def nearby_objects(self, position: Vector3, radius: float) -> list[tuple[float, str, Road | Building | Item]]:
        matches = []
        for kind, objects in (("道路", self.roads), ("建筑", self.all_buildings), ("物品", self.items)):
            for obj in objects:
                if isinstance(obj, Road):
                    distance = obj.distance_to(position)
                elif isinstance(obj, Building) and obj.rooms:
                    distance = min(dist(position, obj.doorway), dist(position, obj.transform.base_center))
                else:
                    distance = dist(position, obj.transform.base_center)
                if distance <= radius or isclose(distance, radius, rel_tol=0, abs_tol=1e-9):
                    matches.append((distance, kind, obj))
        return sorted(matches, key=lambda match: match[0])

    def save(self, path: str | Path) -> None:
        data = asdict(self, dict_factory=lambda pairs: {k: v for k, v in pairs if v is not None})
        output = Path(path)
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(format_map(data) + "\n", encoding="utf-8")

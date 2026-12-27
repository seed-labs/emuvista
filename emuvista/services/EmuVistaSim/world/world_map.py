import json
from dataclasses import asdict, dataclass, field
from math import ceil, dist, isclose, isfinite
from pathlib import Path

if __package__:
    from .map_format import WORLD_FORMAT, expand_layers, format_map, pack_layers
    from .map_objects import (
        ActivityManager,
        Building,
        BuildingAsset,
        BuildingCapacityError,
        Item,
        ItemAsset,
        Player,
        Road,
        RoadSurface,
        SpatialRoom,
        Surface,
        Vector3,
    )
    from .map_objects.identifiers import assign_ids, bind_items
    from .navigation import Navigation
else:
    from map_format import WORLD_FORMAT, expand_layers, format_map, pack_layers
    from map_objects import (
        ActivityManager,
        Building,
        BuildingAsset,
        BuildingCapacityError,
        Item,
        ItemAsset,
        Player,
        Road,
        RoadSurface,
        SpatialRoom,
        Surface,
        Vector3,
    )
    from map_objects.identifiers import assign_ids, bind_items
    from navigation import Navigation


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
    default_ground: str | None = None
    ground_surfaces: list[Surface] | None = None
    round_road_caps: bool | None = None
    # Named premises can overlap roads, terrain and buildings without creating meshes or obstacles.
    sites: list[Surface] | None = None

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

    def ground_at(self, point: Vector3) -> Surface | None:
        """Report the most specific containing area, breaking ties by drawing order."""
        matches = (s for s in reversed(self.ground_surfaces or ()) if s.contains(point[:2]))
        return min(matches, key=lambda s: s.area, default=None)

    def spatial_room_at(self, point: Vector3) -> tuple[Building, SpatialRoom] | None:
        return next(((b, room) for b in self.all_buildings for room in b.rooms
                     if isinstance(room, SpatialRoom) and room.contains(point)), None)

    def __post_init__(self):
        if self.round_road_caps is not None and not isinstance(self.round_road_caps, bool):
            raise ValueError("round_road_caps 应为布尔值。")
        if self.round_road_caps and (self.road_surfaces is not None or
                                     any(r.start[2] != 0 or r.end[2] != 0 for r in self.roads)):
            raise ValueError("圆头道路仅适用于 Z 为 0 且未单独指定 road_surfaces 的地图。")
        if type(self.walk_speed) not in (int, float) or not isfinite(self.walk_speed) or self.walk_speed <= 0:
            raise ValueError("walk_speed 必须是正的有限数值（米/秒）。")
        if self.default_ground is not None and (not isinstance(self.default_ground, str) or not self.default_ground.strip()):
            raise ValueError("default_ground 应为非空的地表类型。")
        if self.ground_surfaces and len({s.id for s in self.ground_surfaces}) != len(self.ground_surfaces):
            raise ValueError("地表 ID 重复。")
        if self.sites and len({s.id for s in self.sites}) != len(self.sites):
            raise ValueError("场所 ID 重复。")
        self._navigation: Navigation | None = None
        # Live interactions never enter the saved map.
        self.activities = ActivityManager(self)
        # Reverse lookups only. PlayerState holds the actual seat or bed.
        self._resting: dict[int, Player] = {}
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

    def bed_for(self, player: Player) -> Item | None:
        return player.state.bed

    def sleeper(self, bed: Item) -> Player | None:
        return next((p for p in self._resting.values() if p.state.bed is bed), None)

    def start_sleep(self, player: Player, bed: Item) -> None:
        self.leave_position(player)
        player.state.bed = bed
        self._resting[id(player)] = player

    def wake(self, player: Player) -> None:
        if player.state.bed:
            player.state.bed = None
            self._resting.pop(id(player), None)

    def seat_for(self, player: Player) -> Item | None:
        return player.state.seat

    def occupants(self, item: Item) -> list[str]:
        return [p.name for p in self._resting.values() if p.state.seat is item]

    def leave_position(self, player: Player) -> None:
        """Moving, changing seats or going to bed interrupts stationary activities."""
        self.activities.leave(player)
        self.release_seat(player)

    def release_seat(self, player: Player) -> None:
        if player.state.seat:
            player.state.seat = None
            self._resting.pop(id(player), None)

    def try_take_seat(self, player: Player, item: Item) -> bool:
        if player.state.bed or self.sleeper(item) or len(self.occupants(item)) >= item.seats:
            return False
        self.leave_position(player)
        player.state.seat = item
        self._resting[id(player)] = player
        return True

    def building(self, building_id: str) -> Building | None:
        return next((b for b in self.all_buildings if b.id == building_id), None)

    @staticmethod
    def command_name(obj, peers):
        """Prefer names, falling back to IDs for ambiguous command arguments."""
        if any(p is not obj and obj.name in (p.name, p.id) for p in peers):
            return obj.id
        return obj.name

    def entry_names(self, building, room):
        return self.command_name(building, self.all_buildings), self.command_name(room, building.rooms)

    @classmethod
    def load(cls, path: Path) -> "WorldMap":
        return cls.from_dict(json.loads(path.read_text(encoding="utf-8")))

    @classmethod
    def from_dict(cls, data: dict) -> "WorldMap":
        if "format" in data:
            if data["format"] != WORLD_FORMAT:
                raise ValueError(f"无法加载地图格式 {data['format']!r}，地理底图请用 MapBase.load。")
            data = expand_layers(data)
        return cls(
            name=data["name"], unit=data.get("unit", "m"),
            walk_speed=data.get("walk_speed", DEFAULT_WALK_SPEED),
            default_ground=data.get("default_ground"),
            round_road_caps=data.get("round_road_caps"),
            ground_surfaces=([Surface.from_dict(record) for record in data["ground_surfaces"]]
                             if "ground_surfaces" in data else None),
            sites=([Surface.from_dict(record) for record in data["sites"]] if "sites" in data else None),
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
            if road.distance_to(position, round_caps=self.round_road_caps) <= 1e-9:
                return road, None
        return None, None

    def place_at(self, position: Vector3) -> Building | Road | None:
        return self.locate(position)[0]

    def nearby(self, position: Vector3, radius: float) -> list[tuple[float, str, str]]:
        return [(distance, kind, obj.label if isinstance(obj, Surface) else obj.name)
                for distance, kind, obj in self.nearby_objects(position, radius)]

    def nearby_objects(self, position: Vector3, radius: float) -> list[tuple[float, str, Road | Building | Item | Surface]]:
        matches = []
        for kind, objects in (("道路", self.roads), ("建筑", self.all_buildings), ("物品", self.items),
                              ("地表", self.ground_surfaces or []), ("场所", self.sites or [])):
            for obj in objects:
                if isinstance(obj, Road):
                    distance = obj.distance_to(position, round_caps=self.round_road_caps)
                elif isinstance(obj, Surface):
                    distance = obj.distance_to(position)
                elif isinstance(obj, Building):
                    distance = dist(position, obj.doorway)
                else:
                    distance = dist(position, obj.transform.base_center)
                if distance <= radius or isclose(distance, radius, rel_tol=0, abs_tol=1e-9):
                    matches.append((distance, kind, obj))
        return sorted(matches, key=lambda match: match[0])

    def save(self, path: str | Path, *, expanded: bool = False) -> None:
        """Save a self-contained JSON snapshot. Use expanded=True for older readers."""
        data = asdict(self, dict_factory=lambda pairs: {k: v for k, v in pairs if v is not None})
        if not expanded:
            data = {"format": WORLD_FORMAT, **pack_layers(data)}
        output = Path(path)
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(format_map(data) + "\n", encoding="utf-8")

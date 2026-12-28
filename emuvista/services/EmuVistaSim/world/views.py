"""Read-only scene data and SVG rendering shared by standalone Play and multiplayer."""

from dataclasses import asdict
from math import dist
from xml.etree import ElementTree as ET

if __package__:
    from .map_objects import SpatialRoom
    from .world_map import WorldMap
else:
    from map_objects import SpatialRoom
    from world_map import WorldMap


def scene_map(world: WorldMap):
    """Freeze the loaded scene before players can take items or change the world."""
    data = asdict(world, dict_factory=lambda pairs: {k: v for k, v in pairs if v is not None})
    data.pop("player", None)
    return data


def play_location(world, player):
    """Keep display labels independent of the arguments needed to enter a specific room."""
    if room := player.current_room(world):
        building = world.building(player.location_id)
        name, destination = world.entry_names(building, room)
        return {"location_name": f"{name} / {destination}",
                "enter_command": f"enter {name} {destination}"}
    nearest = min(world.all_buildings, key=lambda b: dist(player.position, b.doorway), default=None)
    if nearest:
        distance = dist(player.position, nearest.doorway)
        if distance == 0 and (nearest.entrance is not None or nearest.rooms):
            return {"location_name": f"{nearest.name}入口（室外）"}
    if ground := world.ground_at(player.position):
        return {"location_name": f"{ground.label}（室外）"}
    if nearest and distance <= player.look_radius:
        return {"location_name": f"{nearest.name}附近（室外）"}
    return {"location_name": "室外"}


GROUND_COLORS = {
    "concrete": "#384347", "pavement": "#5c676a", "asphalt": "#424d53", "parking": "#505b60",
    "grass": "#54845a", "wood": "#285a46", "scrub": "#38684b", "garden": "#457459",
    "park": "#4e6860", "sand": "#958662", "water": "#316f98", "wetland": "#34777a",
    "pitch": "#438375", "track": "#b65d4f", "acrylic": "#466b99", "artificial_turf": "#469359",
}


def polygon_path(surface):
    return " ".join("M " + " ".join(f"{x},{y}" for x, y in ring) + " Z"
                    for ring in [surface.footprint, *surface.holes])


def render_players_map(world: WorldMap, markers, paths=()) -> str:
    svg = ET.Element("svg", {"xmlns": "http://www.w3.org/2000/svg", "class": "street-map",
                             "role": "img", "aria-label": "道路、建筑、物品与玩家位置的 XY 俯视图"})
    # World +Y points up on the map.
    layer = ET.SubElement(svg, "g", transform="scale(1 -1)")
    points = [position[:2] for _, position in markers]
    if world.default_ground in GROUND_COLORS:
        svg.set("style", f"background: {GROUND_COLORS[world.default_ground]}")
    if world.ground_surfaces:
        ground = ET.SubElement(layer, "g", {"class": "ground-surfaces", "fill-rule": "evenodd"})
        for surface in world.ground_surfaces:
            color = GROUND_COLORS.get(surface.material) or GROUND_COLORS.get(surface.type, "#586562")
            shape = ET.SubElement(ground, "path", d=polygon_path(surface), fill=color)
            title = surface.label
            if surface.description:
                title += f" · {surface.description}"
            ET.SubElement(shape, "title").text = title
            points.extend(surface.footprint)
    if world.sites:
        sites = ET.SubElement(layer, "g", {"class": "sites", "fill": "none", "stroke": "#f0d18c",
                                         "stroke-width": "1.5", "stroke-dasharray": "6 4"})
        for site in world.sites:
            shape = ET.SubElement(sites, "path", d=polygon_path(site))
            ET.SubElement(shape, "title").text = f"{site.label} · 用地约 {site.area:,.0f} m²"
            # A campus can extend far beyond the imported streets. Keep the street view framed.
            if not world.roads and not world.all_buildings:
                points.extend(site.footprint)
    roads = ET.SubElement(layer, "g", {"class": "roads"})
    if world.round_road_caps:
        roads.set("stroke-linecap", "round")
    centers = ET.SubElement(layer, "g", {"class": "centerlines", "pointer-events": "none"})
    for road in world.roads:
        x1, y1, _ = road.start
        x2, y2, _ = road.end
        line = {"x1": str(x1), "y1": str(y1), "x2": str(x2), "y2": str(y2)}
        segment = ET.SubElement(roads, "line", line, **{"stroke-width": str(road.width)})
        ET.SubElement(segment, "title").text = road.name
        ET.SubElement(centers, "line", line)
        half = road.width / 2
        points.extend([(min(x1, x2) - half, min(y1, y2) - half),
                       (max(x1, x2) + half, max(y1, y2) + half)])

    buildings = ET.SubElement(layer, "g", {"class": "buildings"})
    rooms = ET.SubElement(layer, "g", {"class": "spatial-rooms", "fill": "#71c8ba"})
    for building in world.all_buildings:
        corners = building.outline_xy()
        if corners:
            shape = ET.SubElement(buildings, "polygon", points=" ".join(f"{x},{y}" for x, y in corners))
            points.extend(corners)
        else:
            x, y, _ = building.transform.base_center
            shape = ET.SubElement(buildings, "circle", cx=str(x), cy=str(y), r="1")
            points.append((x, y))
        ET.SubElement(shape, "title").text = building.name
        for room in building.rooms:
            if isinstance(room, SpatialRoom):
                left, bottom, _ = room.bounds_min
                right, top, _ = room.bounds_max
                area = ET.SubElement(rooms, "rect", x=str(left), y=str(bottom),
                                     width=str(right-left), height=str(top-bottom),
                                     attrib={"data-building-id": building.id, "data-room-id": room.id})
                ET.SubElement(area, "title").text = f"{building.name} / {room.name} · {room.bounds_min} 至 {room.bounds_max} {world.unit}"
                points.extend([(left, bottom), (right, top)])

    items = ET.SubElement(layer, "g", {"class": "items"})
    for item in world.items:
        x, y, z = item.transform.base_center
        if item.pickable:
            shape = ET.SubElement(items, "path", {"class": "pickable", "d": f"M {x} {y+1.2} l 1.2 -1.2 -1.2 -1.2 -1.2 1.2 Z"})
        else:
            shape = ET.SubElement(items, "circle", {"class": "fixed-item", "cx": str(x), "cy": str(y), "r": "0.95"})
        ET.SubElement(shape, "title").text = f"{item.name} · ({x:g}, {y:g}, {z:g})"
        points.extend([(x-1.2, y-1.2), (x+1.2, y+1.2)])

    xs, ys = zip(*(points or [(0, 0)]))
    width, height = max(xs) - min(xs), max(ys) - min(ys)
    padding = max(3, max(width, height) * 0.06)
    svg.set("viewBox", f"{min(xs)-padding} {-max(ys)-padding} {width+2*padding} {height+2*padding}")
    for path in paths:
        if path:
            ET.SubElement(layer, "polyline", {"class": "walk-route", "fill": "none",
                                             "points": " ".join(f"{x},{y}" for x, y in path)})
    for name, position in markers:
        marker = ET.SubElement(layer, "circle", {"class": "player-marker", "cx": str(position[0]),
                                                 "cy": str(position[1]), "r": str(padding * 0.23)})
        ET.SubElement(marker, "title").text = name
    return ET.tostring(svg, encoding="unicode")

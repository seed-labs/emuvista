"""Convert Play map and avatar responses from east/north/up to east/south/up."""


def _point(x, y, *z):
    return [x, -y, *z]


def _placement(record):
    result = record.copy()
    if pose := record.get("transform"):
        rotation = pose["rotation"]
        result["transform"] = {
            **pose, "base_center": _point(*pose["base_center"]),
            "rotation": {**rotation, "yaw": -rotation["yaw"], "roll": -rotation["roll"]},
        }
    if "footprint" in record:
        result["footprint"] = [_point(*p) for p in record["footprint"]]
    if "entrance" in record:
        result["entrance"] = _point(*record["entrance"])
    if "rooms" in record:
        result["rooms"] = [_room(room) for room in record["rooms"]]
    return result


def _room(room):
    result = {**room, "items": [_placement(item) for item in room["items"]]}
    if room.get("kind") == "spatial":
        lo, hi = room["bounds_min"], room["bounds_max"]
        result.update(bounds_min=[lo[0], -hi[1], lo[2]], bounds_max=[hi[0], -lo[1], hi[2]],
                      entry_point=_point(*room["entry_point"]))
    return result


def osm_scene(scene):
    """Reflect only the viewer copy. Play commands and the SVG retain north-positive Y."""
    result = scene.copy()
    for key in ("roads", "road_surfaces"):
        if key in scene:
            result[key] = [{**r, "start": _point(*r["start"]), "end": _point(*r["end"])} for r in scene[key]]
    for key in ("buildings", "level_buildings", "items"):
        if key in scene:
            result[key] = [_placement(record) for record in scene[key]]
    for key in ("ground_surfaces", "sites"):
        if key not in scene:
            continue
        result[key] = [
            {**s, "footprint": [_point(*p) for p in s["footprint"]],
             "holes": [[_point(*p) for p in ring] for ring in s["holes"]]}
            for s in scene[key]
        ]
    return result


def osm_avatars(snapshot):
    agents = []
    for agent in snapshot["agents"]:
        avatar = agent.copy()
        for key in ("position", "spawn_position", "exterior_position"):
            if key in agent:
                avatar[key] = _point(*agent[key])
        if walk := agent.get("walk"):
            avatar["walk"] = {**walk, "target": _point(*walk["target"]),
                              "path": [_point(*p) for p in walk["path"]]}
        agents.append(avatar)
    return {**snapshot, "agents": agents}

"""Lossless JSON storage for projected geography and playable worlds.

The simulation and scene API continue to use individual roads, rooms and items.
Only the on-disk records use polylines and references to embedded templates.
"""

import json
import re
from collections import Counter
from copy import deepcopy
from itertools import chain, pairwise

WORLD_FORMAT = "emuvista.world.v2"
_SEGMENT = re.compile(r"(road_[0-9]+)_(0|[1-9][0-9]*)")


def format_map(value, indent=""):
    """One field per line, with short records and coordinate vectors kept together."""
    inner = indent + "  "
    if isinstance(value, dict) and value:
        if all(not isinstance(v, (dict, list, tuple)) for v in value.values()):
            line = json.dumps(value, ensure_ascii=False, allow_nan=False)
            if len(line) + len(indent) <= 120:
                return line
        entries = (json.dumps(k, ensure_ascii=False) + ": " + format_map(v, inner) for k, v in value.items())
        left, right = "{", "}"
    elif isinstance(value, (list, tuple)) and value and isinstance(value[0], (dict, list, tuple)):
        entries = (format_map(item, inner) for item in value)
        if isinstance(value[0], (list, tuple)):
            entries = _coordinate_rows(entries, 116 - len(inner))
        left, right = "[", "]"
    else:
        return json.dumps(value, ensure_ascii=False, allow_nan=False)
    return left + "\n" + inner + (",\n" + inner).join(entries) + "\n" + indent + right


def _coordinate_rows(entries, width):
    row = ""
    for vector in entries:
        if row and len(row) + len(vector) + 2 > width:
            yield row
            row = ""
        row = f"{row}, {vector}" if row else vector
    if row:
        yield row


def _point(point):
    return point[:2] if point[2] == 0 else point


def _pack_roads(roads):
    """Only combine consecutive OSM segments with matching endpoints and attributes."""
    result = []
    previous = None
    for road in roads:
        match = _SEGMENT.fullmatch(road["id"]) if isinstance(road["id"], str) else None
        if not match:
            result.append(road)
            previous = None
            continue
        key, index = match[1], int(match[2])
        attrs = {k: v for k, v in road.items() if k not in ("id", "start", "end")}
        if previous != (key, index, road["start"], attrs):
            line = {"id": key, **attrs}
            if index:
                line["first_segment"] = index
            line["points"] = [_point(road["start"])]
            result.append(line)
        line["points"].append(_point(road["end"]))
        previous = key, index + 1, road["end"], attrs
    return result


def _expand_roads(roads):
    for road in roads:
        if "points" not in road:
            yield road
            continue
        attrs = road.copy()
        points = attrs.pop("points")
        first = attrs.pop("first_segment", 0)
        key = attrs.pop("id")
        if type(first) is not int or first < 0 or not isinstance(points, list) or len(points) < 2:
            raise ValueError(f"道路 {key} 需要非负起始编号和至少两个折点。")
        vertices = []
        for point in points:
            if not isinstance(point, (list, tuple)) or len(point) not in (2, 3):
                raise ValueError(f"道路 {key} 的折点需要两个或三个坐标。")
            vertices.append([*point, 0] if len(point) == 2 else list(point))
        for index, (start, end) in enumerate(pairwise(vertices), first):
            yield {"id": f"{key}_{index}", "start": start.copy(), "end": end.copy(), **attrs}


def _compact_object(record):
    if record.get("owner") == "public":
        del record["owner"]
    transform = record.get("transform")
    if transform:
        if transform.get("rotation") == {"pitch": 0, "yaw": 0, "roll": 0}:
            del transform["rotation"]
        if tuple(transform.get("scale", ())) == (1, 1, 1):
            del transform["scale"]


def _compact_item(item):
    _compact_object(item)
    if item["pickable"] is False:
        del item["pickable"]
    # Item.create dispatches a legacy seat by its positive capacity even without a type.
    default_seats = 1 if item.get("type") in ("bench", "chair") else 0
    if item["seats"] == default_seats:
        del item["seats"]


def _room_layout(building, room):
    """Only local, fixed fixtures can share a layout. Keep any suffix in original order."""
    prefix = f"{building['id']}.{room['id']}."
    fixtures, owners = [], {}
    for item in room["items"]:
        if item.get("pickable") or "catalog" in item or not item["id"].startswith(prefix):
            break
        local = item["id"][len(prefix) :]
        if not local:
            break
        fixture = {**item, "id": local}
        if "owner" in fixture:
            owners[local] = fixture.pop("owner")
        fixtures.append(fixture)
    return fixtures, owners


def _pack_rooms(buildings):
    layouts = {}
    for building in buildings:
        _compact_object(building)
        if not building["rooms"]:
            del building["rooms"]
            continue
        for room in building["rooms"]:
            if room["kind"] == "virtual":
                del room["kind"]
            if not room["items"]:
                del room["items"]
                continue
            for item in room["items"]:
                _compact_item(item)
            if room.get("kind") == "spatial":
                continue
            fixtures, owners = _room_layout(building, room)
            if fixtures:
                signature = json.dumps(fixtures, ensure_ascii=False, allow_nan=False, sort_keys=True)
                if signature not in layouts:
                    layouts[signature] = (fixtures, [])
                layouts[signature][1].append((room, owners))

    prefabs = {}
    for fixtures, instances in layouts.values():
        if len(instances) < 2:
            continue
        key = f"layout_{len(prefabs) + 1}"
        prefabs[key] = fixtures
        for room, owners in instances:
            room["prefab"] = key
            if owners:
                room["owners"] = owners
            extras = room.pop("items")[len(fixtures) :]
            if extras:
                room["items"] = extras
    return prefabs


def _share(records, field, prefix):
    """Replace repeated text or field lists with explicit, file-local references."""
    values = []
    for record in records:
        value = record.get(field)
        if isinstance(value, list) and all(isinstance(v, str) for v in value):
            value = tuple(value)
        if isinstance(value, (str, tuple)) and value:
            values.append((record, value))
    counts = Counter(value for _, value in values)
    keys = {}
    for record, value in values:
        if counts[value] > 1:
            key = keys.setdefault(value, f"{prefix}_{len(keys) + 1}")
            del record[field]
            record[field + "_ref"] = key
    return {key: value for value, key in keys.items()}


def _resolve(record, field, table):
    key = field + "_ref"
    if key not in record:
        return record
    index = record[key]
    if field in record or not isinstance(index, str) or index not in table:
        raise ValueError(f"无效的 {key} 引用：{index!r}。")
    result = record.copy()
    del result[key]
    result[field] = deepcopy(table[index])
    return result


def _expand_room(building_id, room, prefabs):
    if "prefab" not in room:
        return room
    fields = room.copy()
    key = fields.pop("prefab")
    owners = fields.pop("owners", {})
    if not isinstance(key, str) or key not in prefabs:
        raise ValueError(f"未知的房间模板 {key!r}。")
    fixtures = deepcopy(prefabs[key])
    if not isinstance(fixtures, list) or not fixtures:
        raise ValueError(f"房间模板 {key} 需要物品列表。")
    codes = {item["id"] for item in fixtures}
    if len(codes) != len(fixtures) or not isinstance(owners, dict) or owners.keys() - codes:
        raise ValueError(f"房间模板 {key} 的物品编号重复或所有者引用无效。")
    for item in fixtures:
        local = item["id"]
        if local in owners:
            item["owner"] = owners[local]
        item["id"] = f"{building_id}.{room['id']}.{local}"
    fields["items"] = fixtures + fields.get("items", [])
    if len({item["id"] for item in fields["items"]}) != len(fields["items"]):
        raise ValueError(f"房间 {room['id']} 的附加物品与模板物品编号冲突。")
    return fields


def pack_layers(data):
    """Factor a fresh dataclass export in place, never the running world."""
    data["roads"] = _pack_roads(data["roads"])
    for surface in chain(data.get("ground_surfaces") or (), data.get("sites") or ()):
        if not surface["holes"]:
            del surface["holes"]
    for item in chain(data["items"], data.get("player", {}).get("inventory", ())):
        _compact_item(item)
    buildings = [*data["buildings"], *data.get("level_buildings", ())]
    prefabs = _pack_rooms(buildings)
    if prefabs:
        data["room_prefabs"] = prefabs
    descriptions = _share((r for b in buildings for r in b.get("rooms", ())), "description", "text")
    if descriptions:
        data["room_descriptions"] = descriptions
    profiles = (b["building_profile"] for b in buildings if b.get("building_profile"))
    field_sets = _share(profiles, "inferred_fields", "set")
    if field_sets:
        data["inferred_field_sets"] = field_sets
    return data


def expand_layers(data):
    """Restore independent records before the regular map object loaders bind IDs."""
    fields = data.copy()
    fields["roads"] = list(_expand_roads(data.get("roads", [])))
    prefabs = fields.pop("room_prefabs", {})
    descriptions = fields.pop("room_descriptions", {})
    field_sets = fields.pop("inferred_field_sets", {})
    if not all(isinstance(table, dict) for table in (prefabs, descriptions, field_sets)):
        raise ValueError("地图的模板和引用表需要以 JSON 对象保存。")
    for layer in ("buildings", "level_buildings"):
        if layer not in data:
            continue
        fields[layer] = []
        for original in data[layer]:
            building = original.copy()
            if building.get("building_profile"):
                building["building_profile"] = _resolve(
                    building["building_profile"], "inferred_fields", field_sets
                )
            building["rooms"] = [
                _expand_room(building["id"], _resolve(room, "description", descriptions), prefabs)
                for room in building.get("rooms", ())
            ]
            fields[layer].append(building)
    return fields

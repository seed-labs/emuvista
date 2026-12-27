"""Convert mapped outdoor areas to ground polygons in drawing order."""

from math import hypot

from emuvista.services.EmuVistaSim.world.map_objects import Surface
from emuvista.services.EmuVistaSim.world.map_objects.places.surface import (
    contains_point,
)

from .geometry import center, outlines


def surface_type(tags):
    if (tags.get("building") not in (None, "no") or tags.get("indoor") == "yes"
            or tags.get("location") == "underground" or tags.get("parking") == "underground"
            or tags.get("area") == "no" or tags.get("tunnel") == "yes"):
        return None
    natural = tags.get("natural")
    if natural == "water" or tags.get("waterway") == "riverbank":
        return "water"
    if natural in ("wood", "wetland", "scrub", "sand"):
        return natural
    if natural == "beach":
        return "sand"
    if natural == "grassland" or tags.get("landuse") in ("grass", "meadow"):
        return "grass"
    if tags.get("landuse") == "forest":
        return "wood"
    if tags.get("amenity") in ("parking", "bicycle_parking"):
        return "parking"
    if tags.get("leisure") in ("pitch", "track", "garden", "park"):
        return tags["leisure"]
    # A closed road (e.g. a roundabout) may also carry a surface tag.
    if tags.get("area:highway") or (tags.get("highway") and tags.get("area") == "yes"):
        return "pavement"
    if tags.get("surface") and not tags.get("highway"):
        return "ground"
    return None


def polygons_for(candidates, area, prefix):
    """Project named areas and ground cover with the same multipolygon rules."""
    # Exclude duplicate outer ways, keeping inner features such as grassy islands.
    members = {m["ref"] for e, _ in candidates if e["type"] == "relation"
               for m in e.get("members", []) if m["type"] == "way" and m.get("role", "") in ("outer", "")}
    for element, kind in candidates:
        if element["type"] == "way" and element["id"] in members:
            continue
        tags = element["tags"]
        key = f"{prefix}_{element['type']}_{element['id']}"
        holes = list(outlines(element, area, inner=True))
        for index, ring in enumerate(outlines(element, area)):
            if hypot(*center(ring)) > area.radius:
                continue
            yield Surface(
                id=key if not index else f"{key}_{index}", type=kind,
                name=tags.get("name:zh") or tags.get("name"),
                material=tags.get("surface") if prefix == "surface" else None,
                sport=tags.get("sport") if kind == "pitch" else None,
                description=tags.get("description:zh") or tags.get("description"),
                footprint=ring, holes=[h for h in holes if contains_point(ring, h[0])],
            )


def surfaces_for(elements, area):
    candidates = [(e, kind) for e in elements if e["type"] in ("way", "relation")
                  if (kind := surface_type(e.get("tags", {})))]
    surfaces = polygons_for(candidates, area, "surface")
    # Broad areas go underneath more specific features. Roads are drawn last.
    order = {"park": 0, "garden": 0, "grass": 1, "wood": 1, "water": 3}
    return sorted(surfaces, key=lambda s: order.get(s.type, 2))

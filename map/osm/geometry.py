"""Small WGS84 neighborhoods in EmuVistaSim's east/north XY plane."""

from math import cos, inf, radians, sin, sqrt


class LocalMap:
    """Project the entire input unless a caller explicitly requests a circular crop."""

    def __init__(self, lat, lon, radius=inf):
        if not (-90 < lat < 90 and -180 <= lon <= 180 and radius > 0):
            raise ValueError("需要有效的纬度、经度和正半径（米）。")
        self.lat, self.lon, self.radius = lat, lon, radius
        # WGS84 parallel and meridian scale at the center, constant across this block.
        e2 = 0.00669437999014
        w = sqrt(1 - e2 * sin(radians(lat)) ** 2)
        self.east = radians(6378137 * cos(radians(lat)) / w)
        self.north = radians(6378137 * (1 - e2) / w**3)

    def xy(self, node):
        delta = (node["lon"] - self.lon + 180) % 360 - 180
        return round(delta * self.east, 3), round((node["lat"] - self.lat) * self.north, 3)

    def clip(self, start, end):
        """Intersect a road segment with the disk, even if both endpoints are outside."""
        if self.radius == inf:
            return [(*start, 0), (*end, 0)] if start != end else None
        x, y = start
        dx, dy = end[0] - x, end[1] - y
        a = dx * dx + dy * dy
        if not a:
            return None
        t = -(x * dx + y * dy) / a
        remaining = self.radius**2 - (x + t * dx)**2 - (y + t * dy)**2
        if remaining <= 0:
            return None
        half = sqrt(remaining / a)
        low, high = max(0, t - half), min(1, t + half)
        if (high - low) * sqrt(a) < 0.01:
            return None
        return [(round(x + f * dx, 3), round(y + f * dy, 3), 0) for f in (low, high)]


def rings(parts):
    """Join unordered or reversed OSM multipolygon way members by shared endpoints."""
    while parts:
        ring = parts.pop()
        while ring[0] != ring[-1]:
            for index, part in enumerate(parts):
                if part[0] == ring[-1] or part[-1] == ring[-1]:
                    ring.extend((part if part[0] == ring[-1] else part[::-1])[1:])
                    parts.pop(index)
                    break
            else:
                break
        if len(ring) >= 4 and ring[0] == ring[-1]:
            yield ring


def outlines(element, area, *, inner=False):
    if element["type"] == "way":
        if not inner and element.get("geometry"):
            yield from rings([[area.xy(p) for p in element["geometry"]]])
    elif element["type"] == "relation":
        yield from rings([[area.xy(p) for p in member["geometry"]]
                          for member in element.get("members", [])
                          if member.get("role", "") in (("inner",) if inner else ("outer", ""))
                          and member.get("geometry")])


def center(ring):
    xs, ys = zip(*ring)
    return round((min(xs) + max(xs)) / 2, 3), round((min(ys) + max(ys)) / 2, 3)

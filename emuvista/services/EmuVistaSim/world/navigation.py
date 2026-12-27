"""Static 2D visibility graph for walking between buildings and through shop doors."""

from heapq import heappop, heappush
from itertools import combinations, pairwise
from math import dist, inf

if __package__:
    from .map_objects import SpatialRoom, Vector3
else:
    from map_objects import SpatialRoom, Vector3

Point = tuple[float, float]
Box = tuple[float, float, float, float]  # min x, min y, max x, max y
CLEARANCE = 0.35  # room for the avatar centre on either side of a wall
DOOR_HALF_GAP = 0.5  # usable opening after allowing for the avatar
EPSILON = 1e-8


def room_obstacles(room: SpatialRoom):
    """Leave an opening on the wall nearest the room's inside entry point."""
    x1, y1, _ = room.bounds_min
    x2, y2, _ = room.bounds_max
    x, y, _ = room.entry_point
    distances = (x - x1, x2 - x, y - y1, y2 - y)
    door = distances.index(min(distances))
    for side, wall in enumerate((x1, x2, y1, y2)):
        low, high, centre = (y1, y2, y) if side < 2 else (x1, x2, x)
        spans = [(low - CLEARANCE, high + CLEARANCE)]
        if side == door:
            spans = [(low - CLEARANCE, centre - DOOR_HALF_GAP), (centre + DOOR_HALF_GAP, high + CLEARANCE)]
        for a, b in spans:
            if a < b:
                if side < 2:
                    yield wall - CLEARANCE, a, wall + CLEARANCE, b
                else:
                    yield a, wall - CLEARANCE, b, wall + CLEARANCE

    # The map has fixture centres but no mesh sizes. Ignore stock and products on the displays.
    for item in room.items:
        if item.category in {"checkout", "produce", "bread", "fridge", "shelf"} and not item.pickable:
            x, y, _ = item.transform.base_center
            yield x - 0.7, y - 0.7, x + 0.7, y + 0.7


def obstacles(buildings, items):
    for building in buildings:
        rooms = [room for room in building.rooms if isinstance(room, SpatialRoom)]
        if rooms:
            for room in rooms:
                yield from room_obstacles(room)
        elif outline := building.outline_xy():
            # E40 facades are rectangular. For other shapes use a conservative bounding box.
            xs, ys = zip(*outline)
            yield min(xs) - CLEARANCE, min(ys) - CLEARANCE, max(xs) + CLEARANCE, max(ys) + CLEARANCE
    for item in items:
        if item.seats and not item.pickable:
            x, y, _ = item.transform.base_center
            dx, dy = (1.2, 0.65) if round(item.transform.rotation.yaw / 90) % 2 else (0.65, 1.2)
            yield x - dx, y - dy, x + dx, y + dy


class Navigation:
    def __init__(self, buildings, items):
        self.boxes: list[Box] = list(obstacles(buildings, items))
        self.edges: dict[Point, list[tuple[Point, float]]] = {}
        for left, bottom, right, top in self.boxes:
            for point in ((left, bottom), (left, top), (right, bottom), (right, top)):
                if self.free(point):
                    self.edges[point] = []
        for a, b in combinations(self.edges, 2):
            if self.visible(a, b):
                length = dist(a, b)
                self.edges[a].append((b, length))
                self.edges[b].append((a, length))

    def free(self, point: Point) -> bool:
        x, y = point
        return not any(left < x < right and bottom < y < top for left, bottom, right, top in self.boxes)

    def surface_points(self, surface, origin: Vector3):
        """Offer nearby outdoor goals inside the polygon, including narrow or split areas."""
        if surface.contains(origin[:2]) and self.free(origin[:2]):
            yield (*origin[:2], 0)

        def goal(point):
            # Keep movement receipts readable without rounding out of a narrow strip.
            rounded = tuple(round(v, 3) for v in point)
            if surface.contains(rounded) and self.free(rounded):
                return (*rounded, 0)
            if rounded != point and surface.contains(point) and self.free(point):
                return (*point, 0)
            return None

        # The closest edge may lie in a building box or on the edge of a hole.
        # Try a short step inside first, without scanning a large park or forest.
        x, y, _ = surface.nearest_point(origin)
        distance = dist(origin[:2], (x, y))
        if distance:
            # Continue across the boundary before trying offsets along it.
            inside = (x + (x - origin[0]) / distance, y + (y - origin[1]) / distance)
            if candidate := goal(inside):
                yield candidate
        offsets = (-1, 0, 1)
        nearby = [(x + dx, y + dy) for dx in offsets for dy in offsets if dx or dy]
        for point in sorted(nearby, key=lambda p: dist(origin[:2], p)):
            if candidate := goal(point):
                yield candidate

        # Horizontal slices change at polygon vertices and building edges. Split
        # each slice on both so a blocked centre doesn't hide the free portions.
        rings = [surface.footprint, *surface.holes]
        xs, ys = zip(*surface.footprint)
        left, right, bottom, top = min(xs), max(xs), min(ys), max(ys)
        boxes = [(l, b, r, t) for l, b, r, t in self.boxes
                 if l < right and left < r and b < top and bottom < t]
        levels = {v for ring in rings for _, v in ring}
        levels.update(v for _, b, _, t in boxes for v in (b, t) if bottom < v < top)
        heights = sorted(levels)
        rows = [(a + b) / 2 for a, b in pairwise(heights)]
        for row in sorted(rows, key=lambda v: abs(v - origin[1])):
            cuts = set()
            for ring in rings:
                a, b = ring[-1]
                for c, d in ring:
                    if (b > row) != (d > row):
                        cuts.add(a + (row - b) * (c - a) / (d - b))
                    a, b = c, d
            for l, b, r, t in boxes:
                if b < row < t:
                    cuts.update((l, r))
            midpoints = [((l + r) / 2, row) for l, r in pairwise(sorted(cuts))]
            for point in sorted(midpoints, key=lambda p: abs(p[0] - origin[0])):
                if candidate := goal(point):
                    yield candidate

    def visible(self, a: Point, b: Point) -> bool:
        """Test segment vs open rectangles. Touching the expanded edges is safe."""
        x, y = a
        dx, dy = b[0] - x, b[1] - y
        if not dx and not dy:
            return self.free(a)
        xmin, xmax = sorted((x, b[0]))
        ymin, ymax = sorted((y, b[1]))
        for left, bottom, right, top in self.boxes:
            if xmax <= left or xmin >= right or ymax <= bottom or ymin >= top:
                continue
            # The third separating axis is the segment normal. Project the box onto it.
            offset = abs(dy * (left + right - 2 * x) - dx * (bottom + top - 2 * y))
            radius = abs(dy) * (right - left) + abs(dx) * (top - bottom)
            if offset < radius - EPSILON:
                return False
        return True

    def route(self, origin: Vector3, target: Vector3) -> list[Point] | None:
        start, goal = origin[:2], target[:2]
        if not self.free(start) or not self.free(goal):
            return None
        if self.visible(start, goal):
            return [start, goal]

        # Only the endpoints change between requests. Connect the goal lazily:
        # when visible from the cheapest A* node, the remaining heuristic is exact.
        queue = [(dist(start, goal), 0.0, start)]
        costs = {start: 0.0}
        previous = {}
        while queue:
            _, cost, point = heappop(queue)
            if cost > costs[point]:
                continue
            if point != start and self.visible(point, goal):
                path = [goal, point]
                while point != start:
                    point = previous[point]
                    path.append(point)
                return path[::-1]
            if point == start:
                neighbors = ((p, dist(start, p)) for p in self.edges if self.visible(start, p))
            else:
                neighbors = self.edges[point]
            for neighbor, length in neighbors:
                candidate = cost + length
                if candidate < costs.get(neighbor, inf):
                    costs[neighbor] = candidate
                    previous[neighbor] = point
                    heappush(queue, (candidate + dist(neighbor, goal), candidate, neighbor))
        return None

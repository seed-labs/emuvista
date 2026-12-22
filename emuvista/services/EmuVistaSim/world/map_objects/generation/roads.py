import random
from math import isfinite

from ..models.road import Road, RoadSurface


def layout_roads(
    road_type: type[Road],
    intersections: int,
    road_width: float,
    seed: int | None,
    description: str | None,
    *,
    road_surfaces: list[RoadSurface] | None,
    block_length: float,
) -> list[Road]:
    if type(intersections) is not int or intersections < 0:
        raise ValueError("路口数量必须是非负整数。")
    if not isfinite(road_width) or road_width <= 0:
        raise ValueError("道路宽度必须是大于零的有限数值。")
    if not isfinite(block_length) or block_length <= 0:
        raise ValueError("街区长度必须是正的有限数值。")
    spacing = max(block_length, 4 * road_width)
    if not isfinite(spacing * (intersections + 1)):
        raise ValueError("路网尺寸超出坐标范围。")
    rng = random.Random(seed)
    directions = [(1, 0), (0, 1), (-1, 0), (0, -1)]
    roads = []

    def add_road(start, end, default_description):
        number = len(roads) + 1
        roads.append(
            road_type(
                f"road_{number}",
                f"道路 {number}",
                start,
                end,
                road_width,
                description=default_description if description is None else description,
            )
        )

    if intersections == 0:
        dx, dy = rng.choice(directions)
        add_road((0, 0, 0), (dx * spacing, dy * spacing, 0), "这是一条独立的直路，沿途没有岔口。")

    # Grow into adjacent cells so every new junction is reachable from the first.
    junctions = {}
    branch_axes = {}
    frontier = [(0, 0)]
    discovered = {(0, 0)}
    for _ in range(intersections):
        index = rng.randrange(len(frontier))
        frontier[index], frontier[-1] = frontier[-1], frontier[index]
        x, y = frontier.pop()
        junctions[x, y] = (x * spacing, y * spacing, 0)
        for dx, dy in directions:
            neighbor = (x + dx, y + dy)
            if neighbor not in discovered:
                frontier.append(neighbor)
                discovered.add(neighbor)

    for (x, y), center in junctions.items():
        open_directions = []
        for dx, dy in directions:
            neighbor = (x + dx, y + dy)
            if neighbor not in junctions:
                open_directions.append((dx, dy))
            elif dx > 0 or dy > 0:  # Emit each shared segment once.
                add_road(center, junctions[neighbor], "这段街道连接着两个路口，从两端都可以转入其他街道。")

        # A T-junction needs three arms, a crossroads four. Short outer arms
        # end inside their own cell so they cannot create extra junctions.
        degree = 4 - len(open_directions)
        target_degree = rng.randint(max(3, degree), 4)
        outer_arms = rng.sample(open_directions, target_degree - degree)
        # Both X arms present: X runs through. Otherwise Y runs through the T.
        missing_x_arm = any(dx and (dx, dy) not in outer_arms for dx, dy in open_directions)
        branch_axes[center] = 0 if missing_x_arm else 1
        for dx, dy in outer_arms:
            length = rng.uniform(spacing / 4, spacing / 2)
            end = (center[0] + dx * length, center[1] + dy * length, 0)
            add_road(center, end, "这条短支路从路口伸出，走到尽头后需要原路返回。")
    if road_surfaces is not None:
        for road in roads:
            axis = 0 if road.start[0] != road.end[0] else 1
            half_width = road_width / 2 if road.end[axis] > road.start[axis] else -road_width / 2
            start = list(map(float, road.start))
            end = list(map(float, road.end))
            if branch_axes.get(road.start) == axis:
                start[axis] += half_width
            if branch_axes.get(road.end) == axis:
                end[axis] -= half_width
            road_surfaces.append(RoadSurface(road.id, tuple(start), tuple(end), road.width))
    return roads

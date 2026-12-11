"""Shared grid pathfinding helpers: BFS, paths, frontiers, distance fields."""

from collections import deque

from src.schemas import Coordinate

FACING_BY_STEP: dict[tuple[int, int], str] = {
    (0, -1): "up",
    (0, 1): "down",
    (-1, 0): "left",
    (1, 0): "right",
}
_SCAN_RADIUS = 10


def neighbors(cell: Coordinate) -> tuple[Coordinate, ...]:
    return (
        Coordinate(cell.x, cell.y - 1),
        Coordinate(cell.x, cell.y + 1),
        Coordinate(cell.x - 1, cell.y),
        Coordinate(cell.x + 1, cell.y),
    )


def bfs(
    start: Coordinate, passable: frozenset[Coordinate] | set[Coordinate]
) -> tuple[dict[Coordinate, int], dict[Coordinate, Coordinate]]:
    dist = {start: 0}
    parent: dict[Coordinate, Coordinate] = {}
    queue = deque([start])
    while queue:
        cell = queue.popleft()
        for nxt in neighbors(cell):
            if nxt in passable and nxt not in dist:
                dist[nxt] = dist[cell] + 1
                parent[nxt] = cell
                queue.append(nxt)
    return dist, parent


def multi_source_dist(
    sources: set[Coordinate], passable: frozenset[Coordinate] | set[Coordinate]
) -> dict[Coordinate, int]:
    """Path distance from every known cell to the nearest source mouse."""
    dist = {source: 0 for source in sources}
    queue = deque(sources)
    while queue:
        cell = queue.popleft()
        for nxt in neighbors(cell):
            if nxt in passable and nxt not in dist:
                dist[nxt] = dist[cell] + 1
                queue.append(nxt)
    return dist


def path_to(
    parent: dict[Coordinate, Coordinate], start: Coordinate, target: Coordinate
) -> tuple[Coordinate, ...]:
    path: list[Coordinate] = []
    cell = target
    while cell != start:
        path.append(cell)
        cell = parent[cell]
    path.reverse()
    return tuple(path)


def frontier_anchors(
    known: frozenset[Coordinate], walls: frozenset[Coordinate]
) -> dict[Coordinate, list[Coordinate]]:
    """Unknown cells at the explored boundary, mapped to their known neighbors."""
    anchors: dict[Coordinate, list[Coordinate]] = {}
    for cell in known:
        for nxt in neighbors(cell):
            if nxt not in known and nxt not in walls:
                anchors.setdefault(nxt, []).append(cell)
    return anchors


def scan_facing(
    position: Coordinate,
    facing: str | None,
    known: frozenset[Coordinate],
    walls: frozenset[Coordinate],
) -> str | None:
    """No reachable frontier: turn toward the most unknown cells to reveal more."""
    x, y = position.x, position.y
    counts: dict[str, int] = {}
    for (dx, dy), direction in FACING_BY_STEP.items():
        count = 0
        for ox in range(-_SCAN_RADIUS, _SCAN_RADIUS + 1):
            for oy in range(-_SCAN_RADIUS, _SCAN_RADIUS + 1):
                if ox * dx + oy * dy < 0:
                    continue
                cell = Coordinate(x + ox, y + oy)
                if cell != position and cell not in known and cell not in walls:
                    count += 1
        counts[direction] = count
    best = max(counts, key=lambda f: counts[f])
    if counts[best] == 0 or best == facing:
        return None
    if counts.get(facing or "", 0) == counts[best]:
        return None
    return best
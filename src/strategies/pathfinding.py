"""Shared grid pathfinding helpers: BFS, paths, frontiers, distance fields."""

from collections import deque

from src.schemas import Coordinate

FACING_BY_STEP: dict[tuple[int, int], str] = {
    (0, -1): "up",
    (0, 1): "down",
    (-1, 0): "left",
    (1, 0): "right",
}
SCAN_RADIUS = 10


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


def bfs_corridor_transit(
    start: Coordinate,
    passable: frozenset[Coordinate] | set[Coordinate],
    corridor: frozenset[Coordinate] | set[Coordinate],
    swept: frozenset[Coordinate] | set[Coordinate],
    corridor_passable: frozenset[Coordinate] | set[Coordinate],
) -> tuple[dict[Coordinate, int], dict[Coordinate, Coordinate]]:
    """BFS with perpendicular transit across ball corridors (R64).

    `passable` excludes corridor cells; `start` must be outside the corridor.
    A corridor cell is entered only from a non-corridor neighbor (perpendicular
    to the line), only if it is in `corridor_passable` and not `swept`, and is
    exited only straight ahead (2c - parent[c]) into `passable` — so a path
    never contains two consecutive corridor cells. Corridor cells get dist /
    parent like any cell, so they work as targets (evacuation finish) and
    `path_to` reconstructs paths through them unchanged.
    """
    dist = {start: 0}
    parent: dict[Coordinate, Coordinate] = {}
    queue = deque([start])
    while queue:
        cell = queue.popleft()
        if cell in corridor:
            prev = parent[cell]
            nxt = Coordinate(2 * cell.x - prev.x, 2 * cell.y - prev.y)
            if nxt in passable and nxt not in dist:
                dist[nxt] = dist[cell] + 1
                parent[nxt] = cell
                queue.append(nxt)
            continue
        for nxt in neighbors(cell):
            if nxt in dist:
                continue
            if nxt in passable or (nxt in corridor_passable and nxt not in swept):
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


def scan_cells(
    position: Coordinate,
    known: frozenset[Coordinate],
    walls: frozenset[Coordinate],
) -> dict[str, set[Coordinate]]:
    """Unknown cells in each direction's half-plane (radius SCAN_RADIUS)."""
    x, y = position.x, position.y
    cells: dict[str, set[Coordinate]] = {d: set() for d in FACING_BY_STEP.values()}
    for ox in range(-SCAN_RADIUS, SCAN_RADIUS + 1):
        for oy in range(-SCAN_RADIUS, SCAN_RADIUS + 1):
            cell = Coordinate(x + ox, y + oy)
            if cell == position or cell in known or cell in walls:
                continue
            for (dx, dy), direction in FACING_BY_STEP.items():
                if ox * dx + oy * dy >= 0:
                    cells[direction].add(cell)
    return cells


def scan_counts(
    position: Coordinate,
    known: frozenset[Coordinate],
    walls: frozenset[Coordinate],
) -> dict[str, int]:
    return {d: len(cells) for d, cells in scan_cells(position, known, walls).items()}


def scan_facing(
    position: Coordinate,
    facing: str | None,
    known: frozenset[Coordinate],
    walls: frozenset[Coordinate],
) -> str | None:
    """No reachable frontier: turn toward the most unknown cells to reveal more."""
    counts = scan_counts(position, known, walls)
    best = max(counts, key=lambda f: counts[f])
    if counts[best] == 0 or best == facing:
        return None
    if counts.get(facing or "", 0) == counts[best]:
        return None
    return best
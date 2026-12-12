"""Rolling-ball sweep and stationary trap cycle (spec §8: reactivates at N+6)."""

from src.schemas import Coordinate

_BALL_SPEED = 6
_STEP_BY_FACING: dict[str, tuple[int, int]] = {
    "up": (0, -1),
    "down": (0, 1),
    "left": (-1, 0),
    "right": (1, 0),
}


def _blocked(cell: Coordinate, walls: frozenset[Coordinate] | set[Coordinate],
             size: tuple[int, int] | None) -> bool:
    if cell in walls:
        return True
    if size is None:
        return False
    return not (0 <= cell.x < size[0] and 0 <= cell.y < size[1])


def ball_swept_cells(
    position: Coordinate,
    facing: str,
    walls: frozenset[Coordinate] | set[Coordinate],
    known: frozenset[Coordinate] | set[Coordinate],
    size: tuple[int, int] | None,
) -> set[Coordinate]:
    """Cells a ball covers this turn: 6 steps with bounces off known walls/borders.

    Unknown cells ahead may hide a wall, so the ball could bounce back behind its
    start; conservatively extend the sweep up to 6 cells backward as well.
    """
    step = _STEP_BY_FACING.get(facing)
    if step is None:
        return {position}
    swept = {position}
    dx, dy = step
    cur = position
    unknown_ahead = False
    for _ in range(_BALL_SPEED):
        nxt = Coordinate(cur.x + dx, cur.y + dy)
        if _blocked(nxt, walls, size):
            dx, dy = -dx, -dy
            nxt = Coordinate(cur.x + dx, cur.y + dy)
            if _blocked(nxt, walls, size):
                break
        if nxt not in known and nxt not in walls:
            unknown_ahead = True
        swept.add(nxt)
        cur = nxt
    if unknown_ahead:
        bx, by = -step[0], -step[1]
        cur = position
        for _ in range(_BALL_SPEED):
            nxt = Coordinate(cur.x + bx, cur.y + by)
            if _blocked(nxt, walls, size):
                break
            swept.add(nxt)
            cur = nxt
    return swept


def reactivation_turn(fired_turn: int) -> int:
    return fired_turn + 6


def _ray_steps(position: Coordinate, sx: int, sy: int,
               known: frozenset[Coordinate] | set[Coordinate]) -> int:
    """Steps to the farthest known cell along the ray (size unknown, R62)."""
    if sx:
        coords = [c.x for c in known if c.y == position.y]
        if not coords:
            return 0
        target = max(coords) if sx > 0 else min(coords)
        return max(0, (target - position.x) * sx)
    coords = [c.y for c in known if c.x == position.x]
    if not coords:
        return 0
    target = max(coords) if sy > 0 else min(coords)
    return max(0, (target - position.y) * sy)


def _corridor_ray(
    position: Coordinate,
    sx: int,
    sy: int,
    walls: frozenset[Coordinate] | set[Coordinate],
    known: frozenset[Coordinate] | set[Coordinate],
    size: tuple[int, int] | None,
) -> set[Coordinate]:
    cells: set[Coordinate] = set()
    cur = position
    limit = None if size is not None else _ray_steps(position, sx, sy, known)
    steps = 0
    while limit is None or steps < limit:
        nxt = Coordinate(cur.x + sx, cur.y + sy)
        if nxt in walls:
            break
        if size is not None and not (0 <= nxt.x < size[0] and 0 <= nxt.y < size[1]):
            break
        cells.add(nxt)
        cur = nxt
        steps += 1
    return cells


def ball_corridor(
    position: Coordinate,
    facing: str,
    walls: frozenset[Coordinate] | set[Coordinate],
    known: frozenset[Coordinate] | set[Coordinate],
    size: tuple[int, int] | None,
) -> frozenset[Coordinate]:
    """Trajectory corridor (R62): both directions along the axis, through known
    and unknown cells, up to known walls or map borders. Without size the ray
    ends at the farthest known cell of the axis line in that direction.
    Unknown facing: only the ball's cell.
    """
    step = _STEP_BY_FACING.get(facing)
    if step is None:
        return frozenset({position})
    dx, dy = step
    cells = {position}
    cells |= _corridor_ray(position, dx, dy, walls, known, size)
    cells |= _corridor_ray(position, -dx, -dy, walls, known, size)
    return frozenset(cells)


def corridor_fully_known(
    position: Coordinate,
    facing: str,
    walls: frozenset[Coordinate] | set[Coordinate],
    known: frozenset[Coordinate] | set[Coordinate],
    size: tuple[int, int] | None,
) -> bool:
    """R64 gate: every corridor cell is known AND both ends are bounded by a
    known wall or the map border. Without size an end without a known wall is
    not bounded (the ball could roll on). Unknown facing: no axis, no prediction.
    """
    step = _STEP_BY_FACING.get(facing)
    if step is None:
        return False
    corridor = ball_corridor(position, facing, walls, known, size)
    if not corridor.issubset(known):
        return False
    dx, dy = step
    for sx, sy in ((dx, dy), (-dx, -dy)):
        end = max(corridor, key=lambda c: c.x * sx + c.y * sy)
        nxt = Coordinate(end.x + sx, end.y + sy)
        if nxt in walls:
            continue
        if size is not None and not (0 <= nxt.x < size[0] and 0 <= nxt.y < size[1]):
            continue
        return False
    return True


def predict_ball_position(
    position: Coordinate,
    facing: str,
    steps: int,
    walls: frozenset[Coordinate] | set[Coordinate],
    size: tuple[int, int] | None,
) -> Coordinate:
    """Simulate `steps` one-cell moves with bounces (R64). Call only on a fully
    known corridor: a bounce off an unknown wall is unpredictable. Unknown
    facing or non-positive steps: position unchanged.
    """
    step = _STEP_BY_FACING.get(facing)
    if step is None or steps <= 0:
        return position
    dx, dy = step
    cur = position
    for _ in range(steps):
        nxt = Coordinate(cur.x + dx, cur.y + dy)
        if _blocked(nxt, walls, size):
            dx, dy = -dx, -dy
            nxt = Coordinate(cur.x + dx, cur.y + dy)
            if _blocked(nxt, walls, size):
                break
        cur = nxt
    return cur


def is_active(fired_turn: int, turn: int) -> bool:
    """A trap fired at N is live again from the start of N+6."""
    return turn >= reactivation_turn(fired_turn)


def is_dormant(fired_turn: int, turn: int) -> bool:
    """Disabled for the rest of turn N and five full turns after it."""
    return fired_turn <= turn < reactivation_turn(fired_turn)


def can_stop(fired_turn: int, turn: int) -> bool:
    """Safe to end the turn on the trap only if it stays dormant next turn."""
    return turn + 1 < reactivation_turn(fired_turn)
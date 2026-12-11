"""Rolling-ball sweep and stationary trap cycle (spec §8: reactivates at N+6)."""

from src.schemas import Coordinate

_BALL_SPEED = 4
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
    """Cells a ball covers this turn: 4 steps with bounces off known walls/borders.

    Unknown cells ahead may hide a wall, so the ball could bounce back behind its
    start; conservatively extend the sweep up to 4 cells backward as well.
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


def is_active(fired_turn: int, turn: int) -> bool:
    """A trap fired at N is live again from the start of N+6."""
    return turn >= reactivation_turn(fired_turn)


def is_dormant(fired_turn: int, turn: int) -> bool:
    """Disabled for the rest of turn N and five full turns after it."""
    return fired_turn <= turn < reactivation_turn(fired_turn)


def can_stop(fired_turn: int, turn: int) -> bool:
    """Safe to end the turn on the trap only if it stays dormant next turn."""
    return turn + 1 < reactivation_turn(fired_turn)
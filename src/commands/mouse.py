"""Per-mouse commands for POST /api/move."""

from dataclasses import dataclass
from typing import Any

from src.schemas import Coordinate

_FACINGS = {"up", "down", "left", "right"}


def validate_path(start: Coordinate, path: tuple[Coordinate, ...], speed: int) -> None:
    """Reject a path the server would refuse wholesale: gaps, diagonals, overlength."""
    if not path:
        raise ValueError("path must contain at least one step")
    if len(path) > speed:
        raise ValueError(f"path of {len(path)} steps exceeds speed {speed}")
    previous = start
    for cell in path:
        if abs(cell.x - previous.x) + abs(cell.y - previous.y) != 1:
            raise ValueError(f"step {previous} -> {cell} is not side-adjacent")
        previous = cell


def validate_dash(
    start: Coordinate, path: tuple[Coordinate, ...], facing: str | None, dash_range: int
) -> None:
    """Dash path ends on the target cell; the head keeps its facing during a dash,
    so the last step must run along it. Range counts steps before the target cell.
    The caller checks that path[-1] is the target's start-of-turn position."""
    if not path:
        raise ValueError("dash path must contain at least the target cell")
    if facing not in _FACINGS:
        raise ValueError(f"dash requires a known facing, got {facing!r}")
    if len(path) - 1 > dash_range:
        raise ValueError(
            f"dash of {len(path) - 1} steps exceeds range {dash_range}"
        )
    previous = start
    for cell in path:
        if abs(cell.x - previous.x) + abs(cell.y - previous.y) != 1:
            raise ValueError(f"step {previous} -> {cell} is not side-adjacent")
        previous = cell
    last_step = (path[-1].x - path[-2].x, path[-1].y - path[-2].y) if len(path) > 1 else (
        path[-1].x - start.x, path[-1].y - start.y
    )
    if _FACING_BY_STEP[last_step] != facing:
        raise ValueError(f"last dash step {last_step} does not match facing {facing!r}")


_FACING_BY_STEP: dict[tuple[int, int], str] = {
    (0, -1): "up",
    (0, 1): "down",
    (-1, 0): "left",
    (1, 0): "right",
}


@dataclass(frozen=True)
class MouseCommand:
    """One action per mouse: move, turn, heal or dash; no fields means wait."""

    mouse_id: str
    path: tuple[Coordinate, ...] = ()
    facing: str | None = None
    heal: int | None = None
    target: str | None = None
    boost: bool = False

    def __post_init__(self) -> None:
        if self.path and self.facing is not None:
            raise ValueError("path and facing are mutually exclusive")
        if self.facing is not None and self.facing not in _FACINGS:
            raise ValueError(f"unknown facing {self.facing!r}")
        if self.heal is not None:
            if self.heal < 1:
                raise ValueError("heal must request at least one cheese piece")
            if self.path or self.facing is not None or self.target is not None:
                raise ValueError("heal is mutually exclusive with path, facing and target")
        if self.target is not None and not self.path:
            raise ValueError("dash target requires a path ending on the target cell")
        if self.boost and self.target is None:
            raise ValueError("boost requires a dash target")

    def to_payload(self) -> dict[str, Any]:
        payload: dict[str, Any] = {"id": self.mouse_id}
        if self.path:
            payload["path"] = [list(cell.as_pair()) for cell in self.path]
        if self.facing is not None:
            payload["facing"] = self.facing
        if self.heal is not None:
            payload["heal"] = self.heal
        if self.target is not None:
            payload["target"] = self.target
            if self.boost:
                payload["boost"] = True
        return payload
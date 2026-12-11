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


@dataclass(frozen=True)
class MouseCommand:
    """One action per mouse: move along path, or turn in place; no fields means wait."""

    mouse_id: str
    path: tuple[Coordinate, ...] = ()
    facing: str | None = None

    def __post_init__(self) -> None:
        if self.path and self.facing is not None:
            raise ValueError("path and facing are mutually exclusive")
        if self.facing is not None and self.facing not in _FACINGS:
            raise ValueError(f"unknown facing {self.facing!r}")

    def to_payload(self) -> dict[str, Any]:
        payload: dict[str, Any] = {"id": self.mouse_id}
        if self.path:
            payload["path"] = [list(cell.as_pair()) for cell in self.path]
        if self.facing is not None:
            payload["facing"] = self.facing
        return payload
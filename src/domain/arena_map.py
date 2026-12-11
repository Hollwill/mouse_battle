"""Remember explored terrain and publish the current map snapshot."""

import json
from pathlib import Path
from tempfile import NamedTemporaryFile

from src.schemas import ArenaResponse, Coordinate


class ArenaMap:
    def __init__(self) -> None:
        self._round_id: str | None = None
        self._cells: set[Coordinate] = set()
        self._walls: set[Coordinate] = set()

    @property
    def cells(self) -> frozenset[Coordinate]:
        return frozenset(self._cells)

    @property
    def walls(self) -> frozenset[Coordinate]:
        return frozenset(self._walls)

    def update(self, arena: ArenaResponse) -> dict:
        if arena.round_id != self._round_id:
            self._round_id = arena.round_id
            self._cells.clear()
            self._walls.clear()

        visible_cells = set(arena.cells)
        visible_walls = set(arena.walls)
        observed_cells = (
            visible_cells
            | {mouse.position for mouse in arena.mice}
            | {move.position for move in arena.moves}
        )
        self._walls.difference_update(observed_cells)
        self._walls.update(visible_walls)
        self._cells.update(observed_cells)
        self._cells.difference_update(visible_walls)

        terrain = self._cells | self._walls
        width = height = 0
        if terrain:
            xs, ys = zip(*terrain)
            width = max(xs) - min(xs) + 1
            height = max(ys) - min(ys) + 1

        snapshot = arena.model_dump(mode="json", by_alias=True, exclude_unset=True)
        snapshot.update(
            width=width,
            height=height,
            cells=[list(point) for point in sorted(self._cells)],
            walls=[list(point) for point in sorted(self._walls)],
            visibleCells=[list(point) for point in sorted(visible_cells)],
            visibleWalls=[list(point) for point in sorted(visible_walls)],
        )
        return snapshot


def write_map_snapshot(path: Path, snapshot: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = NamedTemporaryFile(
        mode="w", encoding="utf-8", dir=path.parent, delete=False
    )
    temporary_path = Path(temporary.name)
    try:
        with temporary:
            json.dump(snapshot, temporary, ensure_ascii=False)
        temporary_path.replace(path)
    finally:
        temporary_path.unlink(missing_ok=True)

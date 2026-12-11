"""Remember explored terrain and last sightings for the current round."""

import json
from pathlib import Path
from tempfile import NamedTemporaryFile

from src.schemas import ArenaResponse, Coordinate

TRACKED_FIELDS = ("enemy", "coins", "cheese", "boots", "belts", "armors", "caps", "bags", "traps")


class ArenaMap:
    def __init__(self) -> None:
        self._round_id: str | None = None
        self._cells: set[Coordinate] = set()
        self._walls: set[Coordinate] = set()
        self._sightings: dict[str, dict[str | int | Coordinate, dict]] = {
            field: {} for field in TRACKED_FIELDS
        }

    @property
    def cells(self) -> frozenset[Coordinate]:
        return frozenset(self._cells)

    @property
    def walls(self) -> frozenset[Coordinate]:
        return frozenset(self._walls)

    def update(self, arena: ArenaResponse) -> dict:
        self._reset_for_round(arena.round_id)
        visible_cells = set(arena.cells)
        visible_walls = set(arena.walls)
        observed_cells = (
            visible_cells
            | {mouse.position for mouse in arena.mice}
            | {move.position for move in arena.moves}
        )
        self._update_terrain(observed_cells, visible_walls)

        snapshot = arena.model_dump(mode="json", by_alias=True, exclude_unset=True)
        remembered = self._update_sightings(
            snapshot, observed_cells | visible_walls, arena.turn_no
        )
        snapshot.update(
            self._terrain_snapshot(visible_cells, visible_walls),
            remembered=remembered,
        )
        return snapshot

    def _reset_for_round(self, round_id: str) -> None:
        if round_id == self._round_id:
            return
        self._round_id = round_id
        self._cells.clear()
        self._walls.clear()
        for sightings in self._sightings.values():
            sightings.clear()

    def _update_terrain(
        self, observed_cells: set[Coordinate], visible_walls: set[Coordinate]
    ) -> None:
        self._walls.difference_update(observed_cells)
        self._walls.update(visible_walls)
        self._cells.update(observed_cells)
        self._cells.difference_update(visible_walls)

    def _update_sightings(
        self, snapshot: dict, visible_positions: set[Coordinate], turn_no: int
    ) -> dict[str, list[dict]]:
        remembered = {}
        for field, sightings in self._sightings.items():
            for key, sighting in list(sightings.items()):
                if Coordinate(*sighting["position"]) in visible_positions:
                    del sightings[key]

            current = set()
            for entity in snapshot.get(field, []):
                position = self._entity_position(entity)
                if position is None:
                    continue
                entity_id = entity.get("id") if isinstance(entity, dict) else None
                key = entity_id if isinstance(entity_id, (str, int)) else Coordinate(*position)
                current.add(key)
                sightings[key] = {
                    "position": position,
                    "lastSeenTurn": turn_no,
                    "entity": entity,
                }

            if hidden := [sighting for key, sighting in sightings.items() if key not in current]:
                remembered[field] = hidden
        return remembered

    @staticmethod
    def _entity_position(entity: object) -> list[int] | None:
        if isinstance(entity, dict):
            position = entity.get("position")
        elif isinstance(entity, list):
            position = entity[:2]
        else:
            return None
        if (
            isinstance(position, list)
            and len(position) == 2
            and all(isinstance(value, int) for value in position)
        ):
            return position
        return None

    def _terrain_snapshot(
        self, visible_cells: set[Coordinate], visible_walls: set[Coordinate]
    ) -> dict:
        terrain = self._cells | self._walls
        width = height = 0
        if terrain:
            xs, ys = zip(*(point.as_pair() for point in terrain))
            width = max(xs) - min(xs) + 1
            height = max(ys) - min(ys) + 1

        return dict(
            width=width,
            height=height,
            cells=[list(point.as_pair()) for point in sorted(self._cells)],
            walls=[list(point.as_pair()) for point in sorted(self._walls)],
            visibleCells=[list(point.as_pair()) for point in sorted(visible_cells)],
            visibleWalls=[list(point.as_pair()) for point in sorted(visible_walls)],
        )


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

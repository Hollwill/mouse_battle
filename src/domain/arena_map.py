"""Remember explored terrain, traps and last sightings for the current round."""

import json
import re
from dataclasses import dataclass
from pathlib import Path
from tempfile import NamedTemporaryFile
from types import MappingProxyType
from typing import Mapping

from src.domain.traps import ball_swept_cells
from src.schemas import ArenaResponse, Coordinate, LogEntry

TRACKED_FIELDS = ("enemy", "coins", "cheese", "boots", "belts", "armors", "caps", "bags", "traps")
_LOG_COORDINATE = re.compile(r"\[(\d+)\s+(\d+)\]")


@dataclass(frozen=True)
class Sighting:
    position: Coordinate
    last_seen_turn: int
    entity: dict | list


class ArenaMap:
    def __init__(self) -> None:
        self._round_id: str | None = None
        self._cells: set[Coordinate] = set()
        self._walls: set[Coordinate] = set()
        self._sightings: dict[str, dict[str | int | Coordinate, Sighting]] = {
            field: {} for field in TRACKED_FIELDS
        }
        self._traps: dict[Coordinate, int] = {}
        self._evacuation: set[Coordinate] = set()
        self._size: tuple[int, int] | None = None
        self._last_log_time: str | None = None

    @property
    def cells(self) -> frozenset[Coordinate]:
        return frozenset(self._cells)

    @property
    def walls(self) -> frozenset[Coordinate]:
        return frozenset(self._walls)

    @property
    def trap_memory(self) -> Mapping[Coordinate, int]:
        """Known stationary traps: cell -> turn it fired (reactivates at N+6)."""
        return MappingProxyType(self._traps)

    @property
    def evacuation_cells(self) -> frozenset[Coordinate]:
        return frozenset(self._evacuation)

    @property
    def exit_center(self) -> Coordinate | None:
        if self._size is None:
            return None
        return Coordinate(self._size[0] // 2, self._size[1] // 2)

    def sightings(self, field: str) -> Mapping[str | int | Coordinate, Sighting]:
        return MappingProxyType(self._sightings[field])

    def update(
        self,
        arena: ArenaResponse,
        last_paths: Mapping[str, tuple[Coordinate, ...]] = {},
        last_starts: Mapping[str, Coordinate] = {},
    ) -> dict:
        self._reset_for_round(arena.round_id)
        if arena.size is not None:
            self._size = arena.size
        visible_cells = set(arena.cells)
        visible_walls = set(arena.walls)
        observed_cells = (
            visible_cells
            | {mouse.position for mouse in arena.mice}
            | {move.position for move in arena.moves}
        )
        self._update_terrain(observed_cells, visible_walls)
        self._evacuation.update(arena.evacuation_cells)
        self._record_trap_moves(arena, last_paths, last_starts)

        snapshot = arena.model_dump(mode="json", by_alias=True, exclude_unset=True)
        remembered = self._update_sightings(
            snapshot, observed_cells | visible_walls, arena.turn_no
        )
        snapshot.update(
            self._terrain_snapshot(visible_cells, visible_walls),
            remembered=remembered,
        )
        return snapshot

    def absorb_logs(self, entries: list[LogEntry], event_turn: int) -> None:
        """Record trap fires from team logs; covers mice that waited (no moves[])."""
        for entry in entries:
            if self._last_log_time is not None and entry.time <= self._last_log_time:
                continue
            self._last_log_time = entry.time
            message = entry.message.lower()
            if "ball" in message or not any(
                word in message for word in ("hatch", "teleport", "trap")
            ):
                continue
            match = _LOG_COORDINATE.search(entry.message)
            if match is None:
                continue
            cell = Coordinate(int(match.group(1)), int(match.group(2)))
            if self._traps.get(cell, -1) < event_turn:
                self._traps[cell] = event_turn

    def _record_trap_moves(
        self,
        arena: ArenaResponse,
        last_paths: Mapping[str, tuple[Coordinate, ...]],
        last_starts: Mapping[str, Coordinate],
    ) -> None:
        event_turn = arena.turn_no - 1
        ball_swept: set[Coordinate] = set()
        for trap in arena.traps:
            ball_swept |= ball_swept_cells(
                trap.position, trap.facing or "", self._walls, self._cells, self._size
            )
        for move in arena.moves:
            if move.reason not in ("trap", "teleport"):
                continue
            path = last_paths.get(move.mouse_id)
            entrance: Coordinate | None = None
            if path and 0 < move.steps <= len(path):
                entrance = path[move.steps - 1]
            elif move.steps == 0:
                entrance = last_starts.get(move.mouse_id)
            if entrance is None and move.reason == "trap":
                # Люк не перемещает мышь; без данных о пути клетка остановки — она же.
                entrance = move.position
            if entrance is None or entrance in ball_swept:
                continue
            self._traps[entrance] = event_turn

    def _reset_for_round(self, round_id: str) -> None:
        if round_id == self._round_id:
            return
        self._round_id = round_id
        self._cells.clear()
        self._walls.clear()
        for sightings in self._sightings.values():
            sightings.clear()
        self._traps.clear()
        self._evacuation.clear()
        self._size = None
        self._last_log_time = None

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
                if sighting.position in visible_positions:
                    del sightings[key]

            current = set()
            for entity in snapshot.get(field, []):
                position = self._entity_position(entity)
                if position is None:
                    continue
                entity_id = entity.get("id") if isinstance(entity, dict) else None
                key = entity_id if isinstance(entity_id, (str, int)) else Coordinate(*position)
                current.add(key)
                sightings[key] = Sighting(
                    position=Coordinate(*position),
                    last_seen_turn=turn_no,
                    entity=entity,
                )

            if hidden := [sighting for key, sighting in sightings.items() if key not in current]:
                remembered[field] = [
                    {
                        "position": list(sighting.position.as_pair()),
                        "lastSeenTurn": sighting.last_seen_turn,
                        "entity": sighting.entity,
                    }
                    for sighting in hidden
                ]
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

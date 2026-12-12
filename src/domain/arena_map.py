"""Remember explored terrain, traps and last sightings for the current round."""

import json
import re
from collections import deque
from dataclasses import dataclass
from pathlib import Path
from tempfile import NamedTemporaryFile
from types import MappingProxyType
from typing import Mapping

from src.domain.traps import (
    _BALL_SPEED,
    ball_corridor,
    ball_swept_cells,
    corridor_fully_known,
    predict_ball_position,
)
from src.schemas import ArenaResponse, Coordinate, LogEntry, VisibleTrap

TRACKED_FIELDS = ("enemy", "coins", "cheese", "boots", "belts", "armors", "caps", "bags", "traps")
_LOG_COORDINATE = re.compile(r"\[(\d+)\s+(\d+)\]")
_BALL_AXIS = {"left": "row", "right": "row", "up": "col", "down": "col"}


@dataclass(frozen=True)
class Sighting:
    position: Coordinate
    last_seen_turn: int
    entity: dict | list


@dataclass(frozen=True)
class BallSighting:
    """A ball remembered for the whole round (R61); outlives sighting removal."""

    position: Coordinate
    facing: str | None
    last_seen_turn: int
    crossing_banned: bool = False


class ArenaMap:
    def __init__(self) -> None:
        self._round_id: str | None = None
        self._cells: set[Coordinate] = set()
        self._walls: set[Coordinate] = set()
        self._sightings: dict[str, dict[str | int | Coordinate, Sighting]] = {
            field: {} for field in TRACKED_FIELDS
        }
        self._traps: dict[Coordinate, int] = {}
        self._trap_types: dict[Coordinate, str] = {}
        self._balls: list[BallSighting] = []
        self._teleport_entrances: dict[str, tuple[int, Coordinate]] = {}
        self._mouse_numbers: dict[str, int] = {}
        self._next_number = 1
        self._evacuation: set[Coordinate] = set()
        self._size: tuple[int, int] | None = None
        self._last_log_time: str | None = None
        self._dead_ends: frozenset[Coordinate] = frozenset()

    @property
    def cells(self) -> frozenset[Coordinate]:
        return frozenset(self._cells)

    @property
    def walls(self) -> frozenset[Coordinate]:
        return frozenset(self._walls)

    @property
    def dead_ends(self) -> frozenset[Coordinate]:
        """Dead-end cells of the current terrain (R58); recomputed each update."""
        return self._dead_ends

    @property
    def trap_memory(self) -> Mapping[Coordinate, int]:
        """Known stationary traps: cell -> turn it fired (reactivates at N+6)."""
        return MappingProxyType(self._traps)

    @property
    def ball_memory(self) -> tuple[BallSighting, ...]:
        """Balls remembered this round (R61); survives sighting removal (R21)."""
        return tuple(self._balls)

    @property
    def teleport_entrances(self) -> Mapping[str, tuple[int, Coordinate]]:
        """Teleport entrances from the latest moves: mouse_id -> (fired turn, entrance)."""
        return MappingProxyType(self._teleport_entrances)

    @property
    def mouse_numbers(self) -> Mapping[str, int]:
        """Stable per-round numbers: mouse_id -> number issued at first appearance."""
        return MappingProxyType(self._mouse_numbers)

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
        self._update_balls(arena.traps, arena.turn_no)
        self._evacuation.update(arena.evacuation_cells)
        self._dead_ends = _compute_dead_ends(self._cells, self._walls, self._evacuation)
        self._record_trap_moves(arena, last_paths, last_starts)
        for mouse in arena.mice:
            if mouse.id not in self._mouse_numbers:
                self._mouse_numbers[mouse.id] = self._next_number
                self._next_number += 1

        snapshot = arena.model_dump(mode="json", by_alias=True, exclude_unset=True)
        if arena.mice:
            snapshot["mouseNumbers"] = {
                mouse.id: self._mouse_numbers[mouse.id] for mouse in arena.mice
            }
        remembered = self._update_sightings(
            snapshot, observed_cells | visible_walls, arena.turn_no
        )
        snapshot.update(
            self._terrain_snapshot(visible_cells, visible_walls),
            remembered=remembered,
        )
        if self._dead_ends:
            snapshot["deadEnds"] = [list(c.as_pair()) for c in sorted(self._dead_ends)]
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
                if "hatch" in message:
                    kind = "hatch"
                elif "teleport" in message:
                    kind = "teleport"
                else:
                    kind = "unknown"
                self._trap_types[cell] = kind

    def trap_memory_records(self) -> list[dict]:
        """Stationary trap memory for the snapshot: position, type, fired turn."""
        return [
            {
                "position": list(cell.as_pair()),
                "type": self._trap_types.get(cell, "unknown"),
                "firedTurn": fired,
            }
            for cell, fired in sorted(self._traps.items())
        ]

    def _record_trap_moves(
        self,
        arena: ArenaResponse,
        last_paths: Mapping[str, tuple[Coordinate, ...]],
        last_starts: Mapping[str, Coordinate],
    ) -> None:
        event_turn = arena.turn_no - 1
        self._teleport_entrances.clear()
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
            self._trap_types[entrance] = (
                "teleport" if move.reason == "teleport" else "hatch"
            )
            if move.reason == "teleport":
                self._teleport_entrances[move.mouse_id] = (event_turn, entrance)

    def _update_balls(self, traps: list[VisibleTrap], turn_no: int) -> None:
        """Per-round ball registry (R61): match by position, then by axis corridor.

        A known corridor whose prediction disagrees with the observation bans
        crossing for the rest of the round (a second ball has no server ID).
        """
        for trap in traps:
            if trap.type != "ball":
                continue
            position = trap.position
            facing = trap.facing
            index = next(
                (i for i, b in enumerate(self._balls) if b.position == position),
                None,
            )
            if index is None and facing in _BALL_AXIS:
                for i, record in enumerate(self._balls):
                    if (
                        record.facing not in _BALL_AXIS
                        or _BALL_AXIS[record.facing] != _BALL_AXIS[facing]
                    ):
                        continue
                    corridor = ball_corridor(
                        record.position, record.facing,
                        self._walls, self._cells, self._size,
                    )
                    if position in corridor:
                        index = i
                        break
            if index is None:
                self._balls.append(BallSighting(position, facing, turn_no))
                continue
            old = self._balls[index]
            banned = old.crossing_banned
            if old.facing is not None and corridor_fully_known(
                old.position, old.facing, self._walls, self._cells, self._size
            ):
                predicted = predict_ball_position(
                    old.position, old.facing,
                    _BALL_SPEED * (turn_no - old.last_seen_turn),
                    self._walls, self._size,
                )
                if predicted != position:
                    banned = True
            self._balls[index] = BallSighting(
                position,
                facing if facing is not None else old.facing,
                turn_no,
                banned,
            )

    def _reset_for_round(self, round_id: str) -> None:
        if round_id == self._round_id:
            return
        self._round_id = round_id
        self._cells.clear()
        self._walls.clear()
        for sightings in self._sightings.values():
            sightings.clear()
        self._traps.clear()
        self._trap_types.clear()
        self._balls.clear()
        self._teleport_entrances.clear()
        self._mouse_numbers.clear()
        self._next_number = 1
        self._evacuation.clear()
        self._size = None
        self._last_log_time = None
        self._dead_ends = frozenset()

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


def _side_neighbors(cell: Coordinate) -> tuple[Coordinate, ...]:
    x, y = cell.x, cell.y
    return (
        Coordinate(x + 1, y),
        Coordinate(x - 1, y),
        Coordinate(x, y + 1),
        Coordinate(x, y - 1),
    )


def _biconnected_blocks(
    cells: frozenset[Coordinate], adj: dict[Coordinate, list[Coordinate]]
) -> list[set[Coordinate]]:
    """Biconnected components (blocks) via iterative Tarjan — no recursion.

    Long corridors on maps up to 823x823 exceed Python's recursion limit, so the
    DFS uses an explicit stack of (vertex, neighbor-iterator) frames.
    """
    disc: dict[Coordinate, int] = {}
    low: dict[Coordinate, int] = {}
    parent: dict[Coordinate, Coordinate | None] = {}
    edge_stack: list[tuple[Coordinate, Coordinate]] = []
    blocks: list[set[Coordinate]] = []
    timer = 0
    for root in cells:
        if root in disc:
            continue
        parent[root] = None
        disc[root] = low[root] = timer
        timer += 1
        stack: list[tuple[Coordinate, ...]] = [(root, iter(adj[root]))]
        while stack:
            u, it = stack[-1]
            descended = False
            for v in it:
                if v not in disc:
                    parent[v] = u
                    edge_stack.append((u, v))
                    disc[v] = low[v] = timer
                    timer += 1
                    stack.append((v, iter(adj[v])))
                    descended = True
                    break
                if v != parent[u] and disc[v] < disc[u]:
                    edge_stack.append((u, v))
                    if disc[v] < low[u]:
                        low[u] = disc[v]
            if descended:
                continue
            stack.pop()
            p = parent[u]
            if p is not None:
                if low[u] < low[p]:
                    low[p] = low[u]
                if low[u] >= disc[p]:
                    block: set[Coordinate] = set()
                    while True:
                        e = edge_stack.pop()
                        block.add(e[0])
                        block.add(e[1])
                        if e == (p, u):
                            break
                    blocks.append(block)
    covered: set[Coordinate] = set()
    for block in blocks:
        covered |= block
    for cell in cells:
        if cell not in covered:
            blocks.append({cell})  # изолированная клетка — тривиальный блок
    return blocks


def _compute_dead_ends(
    cells: set[Coordinate] | frozenset[Coordinate],
    walls: set[Coordinate] | frozenset[Coordinate],
    evacuation: set[Coordinate] | frozenset[Coordinate],
) -> frozenset[Coordinate]:
    """Dead-end cells: pendant block-cut-tree blocks without protected cells (R58).

    protected = evacuation ∪ frontier anchors (cells with an unknown side-neighbor).
    A block is pendant when it has ≤1 active articulation point (active = belongs to
    ≥2 unpruned blocks); pruning such blocks covers tree branches, lollipops
    (corridor+cycle) and enclosed regions. Cells on paths to a frontier/exit stay.

    A non-protected cell is also a dead end when its only surviving block is a
    bridge back to a protected cell: the cell is the entrance of a pruned branch,
    not a through-route. This marks the whole branch including its entrance (a
    2-cell pocket, a 1-cell cubby, a nook), which the block-level test alone misses
    because the entrance shares a protected block. Protected cells stay non-dead,
    so a proxy anchor always remains while any frontier/exit is known.
    """
    cells = frozenset(cells)
    if not cells:
        return frozenset()
    protected: set[Coordinate] = set(evacuation)
    adj: dict[Coordinate, list[Coordinate]] = {}
    for cell in cells:
        nbrs: list[Coordinate] = []
        for n in _side_neighbors(cell):
            if n in cells:
                nbrs.append(n)
            elif n not in walls:
                protected.add(cell)  # граница разведки
        adj[cell] = nbrs
    if not protected:
        return cells

    blocks = _biconnected_blocks(cells, adj)
    cell_blocks: dict[Coordinate, list[int]] = {}
    for i, block in enumerate(blocks):
        for c in block:
            cell_blocks.setdefault(c, []).append(i)
    n = len(blocks)
    block_protected = [bool(block & protected) for block in blocks]
    block_aps = [[c for c in block if len(cell_blocks[c]) >= 2] for block in blocks]
    active_count = {c: len(bl) for c, bl in cell_blocks.items()}
    block_active = [sum(1 for c in aps if active_count[c] >= 2) for aps in block_aps]
    pruned = [False] * n
    queue = deque(
        i for i in range(n) if not block_protected[i] and block_active[i] <= 1
    )
    while queue:
        i = queue.popleft()
        if pruned[i] or block_protected[i] or block_active[i] > 1:
            continue
        pruned[i] = True
        for c in block_aps[i]:
            active_count[c] -= 1
            if active_count[c] == 1:  # точка сочленения стала неактивной
                for j in cell_blocks[c]:
                    if j != i and not pruned[j]:
                        block_active[j] -= 1
                        if not block_protected[j] and block_active[j] <= 1:
                            queue.append(j)
    surviving = {
        c: [i for i in bl if not pruned[i]] for c, bl in cell_blocks.items()
    }
    dead: set[Coordinate] = set()
    for c, surv in surviving.items():
        if c in protected:
            continue
        if not surv:
            dead.add(c)  # все блоки клетки отсечены
            continue
        if len(surv) != 1:
            continue  # узел между выжившими блоками — сквозной путь
        block = blocks[surv[0]]
        if len(block) != 2:
            continue  # выживший цикл — не тупиковый вход
        p = next(iter(block - {c}))
        if p in protected:
            # Вход в отсечённую ветку: единственный выживший блок клетки — мост
            # назад к защищённой клетке, а не сквозной путь.
            dead.add(c)
    return frozenset(dead)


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

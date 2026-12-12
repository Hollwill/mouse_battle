"""T35: transit BFS across ball corridors (R64, design «Коридор шара»)."""

from src.schemas import Coordinate
from src.strategies.pathfinding import bfs, bfs_corridor_transit, path_to


def C(x: int, y: int) -> Coordinate:
    return Coordinate(x, y)


def row(y: int, x0: int, x1: int) -> set[Coordinate]:
    return {C(x, y) for x in range(x0, x1 + 1)}


def col(x: int, y0: int, y1: int) -> set[Coordinate]:
    return {C(x, y) for y in range(y0, y1 + 1)}


def _corridor_cells(path: tuple[Coordinate, ...], corridor: set[Coordinate]) -> list[Coordinate]:
    return [c for c in path if c in corridor]


def test_perpendicular_crossing_isolated_corridor_cell():
    corridor = row(2, 0, 8)
    passable = row(1, 0, 8) | row(3, 0, 8) | {C(4, 0), C(4, 4)}
    start, target = C(4, 0), C(4, 4)
    dist, parent = bfs_corridor_transit(start, passable, corridor, frozenset(), corridor)
    path = path_to(parent, start, target)
    assert path == (C(4, 1), C(4, 2), C(4, 3), C(4, 4))
    assert dist[target] == 4
    assert _corridor_cells(path, corridor) == [C(4, 2)]


def test_swept_corridor_cell_not_enterable():
    corridor = row(2, 0, 8)
    passable = {C(4, 0), C(4, 1), C(4, 3), C(4, 4)}
    dist, _ = bfs_corridor_transit(C(4, 0), passable, corridor, {C(4, 2)}, corridor)
    assert C(4, 2) not in dist
    assert C(4, 4) not in dist


def test_exit_only_straight_no_turn_inside_corridor():
    corridor = row(2, 0, 8)
    passable = {C(4, 0), C(4, 1), C(5, 3)}
    dist, parent = bfs_corridor_transit(C(4, 0), passable, corridor, frozenset(), corridor)
    assert C(4, 2) in dist  # entry happened
    assert parent[C(4, 2)] == C(4, 1)
    assert C(5, 2) not in dist  # no along-corridor step
    assert C(3, 2) not in dist
    assert C(4, 3) not in dist  # straight exit not passable -> dead end
    assert C(5, 3) not in dist  # unreachable: turning inside the corridor is impossible


def test_no_consecutive_corridor_cells_invariant():
    corridor = row(2, 0, 8)
    passable = row(1, 0, 8) | row(3, 0, 8) | {C(4, 0), C(4, 4), C(0, 0), C(8, 4)}
    dist, parent = bfs_corridor_transit(C(4, 0), passable, corridor, frozenset(), corridor)
    for cell in dist:
        if cell in corridor:
            assert parent[cell] not in corridor  # entered from outside
        if cell in parent and parent[cell] in corridor:
            assert cell not in corridor  # exited to outside


def test_parallel_adjacent_corridors_block_crossing():
    corridor = row(2, 0, 8) | row(3, 0, 8)
    passable = row(1, 0, 8) | row(4, 0, 8) | {C(4, 0), C(4, 5)}
    dist, _ = bfs_corridor_transit(C(4, 0), passable, corridor, frozenset(), corridor)
    # Straight exit from row y=2 lands in row y=3 (corridor, not passable):
    # crossing two adjacent lines would need consecutive corridor cells (R64 ban).
    assert C(4, 5) not in dist


def test_corridor_passable_gate_per_cell():
    corridor = row(2, 0, 8)
    corridor_passable = corridor - {C(4, 2)}  # e.g. unknown or learned-blocked cell
    narrow = {C(4, 0), C(4, 1), C(4, 3), C(4, 4)}
    dist, _ = bfs_corridor_transit(C(4, 0), narrow, corridor, frozenset(), corridor_passable)
    assert C(4, 2) not in dist
    assert C(4, 4) not in dist
    wider = narrow | {C(3, 1), C(3, 3)}
    dist2, _ = bfs_corridor_transit(C(4, 0), wider, corridor, frozenset(), corridor_passable)
    assert C(3, 2) in dist2  # neighboring corridor cell still crossable
    assert C(4, 4) in dist2  # via the x=3 crossing


def test_corridor_evacuation_cell_reachable_as_target():
    corridor = row(2, 0, 8)
    passable = row(1, 0, 8) | row(3, 0, 8) | {C(4, 0)}
    start, evac_cell = C(4, 0), C(4, 2)
    dist, parent = bfs_corridor_transit(start, passable, corridor, frozenset(), corridor)
    assert dist[evac_cell] == 2
    assert path_to(parent, start, evac_cell) == (C(4, 1), C(4, 2))
    assert parent[evac_cell] not in corridor  # isolated finish (R64 evac exception)


def test_path_to_reconstructs_long_path_with_corridor_cell():
    corridor = row(2, 0, 8)
    passable = row(1, 0, 8) | row(3, 0, 8) | {C(0, 0), C(8, 4)}
    start, target = C(0, 0), C(8, 4)
    dist, parent = bfs_corridor_transit(start, passable, corridor, frozenset(), corridor)
    path = path_to(parent, start, target)
    assert dist[target] == len(path) == 12
    assert path[0] == C(0, 1) and path[-1] == target
    inside = _corridor_cells(path, corridor)
    assert len(inside) == 1
    index = path.index(inside[0])
    assert path[index - 1] not in corridor and path[index + 1] not in corridor


def test_entry_fixes_exit_side_characterization():
    # Completeness limitation (design): a corridor cell is fixed by its first
    # (shortest) entry; the exit is the opposite side. Re-entry from the other
    # side is impossible (dist already set). For a single straight corridor the
    # exit cell is independently reachable, so this limits path choice, not
    # reachability.
    corridor = col(4, 0, 8)
    passable = col(3, 0, 8) | col(5, 0, 8)
    dist, parent = bfs_corridor_transit(C(3, 4), passable, corridor, frozenset(), corridor)
    assert dist[C(4, 4)] == 1
    assert parent[C(4, 4)] == C(3, 4)  # fixed: left -> right
    assert parent[C(5, 4)] == C(4, 4)
    # The right-side neighbor is reached later and cannot re-parent the cell.
    assert C(5, 4) in dist and dist[C(5, 4)] == 2
    # Symmetric: starting from the right fixes the opposite direction.
    dist_r, parent_r = bfs_corridor_transit(C(5, 4), passable, corridor, frozenset(), corridor)
    assert parent_r[C(4, 4)] == C(5, 4)
    assert parent_r[C(3, 4)] == C(4, 4)


def test_empty_corridor_matches_plain_bfs():
    passable = row(1, 0, 4) | row(2, 0, 4) | {C(0, 0)}
    start = C(0, 0)
    dist, parent = bfs_corridor_transit(start, passable, frozenset(), frozenset(), frozenset())
    plain_dist, plain_parent = bfs(start, passable)
    assert dist == plain_dist
    assert parent == plain_parent

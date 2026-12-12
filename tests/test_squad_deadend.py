"""Dead-end avoidance in formation (R59 / правка R35, A41).

Dead ends are computed by ArenaMap.update (T28); these tests check the squad's
pathing reacts to them: proxy source excludes dead ends, mice inside a branch
leave via the gradient, followers skip dead-end trail cells, while loot and the
teleport crossing keep using dead-end cells (exceptions б/в).
"""

from src.domain.arena_map import ArenaMap
from src.schemas import ArenaResponse, Coordinate
from src.strategies import SquadStrategy
from src.strategies.pathfinding import bfs
from src.strategies.squad import _BallContext

_NO_BALLS = _BallContext(frozenset(), frozenset(), frozenset(), frozenset())

# Core corridor y=5 (x 0..10) with unknown cells above/below (frontier anchors);
# a fully walled branch hangs down from (5,5): (5,6),(5,7),(5,8) -> dead end.
_CORE = [(x, 5) for x in range(11)]
_BRANCH = [(5, 6), (5, 7), (5, 8)]
_BRANCH_WALLS = [(4, 6), (6, 6), (4, 7), (6, 7), (4, 8), (6, 8), (5, 9), (5, 4)]
_DEAD = {Coordinate(5, 6), Coordinate(5, 7), Coordinate(5, 8)}

# Core corridor x 0..8; a walled branch (9,5)..(12,5) contains the cell nearest
# the map center (10,5) -> the proxy must skip the dead branch for a core cell.
# The branch entrance (9,5) is a dead end too (R58): the whole pocket is marked.
_PROXY_CORE = [(x, 5) for x in range(9)]
_PROXY_BRANCH = [(9, 5), (10, 5), (11, 5), (12, 5)]
_PROXY_WALLS = [(10, 4), (11, 4), (12, 4), (10, 6), (11, 6), (12, 6), (13, 5), (9, 4), (9, 6)]
_PROXY_DEAD = {Coordinate(9, 5), Coordinate(10, 5), Coordinate(11, 5), Coordinate(12, 5)}

# Fully enclosed 3x3 room: no frontier, no exit -> every cell is a dead end.
_ROOM = [(x, y) for x in range(19, 22) for y in range(19, 22)]
_RING = [(x, y) for x in range(18, 23) for y in range(18, 23)
         if not (19 <= x <= 21 and 19 <= y <= 21)]


def _mouse(mid, x, y, facing="right", speed=5, hp=100, coins=0, cheese=0):
    return {
        "id": mid, "position": [x, y], "facing": facing, "speed": speed, "hp": hp,
        "pocket": {"coins": coins, "cheese": cheese},
        "equipment": {"armor": 0, "belt": 0, "boots": 0, "cap": 0},
    }


def _arena(mice, cells, walls, turn=1, size=(21, 11), evacuation=(), coins=(), moves=()):
    return ArenaResponse.model_validate({
        "roundId": "r1", "turnNo": turn, "nextTurnIn": 1.5, "size": list(size),
        "mice": mice, "cells": [list(c) for c in cells], "walls": [list(w) for w in walls],
        "evacuationCells": [list(c) for c in evacuation],
        "coins": [list(c) for c in coins], "moves": list(moves),
    })


def _squad_at(positions):
    return [_mouse(f"m{i}", x, y) for i, (x, y) in enumerate(positions)]


# --- proxy source excludes dead ends (правка R35) -------------------------

def test_proxy_center_not_from_dead_ends():
    strategy, amap = SquadStrategy(), ArenaMap()
    cells = _PROXY_CORE + _PROXY_BRANCH
    arena = _arena(_squad_at([(9, 5), (8, 5), (7, 5), (6, 5), (5, 5)]),
                   cells, _PROXY_WALLS)
    amap.update(arena)
    assert amap.dead_ends == _PROXY_DEAD
    passable = set(amap.cells)
    positions = {m.position for m in arena.mice}
    # Nearest-to-center cell (10,5) is a dead end: the proxy must be a core cell.
    assert strategy._field_sources(amap, passable, positions) == {Coordinate(8, 5)}


def test_mouse_in_dead_end_exits_via_gradient():
    strategy, amap = SquadStrategy(), ArenaMap()
    cells = _PROXY_CORE + _PROXY_BRANCH
    # Scout deep in the dead-end branch; the rest in the core.
    arena = _arena(_squad_at([(12, 5), (8, 5), (7, 5), (6, 5), (5, 5)]),
                   cells, _PROXY_WALLS)
    amap.update(arena)
    assert amap.dead_ends == _PROXY_DEAD
    cmds = strategy.decide(arena, amap)
    scout = next(c for c in cmds if c.mouse_id == "m0")
    assert scout.path
    # The gradient must lead OUT of the branch (proxy is a core cell), not deeper.
    assert scout.path[-1] not in amap.dead_ends


def test_all_dead_ends_field_source_is_positions():
    strategy, amap = SquadStrategy(), ArenaMap()
    mice = _squad_at([(20, 20), (19, 20), (21, 20), (20, 19), (20, 21)])
    arena = _arena(mice, _ROOM, _RING, size=(41, 41))
    amap.update(arena)
    assert amap.dead_ends == frozenset(Coordinate(*c) for c in _ROOM)
    passable = set(amap.cells)
    positions = {m.position for m in arena.mice}
    # No non-dead-end cell to be a proxy: fall back to the mice positions.
    assert strategy._field_sources(amap, passable, positions) == positions


# --- followers skip dead-end trail cells ----------------------------------

def test_follower_skips_dead_end_trail_targets():
    strategy, amap = SquadStrategy(), ArenaMap()
    arena = _arena(_squad_at([(5, 5), (3, 5), (2, 5), (1, 5), (0, 5)]),
                   _CORE + _BRANCH, _BRANCH_WALLS)
    amap.update(arena)
    strategy.decide(arena, amap)  # assign roles
    assert _DEAD <= amap.dead_ends
    # A trail whose tail lies inside the dead-end branch.
    strategy._planned_trails[0] = [
        Coordinate(5, 5), Coordinate(5, 6), Coordinate(5, 7), Coordinate(5, 8)]
    m1 = next(m for m in arena.mice if m.id == "m1")
    dist, parent = bfs(m1.position, amap.cells)
    path = strategy._plan_follower(
        m1, 5, 2, 0, dist, parent, frozenset(), set(), amap.cells, False, {}, 1,
        {}, Coordinate(5, 5), set(amap.cells), dead_ends=amap.dead_ends, balls=_NO_BALLS,
    )
    assert path and path[-1] not in amap.dead_ends


# --- exceptions: loot and teleport crossing keep using dead ends ----------

def test_loot_in_dead_end_can_be_targeted():
    strategy, amap = SquadStrategy(), ArenaMap()
    arena = _arena(_squad_at([(5, 5), (4, 5), (3, 5), (2, 5), (1, 5)]),
                   _CORE + _BRANCH, _BRANCH_WALLS, coins=[(5, 8)])
    amap.update(arena)
    assert _DEAD <= amap.dead_ends
    cmds = strategy.decide(arena, amap)
    # A carrier detours into the branch for the coins (loot overrides avoidance).
    assert any(c.path and c.path[-1] == Coordinate(5, 8) for c in cmds)


def test_teleport_crossing_uses_dead_end_cells():
    strategy, amap = SquadStrategy(), ArenaMap()
    arena = _arena(_squad_at([(5, 5), (3, 5), (2, 5), (1, 5), (0, 5)]),
                   _CORE + _BRANCH, _BRANCH_WALLS)
    amap.update(arena)
    strategy.decide(arena, amap)
    assert _DEAD <= amap.dead_ends
    # Active crossing plan: the entrance is deep in the dead-end branch.
    strategy._teleport_pending[0] = (Coordinate(5, 8), 0, {"m1", "m2", "m3", "m4"})
    cmds = strategy.decide(arena, amap)
    by_id = {c.mouse_id: c for c in cmds}
    # m1 routes through the dead-end branch to the entrance (R46 priority).
    assert by_id["m1"].path and by_id["m1"].path[-1] == Coordinate(5, 8)


# --- enclosed region: scout scans, followers do not initiate a scan -------

def test_enclosed_room_scout_scans():
    strategy, amap = SquadStrategy(), ArenaMap()
    mice = _squad_at([(20, 20), (19, 20), (21, 20), (20, 19), (20, 21)])
    arena = _arena(mice, _ROOM, _RING, size=(41, 41))
    amap.update(arena)
    assert amap.dead_ends == frozenset(Coordinate(*c) for c in _ROOM)
    cmds = strategy.decide(arena, amap)
    assert strategy._scan_groups == {0}
    assert all(not c.path for c in cmds)  # formation replaced by turns


def test_follower_in_enclosed_pocket_waits_no_scan():
    strategy, amap = SquadStrategy(), ArenaMap()
    # Scout in a core corridor with a frontier; one follower in a separate
    # enclosed dead-end pocket (disconnected). The follower must not start a scan.
    core = [(x, 5) for x in range(11)]
    pocket = [(20, 20), (21, 20)]
    pocket_walls = [(19, 20), (22, 20), (20, 19), (21, 19), (20, 21), (21, 21),
                    (19, 19), (22, 19), (19, 21), (22, 21)]
    mice = [_mouse("m0", 5, 5), _mouse("m1", 20, 20), _mouse("m2", 3, 5),
            _mouse("m3", 2, 5), _mouse("m4", 1, 5)]
    arena = _arena(mice, core + pocket, pocket_walls, size=(41, 41))
    amap.update(arena)
    assert Coordinate(20, 20) in amap.dead_ends
    cmds = strategy.decide(arena, amap)
    by_id = {c.mouse_id: c for c in cmds}
    # The follower in the enclosed pocket waits (no path, no facing command).
    assert "m1" not in by_id or (not by_id["m1"].path and not by_id["m1"].facing)
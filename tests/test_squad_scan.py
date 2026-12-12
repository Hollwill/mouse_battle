"""Group dead-end scan: distinct directions, no facing allies, upper layers keep priority."""

from src.domain.arena_map import ArenaMap
from src.schemas import ArenaResponse, Coordinate
from src.strategies import SquadStrategy

_ROOM = [(x, y) for x in range(19, 22) for y in range(19, 22)]
_RING = [(x, y) for x in range(18, 23) for y in range(18, 23)
         if not (19 <= x <= 21 and 19 <= y <= 21)]
_STEP = {"up": (0, -1), "down": (0, 1), "left": (-1, 0), "right": (1, 0)}


def _mouse(mid, x, y, facing="right", speed=5, hp=100, cheese=0):
    return {
        "id": mid, "position": [x, y], "facing": facing, "speed": speed, "hp": hp,
        "pocket": {"coins": 0, "cheese": cheese},
        "equipment": {"armor": 0, "belt": 0, "boots": 0, "cap": 0},
    }


def _arena(mice, cells, walls, turn=1, coins=(), evacuation=()):
    return ArenaResponse.model_validate({
        "roundId": "r1", "turnNo": turn, "nextTurnIn": 1.5, "size": [41, 41],
        "mice": mice, "cells": [list(c) for c in cells],
        "walls": [list(w) for w in walls], "coins": [list(c) for c in coins],
        "evacuationCells": [list(c) for c in evacuation], "moves": [],
    })


def _room_squad():
    # Scout on the center cell (= pseudo-source, gradient 0); sealed room: no frontier.
    return [_mouse("m0", 20, 20), _mouse("m1", 19, 20), _mouse("m2", 21, 20),
            _mouse("m3", 20, 19), _mouse("m4", 20, 21)]


def _ally_on_ray(pos, facing, others, walls):
    dx, dy = _STEP[facing]
    for i in range(1, 11):
        cell = (pos[0] + dx * i, pos[1] + dy * i)
        if cell in walls:
            return False
        if cell in others:
            return True
    return False


def test_dead_end_triggers_group_scan():
    strategy, amap = SquadStrategy(), ArenaMap()
    arena = _arena(_room_squad(), _ROOM, _RING)
    amap.update(arena)
    cmds = strategy.decide(arena, amap)
    assert strategy._scan_groups == {0}
    assert all(not c.path for c in cmds)  # formation replaced by turns
    by_id = {c.mouse_id: c for c in cmds}
    assert "m0" not in by_id  # allies on all four rays: waits
    facings = [c.facing for c in cmds if c.facing]
    assert len(facings) >= 3
    assert len(set(facings)) == len(facings)  # distinct directions
    positions = {m.id: m.position.as_pair() for m in arena.mice}
    walls = set(_RING)
    for c in cmds:
        if c.facing:
            others = {p for mid, p in positions.items() if mid != c.mouse_id}
            assert not _ally_on_ray(positions[c.mouse_id], c.facing, others, walls)


def test_no_scan_when_frontier_reachable():
    strategy, amap = SquadStrategy(), ArenaMap()
    walls = [w for w in _RING if w != (22, 20)]  # one opening: frontier exists
    arena = _arena(_room_squad(), _ROOM, walls)
    amap.update(arena)
    cmds = strategy.decide(arena, amap)
    assert not strategy._scan_groups
    scout = next(c for c in cmds if c.mouse_id == "m0")
    assert scout.path and scout.path[-1] == Coordinate(22, 20)


def test_forbidden_path_waits_without_scan():
    # Dormant trap reactivates next turn: the only descent step is forbidden,
    # but a frontier exists — the scout waits, the group does not scan.
    strategy, amap = SquadStrategy(), ArenaMap()
    cells = [(x, 5) for x in range(21)]
    walls = [(x, 4) for x in range(21)] + [(x, 6) for x in range(21)]
    mice = [_mouse("m0", 9, 5, speed=1), _mouse("m1", 8, 5), _mouse("m2", 7, 5),
            _mouse("m3", 6, 5), _mouse("m4", 5, 5)]
    trap_move = {
        "mouseId": "m0", "requested": 1, "steps": 1, "completed": False,
        "reason": "trap", "position": [10, 5], "action": "move", "alive": True,
        "facing": "right",
    }
    arena2 = ArenaResponse.model_validate({
        "roundId": "r1", "turnNo": 2, "nextTurnIn": 1.5, "size": [41, 41],
        "mice": mice, "cells": [list(c) for c in cells],
        "walls": [list(w) for w in walls], "evacuationCells": [[20, 5]],
        "moves": [trap_move],
    })
    amap.update(arena2, {"m0": (Coordinate(10, 5),)}, {"m0": Coordinate(9, 5)})
    arena6 = _arena(mice, cells, walls, turn=6, evacuation=((20, 5),))
    amap.update(arena6)
    cmds = strategy.decide(arena6, amap)
    assert not strategy._scan_groups
    assert all(c.mouse_id != "m0" or not c.facing for c in cmds)
    m0 = [c for c in cmds if c.mouse_id == "m0"]
    assert not m0 or not m0[0].path


def test_upper_layers_keep_priority_over_scan():
    strategy, amap = SquadStrategy(), ArenaMap()
    mice = _room_squad()
    mice[2] = _mouse("m2", 21, 20, facing="left")  # banned ray: must turn if assigned
    mice[3] = _mouse("m3", 20, 19, hp=40, cheese=1)  # ADC heals instead of scanning
    mice[4] = _mouse("m4", 20, 21, facing="up")  # banned ray: must turn if assigned
    arena = _arena(mice, _ROOM, _RING, coins=[(19, 19)])
    amap.update(arena)
    cmds = strategy.decide(arena, amap)
    assert strategy._scan_groups == {0}
    by_id = {c.mouse_id: c for c in cmds}
    assert by_id["m3"].heal == 1
    assert by_id["m1"].path and by_id["m1"].path[-1] == Coordinate(19, 19)  # carrier loots
    assert "m0" not in by_id
    assert by_id["m2"].facing and by_id["m4"].facing


def test_six_mice_group_scan():
    strategy, amap = SquadStrategy(), ArenaMap()
    mice = _room_squad() + [_mouse("m5", 19, 19)]  # newcomer carrier joins the group
    arena = _arena(mice, _ROOM, _RING)
    amap.update(arena)
    cmds = strategy.decide(arena, amap)
    assert strategy._scan_groups == {0}
    assert all(not c.path for c in cmds)
    facings = [c.facing for c in cmds if c.facing]
    assert len(facings) >= 3
    positions = {m.id: m.position.as_pair() for m in arena.mice}
    walls = set(_RING)
    for c in cmds:
        if c.facing:
            others = {p for mid, p in positions.items() if mid != c.mouse_id}
            assert not _ally_on_ray(positions[c.mouse_id], c.facing, others, walls)
    first_four = [c.facing for c in cmds if c.facing and c.mouse_id in ("m1", "m2", "m3", "m4")]
    assert len(set(first_four)) == len(first_four)
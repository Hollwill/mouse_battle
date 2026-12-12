"""Squad teleport crossing: followers route through the entrance toward the scout."""

from src.domain.arena_map import ArenaMap
from src.schemas import ArenaResponse, Coordinate
from src.strategies import SquadStrategy

_CORRIDOR = [(x, 5) for x in range(31)]
_LANDING = [(x, 15) for x in range(15, 26)]  # disconnected from the corridor
_ENTRANCE = Coordinate(12, 5)
_LANDING_POS = Coordinate(20, 15)


def _mouse(mid, x, y, facing="right", speed=5):
    return {
        "id": mid, "position": [x, y], "facing": facing, "speed": speed, "hp": 100,
        "pocket": {"coins": 0, "cheese": 0},
        "equipment": {"armor": 0, "belt": 0, "boots": 0, "cap": 0},
    }


def _arena(mice, turn=1, moves=()):
    return ArenaResponse.model_validate({
        "roundId": "r1", "turnNo": turn, "nextTurnIn": 1.5, "size": [41, 21],
        "mice": mice, "cells": [list(c) for c in _CORRIDOR + _LANDING],
        "walls": [], "evacuationCells": [], "moves": list(moves),
    })


def _squad():
    return [_mouse("m0", 9, 5), _mouse("m1", 8, 5), _mouse("m2", 7, 5),
            _mouse("m3", 6, 5), _mouse("m4", 5, 5)]


def _move(mid, steps, position, reason=None):
    return {
        "mouseId": mid, "requested": steps, "steps": steps, "completed": True,
        "position": list(position), "action": "move", "alive": True,
        "facing": "right", "reason": reason,
    }


def _wiring(arena, commands):
    """last_paths/last_starts as main.py passes them to ArenaMap.update."""
    positions = {m.id: m.position for m in arena.mice}
    last_paths = {c.mouse_id: c.path for c in commands if c.path}
    last_starts = {mid: positions[mid] for mid in last_paths}
    return last_paths, last_starts


def _teleport_turn(strategy, amap):
    """Turn 1: scout walks right; turn 2: it teleports at (12,5) to the landing."""
    arena1 = _arena(_squad())
    amap.update(arena1)
    cmds1 = strategy.decide(arena1, amap)
    scout_path = next(c for c in cmds1 if c.mouse_id == "m0").path
    assert _ENTRANCE in scout_path
    steps = scout_path.index(_ENTRANCE) + 1
    # Followers waited; only the scout moved and got teleported.
    mice2 = [_mouse("m0", 20, 15)] + _squad()[1:]
    arena2 = _arena(mice2, turn=2, moves=[_move("m0", steps, (20, 15), "teleport")])
    last_paths, last_starts = _wiring(arena1, cmds1)
    amap.update(arena2, last_paths, last_starts)
    cmds2 = strategy.decide(arena2, amap)
    return arena2, cmds2


def test_pending_created_and_followers_route_to_entrance():
    strategy, amap = SquadStrategy(), ArenaMap()
    _, cmds2 = _teleport_turn(strategy, amap)
    assert strategy._teleport_pending[0] == (_ENTRANCE, 1, {"m1", "m2", "m3", "m4"})
    assert list(strategy._trails[0]) == [_LANDING_POS]  # trail reset
    by_id = {c.mouse_id: c for c in cmds2}
    # m1 reaches the entrance this turn; the rest queue behind (reserved ends).
    assert by_id["m1"].path[-1] == _ENTRANCE
    for mid in ("m2", "m3", "m4"):
        path = by_id[mid].path
        assert path and path[-1].x > {"m2": 7, "m3": 6, "m4": 5}[mid]
        assert path[-1] != _ENTRANCE
        assert all(b.x == a.x + 1 and b.y == a.y for a, b in zip(path, path[1:]))


def test_crossed_follower_regroups_toward_unreachable_scout():
    strategy, amap = SquadStrategy(), ArenaMap()
    arena2, cmds2 = _teleport_turn(strategy, amap)
    # Execute turn 2: m1 crossed the entrance; the others advanced one less step.
    ends = {c.mouse_id: c.path[-1] for c in cmds2 if c.path}
    mice3 = [_mouse("m0", 20, 15)] + [
        _mouse(mid, ends[mid].x, ends[mid].y) for mid in ("m1", "m2", "m3", "m4")
    ]
    moves3 = [_move(mid, len(next(c for c in cmds2 if c.mouse_id == mid).path),
                    ends[mid].as_pair()) for mid in ("m1", "m2", "m3", "m4")]
    arena3 = _arena(mice3, turn=3, moves=moves3)
    last_paths, last_starts = _wiring(arena2, cmds2)
    amap.update(arena3, last_paths, last_starts)
    cmds3 = strategy.decide(arena3, amap)
    assert "m1" not in strategy._teleport_pending[0][2]  # crossed
    m1 = next(c for c in cmds3 if c.mouse_id == "m1")
    # Scout is across the disconnect: m1 explores toward it instead of waiting.
    assert m1.path and m1.path[-1].x > _ENTRANCE.x
    # m2 still pending: keeps heading to the entrance.
    m2 = next(c for c in cmds3 if c.mouse_id == "m2")
    assert m2.path[-1] == _ENTRANCE


def test_pending_dropped_on_reactivation():
    strategy, amap = SquadStrategy(), ArenaMap()
    _teleport_turn(strategy, amap)
    assert 0 in strategy._teleport_pending
    # Turn 7 = fired(1) + 6: the trap is active again, crossing is over.
    arena7 = _arena(_squad(), turn=7)
    amap.update(arena7)
    strategy.decide(arena7, amap)
    assert 0 not in strategy._teleport_pending


def test_pending_dropped_on_leader_change():
    strategy, amap = SquadStrategy(), ArenaMap()
    _teleport_turn(strategy, amap)
    assert 0 in strategy._teleport_pending
    # Scout died: m1 promotes, leader change clears the crossing plan.
    arena3 = _arena(_squad()[1:], turn=3)
    amap.update(arena3)
    strategy.decide(arena3, amap)
    assert 0 not in strategy._teleport_pending
    assert list(strategy._trails[0]) == [Coordinate(8, 5)]


def test_no_entrance_data_no_pending():
    strategy, amap = SquadStrategy(), ArenaMap()
    arena1 = _arena(_squad())
    amap.update(arena1)
    strategy.decide(arena1, amap)
    mice2 = [_mouse("m0", 20, 15)] + _squad()[1:]
    arena2 = _arena(mice2, turn=2, moves=[_move("m0", 3, (20, 15), "teleport")])
    amap.update(arena2)  # no last_paths: entrance unknown
    strategy.decide(arena2, amap)
    assert 0 not in strategy._teleport_pending
    assert list(strategy._trails[0]) == [_LANDING_POS]


def test_no_finish_on_entrance_when_it_reactivates_next_turn():
    strategy, amap = SquadStrategy(), ArenaMap()
    _teleport_turn(strategy, amap)
    # Turn 6: dormant, but standing on the entrance would reactivate it at 7.
    mice6 = [_mouse("m0", 20, 15), _mouse("m1", 11, 5), _mouse("m2", 7, 5),
             _mouse("m3", 6, 5), _mouse("m4", 5, 5)]
    arena6 = _arena(mice6, turn=6)
    amap.update(arena6)
    cmds6 = strategy.decide(arena6, amap)
    m1 = next(c for c in cmds6 if c.mouse_id == "m1")
    assert not m1.path or m1.path[-1] != _ENTRANCE
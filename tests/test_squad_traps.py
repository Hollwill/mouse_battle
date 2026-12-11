"""Step 9 stationary traps and rolling balls in path planning."""

from src.domain.arena_map import ArenaMap
from src.domain.traps import ball_swept_cells
from src.schemas import ArenaResponse, Coordinate
from src.strategies import SquadStrategy

_CORRIDOR = [(x, 5) for x in range(41)]
_ROOM = [(x, y) for x in range(21) for y in range(3, 8)]


def _mouse(mid, x, y, facing="right", speed=5):
    return {
        "id": mid, "position": [x, y], "facing": facing, "speed": speed, "hp": 100,
        "pocket": {"coins": 0, "cheese": 0},
        "equipment": {"armor": 0, "belt": 0, "boots": 0, "cap": 0},
    }


def _squad(xs):
    return [_mouse(f"m{i}", x, 5) for i, x in enumerate(xs)]


def _arena(mice, cells, turn, exit_cell, size=(41, 11), traps=()):
    return ArenaResponse.model_validate({
        "roundId": "r1", "turnNo": turn, "nextTurnIn": 1.5, "size": list(size),
        "mice": mice, "cells": [list(c) for c in cells],
        "evacuationCells": [list(exit_cell)], "traps": list(traps),
    })


def _record_trap(amap, cell, fired, cells):
    """Seed trap memory: a trap fired at `fired` on `cell` (no path data -> fallback)."""
    amap.update(ArenaResponse.model_validate({
        "roundId": "r1", "turnNo": fired + 1, "nextTurnIn": 1.5, "size": [41, 11],
        "cells": [list(c) for c in cells],
        "moves": [{
            "mouseId": "ghost", "requested": 1, "steps": 0, "completed": False,
            "reason": "trap", "position": list(cell), "action": "move", "alive": True,
        }],
    }))


def _paths(cmds):
    return [c.path for c in cmds if c.path]


def test_active_trap_excluded_from_paths():
    amap, strategy = ArenaMap(), SquadStrategy()
    _record_trap(amap, (10, 5), 1, _ROOM)
    arena = _arena(_squad([4, 3, 2, 1, 0]), _ROOM, turn=7, exit_cell=(20, 5))
    amap.update(arena)
    cmds = strategy.decide(arena, amap)
    assert all(Coordinate(10, 5) not in path for path in _paths(cmds))
    scout = next(c for c in cmds if c.mouse_id == "m0")
    assert scout.path  # detours around the trap, still advances


def test_dormant_trap_passable():
    amap, strategy = ArenaMap(), SquadStrategy()
    _record_trap(amap, (10, 5), 5, _CORRIDOR)
    arena = _arena(_squad([6, 5, 4, 3, 2]), _CORRIDOR, turn=7, exit_cell=(20, 5))
    amap.update(arena)
    cmds = strategy.decide(arena, amap)
    scout = next(c for c in cmds if c.mouse_id == "m0")
    assert Coordinate(10, 5) in scout.path  # dormant: walked through


def test_stop_allowed_at_n4_not_n5():
    # Trap fired at 1 on (9,5); scout (4,5) speed 5 would finish on (9,5).
    ends = {}
    for turn in (5, 6):  # N+4 and N+5
        amap, strategy = ArenaMap(), SquadStrategy()
        _record_trap(amap, (9, 5), 1, _CORRIDOR)
        arena = _arena(_squad([4, 3, 2, 1, 0]), _CORRIDOR, turn=turn, exit_cell=(20, 5))
        amap.update(arena)
        cmds = strategy.decide(arena, amap)
        scout = next(c for c in cmds if c.mouse_id == "m0")
        ends[turn] = scout.path[-1]
    assert ends[5] == Coordinate(9, 5)  # can_stop: reactivation 7 > turn+1=6
    assert ends[6] == Coordinate(8, 5)  # cannot stop: reactivation 7 == turn+1=7, trimmed


def test_ball_sweep_avoided():
    traps = [{"position": [10, 5], "facing": "right", "type": "ball"}]
    arena = _arena(_squad([4, 3, 2, 1, 0]), _ROOM, turn=1, exit_cell=(20, 3), traps=traps)
    amap, strategy = ArenaMap(), SquadStrategy()
    amap.update(arena)
    cmds = strategy.decide(arena, amap)
    swept = ball_swept_cells(Coordinate(10, 5), "right", amap.walls, amap.cells, arena.size)
    assert swept
    for path in _paths(cmds):
        assert not (set(path) & swept)


def test_ball_bounce_sweeps_behind_start():
    # Ball at (18,5) rolling right hits the x=20 border and bounces back over (18,5).
    traps = [{"position": [18, 5], "facing": "right", "type": "ball"}]
    arena = _arena(_squad([4, 3, 2, 1, 0]), _ROOM, turn=1, exit_cell=(20, 3),
                   size=(21, 11), traps=traps)
    amap, strategy = ArenaMap(), SquadStrategy()
    amap.update(arena)
    cmds = strategy.decide(arena, amap)
    swept = ball_swept_cells(Coordinate(18, 5), "right", amap.walls, amap.cells, arena.size)
    assert Coordinate(18, 5) in swept  # bounce covers the start cell and behind
    for path in _paths(cmds):
        assert not (set(path) & swept)

"""Core SquadStrategy tests on synthetic arenas: formation, roles, gradient, blocked."""

from src.commands import validate_path
from src.domain.arena_map import ArenaMap
from src.schemas import ArenaResponse, Coordinate
from src.strategies import Role, SquadStrategy

_CORRIDOR = [(x, 5) for x in range(41)]
_EXIT = (20, 5)
_FACING = {(0, -1): "up", (0, 1): "down", (-1, 0): "left", (1, 0): "right"}


def _mouse(mid, x, y, facing="right", speed=5, hp=100, coins=0, cheese=0):
    return {
        "id": mid, "position": [x, y], "facing": facing, "speed": speed, "hp": hp,
        "pocket": {"coins": coins, "cheese": cheese},
        "equipment": {"armor": 0, "belt": 0, "boots": 0, "cap": 0},
    }


def _arena(mice, cells=_CORRIDOR, walls=(), turn=1, round_id="r1", size=(41, 11),
           evacuation=(_EXIT,), moves=()):
    return ArenaResponse.model_validate({
        "roundId": round_id, "turnNo": turn, "nextTurnIn": 1.5,
        "size": list(size) if size is not None else None,
        "mice": mice, "cells": [list(c) for c in cells], "walls": [list(w) for w in walls],
        "evacuationCells": [list(c) for c in evacuation], "moves": list(moves),
    })


def _facing_of(start, path):
    if not path:
        return None
    prev = path[-2] if len(path) > 1 else start
    last = path[-1]
    return _FACING[(last.x - prev.x, last.y - prev.y)]


def _advance(strategy, amap, arena):
    """Run one turn; return (commands, next arena with executed moves)."""
    amap.update(arena)
    commands = strategy.decide(arena, amap)
    by_id = {c.mouse_id: c for c in commands}
    mice, moves = [], []
    for m in arena.mice:
        c = by_id.get(m.id)
        pos, facing = m.position, m.facing
        if c is not None and c.path:
            facing = _facing_of(m.position, c.path)
            pos = c.path[-1]
            moves.append({
                "mouseId": m.id, "requested": len(c.path), "steps": len(c.path),
                "completed": True, "position": list(pos.as_pair()),
                "action": "move", "alive": True, "facing": facing,
            })
        elif c is not None and c.facing:
            facing = c.facing
        mice.append(_mouse(m.id, pos.x, pos.y, facing or "right", m.speed or 5, m.hp or 100))
    nxt = _arena(mice, turn=arena.turn_no + 1, round_id=arena.round_id, moves=moves)
    return commands, nxt


def _squad():
    return [_mouse("m0", 4, 5), _mouse("m1", 3, 5), _mouse("m2", 2, 5),
            _mouse("m3", 1, 5), _mouse("m4", 0, 5)]


def test_gradient_and_spacing():
    strategy, amap = SquadStrategy(), ArenaMap()
    arena = _arena(_squad())
    cmds1, arena2 = _advance(strategy, amap, arena)
    cmds2, _ = _advance(strategy, amap, arena2)
    ends = {c.mouse_id: c.path[-1] for c in cmds2 if c.path}
    # Scout leads closest to the exit; followers keep >=2 cells between them.
    assert ends["m0"].x == 14
    xs = sorted(p.x for p in ends.values())
    assert xs == [6, 8, 10, 12, 14]
    assert all(b - a >= 2 for a, b in zip(xs, xs[1:]))
    assert len({p.as_pair() for p in ends.values()}) == len(ends)
    for c in cmds2:
        if c.path:
            mouse = next(m for m in arena2.mice if m.id == c.mouse_id)
            validate_path(mouse.position, c.path, mouse.speed or 5)
            assert c.path[-1] != Coordinate(*_EXIT)


def test_exit_unknown_explores_toward_center():
    strategy, amap = SquadStrategy(), ArenaMap()
    # Only a short patch near the edge is known; exit not visible.
    cells = [(x, 5) for x in range(11)]
    arena = _arena(_squad(), cells=cells, evacuation=())
    cmds, _ = _advance(strategy, amap, arena)
    scout = next(c for c in cmds if c.mouse_id == "m0")
    assert scout.path and scout.path[-1].x > 4  # moves toward center (20)


def test_role_stickiness_and_respawn():
    strategy, amap = SquadStrategy(), ArenaMap()
    arena = _arena(_squad())
    _advance(strategy, amap, arena)
    assert strategy._roles == {
        "m0": Role.SCOUT, "m1": Role.CARRIER, "m2": Role.CARRIER,
        "m3": Role.ADC, "m4": Role.TANK,
    }
    # Carrier m1 dies: survivors keep their roles.
    survivors = [_mouse("m0", 9, 5), _mouse("m2", 5, 5), _mouse("m3", 4, 5), _mouse("m4", 0, 5)]
    _advance(strategy, amap, _arena(survivors, turn=2))
    assert strategy._roles["m0"] is Role.SCOUT
    assert strategy._roles["m2"] is Role.CARRIER
    assert strategy._roles["m3"] is Role.ADC
    assert strategy._roles["m4"] is Role.TANK
    assert "m1" not in strategy._roles
    # Full respawn with new ids: fresh composition.
    fresh = [_mouse(f"n{i}", 4 - i, 5) for i in range(5)]
    _advance(strategy, amap, _arena(fresh, turn=3, round_id="r2"))
    roles = sorted(r.value for r in strategy._roles.values())
    assert roles == ["adc", "carrier", "carrier", "scout", "tank"]


def test_fourteen_mice_two_groups():
    strategy, amap = SquadStrategy(), ArenaMap()
    mice = [_mouse(f"m{i:02d}", i, 5) for i in range(14)]
    _advance(strategy, amap, _arena(mice))
    groups = {}
    for mid, g in strategy._groups.items():
        groups.setdefault(g, []).append(strategy._roles[mid])
    assert len(groups) == 2
    for roles in groups.values():
        assert sorted(r.value for r in roles) == [
            "adc", "carrier", "carrier", "carrier", "carrier", "scout", "tank",
        ]


def test_scout_death_promotes_and_resets_trail():
    strategy, amap = SquadStrategy(), ArenaMap()
    _advance(strategy, amap, _arena(_squad()))
    assert strategy._scouts[0] == "m0"
    survivors = [_mouse("m1", 7, 5), _mouse("m2", 5, 5), _mouse("m3", 4, 5), _mouse("m4", 0, 5)]
    _advance(strategy, amap, _arena(survivors, turn=2))
    assert strategy._roles["m1"] is Role.SCOUT  # promoted from carrier
    assert strategy._scouts[0] == "m1"
    assert list(strategy._trails[0]) == [Coordinate(7, 5)]  # trail reset


def test_no_finish_on_exit_cells():
    strategy, amap = SquadStrategy(), ArenaMap()
    # Far from the exit the gradient must not accidentally finish on exit cells
    # (finishing there evacuates; only intentional evacuation may do that).
    mice = [_mouse("m0", 4, 5), _mouse("m1", 3, 5), _mouse("m2", 2, 5),
            _mouse("m3", 1, 5), _mouse("m4", 0, 5)]
    cmds, _ = _advance(strategy, amap, _arena(mice))
    for c in cmds:
        if c.path:
            assert c.path[-1] != Coordinate(*_EXIT)


def test_distant_frontier_no_oscillation():
    # The scout stands on the pseudo-source (nearest known cell to the center);
    # the only frontier is farther than one turn's walk. The scout must keep
    # approaching it instead of bouncing back to the source every other turn.
    strategy, amap = SquadStrategy(), ArenaMap()
    cells = [(x, 20) for x in range(14, 27)]
    walls = [(x, 19) for x in range(14, 27)] + [(x, 21) for x in range(14, 27)]
    mice = [_mouse("m0", 20, 20), _mouse("m1", 19, 20), _mouse("m2", 18, 20),
            _mouse("m3", 17, 20), _mouse("m4", 16, 20)]
    arena = _arena(mice, cells=cells, walls=walls, evacuation=(), size=(41, 41))
    amap.update(arena)
    cmds1 = strategy.decide(arena, amap)
    end1 = next(c for c in cmds1 if c.mouse_id == "m0").path[-1]
    # Execute turn 1 fully, keep the same map for turn 2.
    mice2, moves = [], []
    by_id = {c.mouse_id: c for c in cmds1}
    for m in arena.mice:
        c = by_id.get(m.id)
        pos, facing = m.position, m.facing
        if c is not None and c.path:
            facing = _facing_of(m.position, c.path)
            pos = c.path[-1]
            moves.append({
                "mouseId": m.id, "requested": len(c.path), "steps": len(c.path),
                "completed": True, "position": list(pos.as_pair()),
                "action": "move", "alive": True, "facing": facing,
            })
        mice2.append(_mouse(m.id, pos.x, pos.y, facing or "right"))
    arena2 = _arena(mice2, cells=cells, walls=walls, evacuation=(), size=(41, 41),
                    turn=2, moves=moves)
    amap.update(arena2)
    cmds2 = strategy.decide(arena2, amap)
    end2 = next(c for c in cmds2 if c.mouse_id == "m0").path[-1]
    # Turn 1: approach truncated inside known ground; turn 2: reach the unknown
    # frontier step (not pulled back toward the source).
    assert end1.x < 20
    assert end2.x < end1.x


def test_newcomer_joins_survivors():
    """Server replenishes the squad: a new id appears alongside living mice."""
    strategy, amap = SquadStrategy(), ArenaMap()
    arena = _arena(_squad())
    amap.update(arena)
    strategy.decide(arena, amap)
    # m4 (tank) died; a replacement with a new id joins the four survivors.
    mice = [_mouse("m0", 4, 5), _mouse("m1", 3, 5), _mouse("m2", 2, 5),
            _mouse("m3", 1, 5), _mouse("m5", 0, 5)]
    arena2 = _arena(mice, turn=2)
    amap.update(arena2)
    cmds = strategy.decide(arena2, amap)
    assert cmds and {c.mouse_id for c in cmds} <= {m["id"] for m in mice}
    arena3 = _arena(mice, turn=3)
    amap.update(arena3)
    assert strategy.decide(arena3, amap)


def test_blocked_learning():
    strategy, amap = SquadStrategy(), ArenaMap()
    arena = _arena(_squad())
    amap.update(arena)
    cmds = strategy.decide(arena, amap)
    scout = next(c for c in cmds if c.mouse_id == "m0")
    # Server refused entry at (5,5): scout stopped after 1 step.
    moves = [{
        "mouseId": "m0", "requested": len(scout.path), "steps": 1, "completed": False,
        "reason": "wall", "position": [5, 5], "action": "move", "alive": True, "facing": "right",
    }]
    # Scout actually at (5,5)? steps=1 means entered path[0]=(5,5); refused cell is path[1]=(6,5).
    mice = [_mouse("m0", 5, 5), _mouse("m1", 3, 5), _mouse("m2", 2, 5),
            _mouse("m3", 1, 5), _mouse("m4", 0, 5)]
    arena2 = _arena(mice, turn=2, moves=moves)
    amap.update(arena2)
    cmds2 = strategy.decide(arena2, amap)
    assert Coordinate(6, 5) in strategy._blocked
    for c in cmds2:
        assert Coordinate(6, 5) not in c.path


_FORK_CELLS = (
    [(x, 10) for x in range(10, 21)]      # horizontal arm
    + [(20, y) for y in range(5, 11)]     # right vertical arm
    + [(x, 5) for x in range(15, 21)]     # top arm to the exit
    + [(15, y) for y in range(5, 11)]     # left vertical arm
)
_FORK_MICE = [_mouse("m0", 15, 10, facing="up"), _mouse("m1", 14, 10),
              _mouse("m2", 13, 10), _mouse("m3", 12, 10), _mouse("m4", 11, 10)]


def test_gradient_center_tie_break():
    # At (15,10) both (16,10) and (15,9) are one step closer to the exit (20,5).
    # Facing "up" prefers (15,9), but the center (20,20) is nearer to (16,10):
    # the center tie-break must win over facing.
    strategy, amap = SquadStrategy(), ArenaMap()
    arena = _arena(_FORK_MICE, cells=_FORK_CELLS, size=(41, 41), evacuation=((20, 5),))
    cmds, _ = _advance(strategy, amap, arena)
    scout = next(c for c in cmds if c.mouse_id == "m0")
    assert scout.path and scout.path[0] == Coordinate(16, 10)


def test_gradient_unknown_size_keeps_facing():
    # Same fork without map size: no center known, facing stays the first tie-break.
    strategy, amap = SquadStrategy(), ArenaMap()
    arena = _arena(_FORK_MICE, cells=_FORK_CELLS, size=None, evacuation=((20, 5),))
    cmds, _ = _advance(strategy, amap, arena)
    scout = next(c for c in cmds if c.mouse_id == "m0")
    assert scout.path and scout.path[0] == Coordinate(15, 9)


def test_frontier_center_tie_break():
    # Scout on the pseudo-source (20,20); three corridor ends are equally far
    # (field 6, dist 6). The sideways frontier (19,26) is nearer to the center
    # than the straight ends (13,20)/(27,20)/(20,27): center must win the tie.
    strategy, amap = SquadStrategy(), ArenaMap()
    cells = ([(x, 20) for x in range(14, 27)] + [(20, y) for y in range(21, 27)])
    walls = (
        [(x, 19) for x in range(14, 27)]
        + [(x, 21) for x in range(14, 20)] + [(x, 21) for x in range(21, 27)]
        + [(19, y) for y in range(22, 26)] + [(21, y) for y in range(22, 26)]
    )
    mice = [_mouse("m0", 20, 20), _mouse("m1", 18, 20), _mouse("m2", 17, 20),
            _mouse("m3", 16, 20), _mouse("m4", 15, 20)]
    arena = _arena(mice, cells=cells, walls=walls, evacuation=(), size=(41, 41))
    cmds, _ = _advance(strategy, amap, arena)
    scout = next(c for c in cmds if c.mouse_id == "m0")
    assert scout.path and scout.path[0] == Coordinate(20, 21)
    assert strategy._frontier_targets[0] == Coordinate(19, 26)
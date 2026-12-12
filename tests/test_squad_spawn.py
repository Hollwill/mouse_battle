"""Spawn recognition and independent spawn-exit (R55/R56/R57, A37/A38/A39)."""

from src.domain.arena_map import ArenaMap
from src.schemas import ArenaResponse, Coordinate, Mouse
from src.strategies import Role, SquadStrategy
from src.strategies.squad import _BallContext

_NO_BALLS = _BallContext(frozenset(), frozenset(), frozenset(), frozenset())

_CORRIDOR = [(x, 5) for x in range(41)]
_ROOM = [(x, y) for x in range(19, 22) for y in range(19, 22)]
_RING = [(x, y) for x in range(18, 23) for y in range(18, 23)
         if not (19 <= x <= 21 and 19 <= y <= 21)]
_STEP = {"up": (0, -1), "down": (0, 1), "left": (-1, 0), "right": (1, 0)}


def _mouse(mid, x, y, facing="up", speed=5, hp=100, coins=0, cheese=0):
    return {
        "id": mid, "position": [x, y], "facing": facing, "speed": speed, "hp": hp,
        "pocket": {"coins": coins, "cheese": cheese},
        "equipment": {"armor": 0, "belt": 0, "boots": 0, "cap": 0},
    }


def _arena(mice, cells=_CORRIDOR, walls=(), turn=1, round_id="r1", size=(41, 11),
           evacuation=(), moves=()):
    return ArenaResponse.model_validate({
        "roundId": round_id, "turnNo": turn, "nextTurnIn": 1.5,
        "size": list(size) if size is not None else None,
        "mice": mice, "cells": [list(c) for c in cells], "walls": [list(w) for w in walls],
        "evacuationCells": [list(c) for c in evacuation], "moves": list(moves),
    })


def _spawn_squad():
    # Clustered column, all facing up, full HP, empty pockets -> fresh spawn.
    # m0 (scout) at the front (nearest the center), centroid (4, 5).
    return [_mouse("m0", 6, 5), _mouse("m1", 5, 5), _mouse("m2", 4, 5),
            _mouse("m3", 3, 5), _mouse("m4", 2, 5)]


def _in_spawn(strategy, mid):
    return strategy._spawn_origin is not None and mid not in strategy._spawn_exited


# --- A37: recognition -----------------------------------------------------

def test_fresh_spawn_recognized():
    strategy, amap = SquadStrategy(), ArenaMap()
    arena = _arena(_spawn_squad())
    amap.update(arena)
    strategy.decide(arena, amap)
    assert strategy._spawn_origin == Coordinate(4, 5)
    assert strategy._spawn_exited == set()
    for m in arena.mice:
        assert _in_spawn(strategy, m.id)


def test_dispersed_reconnect_not_spawn():
    strategy, amap = SquadStrategy(), ArenaMap()
    # Spread far beyond N from the centroid: a reconnect to an ongoing expedition.
    mice = [_mouse("m0", 2, 5), _mouse("m1", 12, 5), _mouse("m2", 22, 5),
            _mouse("m3", 32, 5), _mouse("m4", 39, 5)]
    arena = _arena(mice)
    amap.update(arena)
    strategy.decide(arena, amap)
    assert strategy._spawn_origin is None
    for m in arena.mice:
        assert not _in_spawn(strategy, m.id)


def test_cohesive_formation_without_signals_not_spawn():
    strategy, amap = SquadStrategy(), ArenaMap()
    # Clustered but facing right (a living formation mid-map), not a fresh spawn.
    mice = [_mouse(f"m{i}", 6 - i, 5, facing="right") for i in range(5)]
    arena = _arena(mice)
    amap.update(arena)
    strategy.decide(arena, amap)
    assert strategy._spawn_origin is None


def test_cohesive_with_loot_not_spawn():
    strategy, amap = SquadStrategy(), ArenaMap()
    # Clustered, all up, but one mouse carries coins: not the spawn initialization.
    mice = _spawn_squad()
    mice[2] = _mouse("m2", 4, 5, coins=1)
    arena = _arena(mice)
    amap.update(arena)
    strategy.decide(arena, amap)
    assert strategy._spawn_origin is None


def test_exit_latch_stays_exited():
    strategy, amap = SquadStrategy(), ArenaMap()
    arena = _arena(_spawn_squad())
    amap.update(arena)
    strategy.decide(arena, amap)
    origin = strategy._spawn_origin
    # m0 now far beyond N from the origin -> latched exited.
    far = [_mouse("m0", origin.x + 11, 5), _mouse("m1", 5, 5), _mouse("m2", 4, 5),
           _mouse("m3", 3, 5), _mouse("m4", 2, 5)]
    arena2 = _arena(far, turn=2)
    amap.update(arena2)
    strategy.decide(arena2, amap)
    assert "m0" in strategy._spawn_exited
    # Even if it returns within N, it stays exited (latched).
    back = [_mouse("m0", origin.x + 1, 5), _mouse("m1", 5, 5), _mouse("m2", 4, 5),
            _mouse("m3", 3, 5), _mouse("m4", 2, 5)]
    arena3 = _arena(back, turn=3)
    amap.update(arena3)
    strategy.decide(arena3, amap)
    assert "m0" in strategy._spawn_exited


def test_respawn_after_all_die_new_origin():
    strategy, amap = SquadStrategy(), ArenaMap()
    arena = _arena(_spawn_squad())
    amap.update(arena)
    strategy.decide(arena, amap)
    first_origin = strategy._spawn_origin
    # All mice gone, then a brand-new squad spawns at a different spot.
    amap.update(_arena([], turn=2))
    strategy.decide(_arena([], turn=2), amap)
    fresh = [_mouse(f"n{i}", 32 - i, 5) for i in range(5)]
    arena3 = _arena(fresh, turn=3)
    amap.update(arena3)
    strategy.decide(arena3, amap)
    assert strategy._spawn_origin == Coordinate(30, 5)
    assert strategy._spawn_origin != first_origin
    assert strategy._spawn_exited == set()


def test_newcomer_near_origin_in_spawn_far_exited():
    strategy, amap = SquadStrategy(), ArenaMap()
    arena = _arena(_spawn_squad())
    amap.update(arena)
    strategy.decide(arena, amap)
    origin = strategy._spawn_origin
    # Two newcomers join the living squad: one near the origin, one far away.
    mice = _spawn_squad() + [_mouse("m5", origin.x, 5), _mouse("m6", origin.x + 20, 5)]
    arena2 = _arena(mice, turn=2)
    amap.update(arena2)
    strategy.decide(arena2, amap)
    assert _in_spawn(strategy, "m5")
    assert "m6" in strategy._spawn_exited
    # Newcomers do not re-run spawn recognition: the origin is unchanged.
    assert strategy._spawn_origin == origin


def test_newcomer_without_origin_exited():
    strategy, amap = SquadStrategy(), ArenaMap()
    # Reconnect (dispersed) -> no origin.
    mice = [_mouse("m0", 2, 5), _mouse("m1", 20, 5), _mouse("m2", 39, 5)]
    arena = _arena(mice)
    amap.update(arena)
    strategy.decide(arena, amap)
    assert strategy._spawn_origin is None
    arena2 = _arena(mice + [_mouse("m3", 21, 5)], turn=2)
    amap.update(arena2)
    strategy.decide(arena2, amap)
    assert "m3" in strategy._spawn_exited


def test_round_change_resets_spawn_state():
    strategy, amap = SquadStrategy(), ArenaMap()
    arena = _arena(_spawn_squad())
    amap.update(arena)
    strategy.decide(arena, amap)
    assert strategy._spawn_origin is not None
    # New round, mice without spawn signals -> state reset, no re-detection.
    mice = [_mouse(f"m{i}", 6 - i, 5, facing="right") for i in range(5)]
    arena2 = _arena(mice, turn=1, round_id="r2")
    amap.update(arena2)
    strategy.decide(arena2, amap)
    assert strategy._spawn_origin is None
    assert strategy._spawn_exited == set()


# --- A38: independent exit and return to role -----------------------------

def test_in_spawn_moves_independently_full_speed():
    strategy, amap = SquadStrategy(), ArenaMap()
    arena = _arena(_spawn_squad())
    amap.update(arena)
    cmds = strategy.decide(arena, amap)
    by_id = {c.mouse_id: c for c in cmds}
    start = {m.id: m.position for m in arena.mice}
    # Every in-spawn mouse descends the gradient at full speed toward the center
    # (not spaced behind the scout's trail): end.x == start.x + speed.
    for m in arena.mice:
        c = by_id[m.id]
        assert c.path, f"{m.id} should move independently"
        assert c.path[-1].x == start[m.id].x + (m.speed or 5)


def test_exited_mouse_returns_to_role():
    strategy, amap = SquadStrategy(), ArenaMap()
    arena = _arena(_spawn_squad())
    amap.update(arena)
    strategy.decide(arena, amap)
    origin = strategy._spawn_origin
    # Scout far beyond N (exited, leads normally); a follower still in spawn.
    mice = [_mouse("m0", origin.x + 12, 5), _mouse("m1", 5, 5), _mouse("m2", 4, 5),
            _mouse("m3", 3, 5), _mouse("m4", 2, 5)]
    arena2 = _arena(mice, turn=2)
    amap.update(arena2)
    strategy.decide(arena2, amap)
    assert "m0" in strategy._spawn_exited
    assert strategy._roles["m0"] is Role.SCOUT
    assert _in_spawn(strategy, "m1")


def test_upper_layers_priority_over_spawn_exit():
    strategy, amap = SquadStrategy(), ArenaMap()
    arena = _arena(_spawn_squad())
    amap.update(arena)
    strategy.decide(arena, amap)
    # m2 still in spawn but wounded with cheese: heal wins over the exit layer.
    mice = _spawn_squad()
    mice[2] = _mouse("m2", 4, 5, hp=40, cheese=1)
    arena2 = _arena(mice, turn=2)
    amap.update(arena2)
    cmds = strategy.decide(arena2, amap)
    by_id = {c.mouse_id: c for c in cmds}
    assert by_id["m2"].heal and by_id["m2"].heal >= 1
    assert not by_id["m2"].path


# --- A39: group scan on scout dead end during spawn-exit ------------------

def _room_spawn_squad():
    return [_mouse("m0", 20, 20), _mouse("m1", 19, 20), _mouse("m2", 21, 20),
            _mouse("m3", 20, 19), _mouse("m4", 20, 21)]


def test_spawn_dead_end_triggers_group_scan():
    strategy, amap = SquadStrategy(), ArenaMap()
    arena = _arena(_room_spawn_squad(), cells=_ROOM, walls=_RING, size=(41, 41))
    amap.update(arena)
    cmds = strategy.decide(arena, amap)
    assert strategy._spawn_origin is not None  # recognized as spawn
    assert strategy._scan_groups == {0}
    assert all(not c.path for c in cmds)  # formation replaced by turns
    facings = [c.facing for c in cmds if c.facing]
    assert len(facings) >= 3
    assert len(set(facings)) == len(facings)  # distinct directions


def test_spawn_scan_upper_layers_keep_priority():
    strategy, amap = SquadStrategy(), ArenaMap()
    mice = _room_spawn_squad()
    mice[3] = _mouse("m3", 20, 19, hp=40, cheese=1)  # ADC heals instead of scanning
    arena = _arena(mice, cells=_ROOM, walls=_RING, size=(41, 41))
    amap.update(arena)
    cmds = strategy.decide(arena, amap)
    assert strategy._scan_groups == {0}
    by_id = {c.mouse_id: c for c in cmds}
    assert by_id["m3"].heal == 1


def test_follower_does_not_mutate_scout_sticky_target():
    strategy = SquadStrategy()
    target = Coordinate(13, 20)
    strategy._frontier_targets[0] = target
    mouse = Mouse.model_validate(_mouse("m1", 20, 20))
    pos = mouse.position
    kwargs = dict(
        speed=5, dist={pos: 0}, parent={}, field={pos: 0}, frontier={},
        exit_cells=frozenset(), reserved=set(), known=frozenset({pos}),
        walls=frozenset(), stuck=False, trap_memory={}, turn=1, group=0, center=None,
        balls=_NO_BALLS,
    )
    # sticky_write=False: unreachable target must NOT be popped or rewritten.
    path, _ = strategy._plan_scout(mouse, sticky_write=False, **kwargs)
    assert strategy._frontier_targets[0] == target
    # sticky_write=True (the scout): the same unreachable target is popped.
    strategy._plan_scout(mouse, sticky_write=True, **kwargs)
    assert 0 not in strategy._frontier_targets

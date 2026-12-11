"""Evacuation rules: deliver coins, search loot near the exit, flee threats."""

from src.commands import validate_path
from src.domain.arena_map import ArenaMap
from src.schemas import ArenaResponse, Coordinate
from src.strategies import SquadStrategy

_CORRIDOR = [(x, 5) for x in range(41)]
_EXIT = (20, 5)


def _mouse(mid, x, y, facing="right", speed=5, hp=100, coins=0, cheese=0):
    return {
        "id": mid, "position": [x, y], "facing": facing, "speed": speed, "hp": hp,
        "pocket": {"coins": coins, "cheese": cheese},
        "equipment": {"armor": 0, "belt": 0, "boots": 0, "cap": 0},
        "immunityTurns": 0, "dashCooldown": 0,
    }


def _arena(mice, cells=_CORRIDOR, turn=1, evacuation=(_EXIT,), coins=(), cheese=(),
           bags=(), enemy=(), size=(41, 11)):
    return ArenaResponse.model_validate({
        "roundId": "r1", "turnNo": turn, "nextTurnIn": 1.5, "size": list(size),
        "mice": mice, "cells": [list(c) for c in cells], "walls": [],
        "evacuationCells": [list(c) for c in evacuation],
        "coins": [list(c) for c in coins], "cheese": [list(c) for c in cheese],
        "bags": list(bags), "enemy": list(enemy),
    })


def _decide(arena):
    strategy, amap = SquadStrategy(), ArenaMap()
    amap.update(arena)
    return strategy.decide(arena, amap)


def _by_id(commands):
    return {c.mouse_id: c for c in commands}


def _near_exit_squad(coins0=0):
    return [
        _mouse("m0", 18, 5, coins=coins0), _mouse("m1", 16, 5),
        _mouse("m2", 14, 5), _mouse("m3", 12, 5), _mouse("m4", 10, 5),
    ]


def test_carrier_finishes_on_exit():
    cmds = _by_id(_decide(_arena(_near_exit_squad(coins0=3))))
    assert cmds["m0"].path[-1] == Coordinate(*_EXIT)
    # The exit cell is reserved: others must not finish on it this turn.
    for mid in ("m1", "m2", "m3", "m4"):
        if mid in cmds and cmds[mid].path:
            assert cmds[mid].path[-1] != Coordinate(*_EXIT)


def test_empty_mouse_searches_loot_near_exit():
    cells = _CORRIDOR + [(17, 4)]
    arena = _arena(_near_exit_squad(), cells=cells, coins=[(17, 4)])
    cmds = _by_id(_decide(arena))
    # The carrier collects the coin; the empty scout with no loot left evacuates.
    assert cmds["m1"].path[-1] == Coordinate(17, 4)
    assert cmds["m0"].path[-1] == Coordinate(*_EXIT)


def test_empty_mouse_without_loot_evacuates():
    cmds = _by_id(_decide(_arena(_near_exit_squad())))
    assert cmds["m0"].path[-1] == Coordinate(*_EXIT)


def test_threat_forces_immediate_evacuation():
    cells = _CORRIDOR + [(17, 4)]
    enemy = [{
        "id": "e1", "position": [15, 5], "facing": "right", "hp": 100, "speed": 5,
        "seenBy": ["m0"], "immunityTurns": 0, "dashCooldown": 0,
        "pocket": {"coins": 0, "cheese": 0},
        "equipment": {"armor": 0, "belt": 0, "boots": 0, "cap": 0},
    }]
    arena = _arena(_near_exit_squad(), cells=cells, coins=[(17, 4)], enemy=enemy)
    cmds = _by_id(_decide(arena))
    # Loot is nearby, but an enemy in dash range forces evacuation instead.
    assert cmds["m0"].path[-1] == Coordinate(*_EXIT)


def test_low_hp_without_cheese_evacuates():
    mice = _near_exit_squad()
    mice[0] = _mouse("m0", 18, 5, hp=40)
    cmds = _by_id(_decide(_arena(mice)))
    assert cmds["m0"].path[-1] == Coordinate(*_EXIT)


def test_low_hp_with_cheese_heals_instead():
    mice = _near_exit_squad()
    mice[0] = _mouse("m0", 18, 5, hp=40, cheese=1)
    cmds = _by_id(_decide(_arena(mice)))
    assert cmds["m0"].heal == 1


def test_carrier_far_from_exit_keeps_collecting():
    mice = [_mouse("m0", 4, 5, coins=2), _mouse("m1", 3, 5), _mouse("m2", 2, 5),
            _mouse("m3", 1, 5), _mouse("m4", 0, 5)]
    # Far from the exit the squad behaves normally: the scout still leads toward it.
    arena = _arena(mice, coins=[(4, 4)], cells=_CORRIDOR + [(4, 4)])
    cmds = _by_id(_decide(arena))
    path = cmds["m0"].path
    assert path[-1] == Coordinate(9, 5)  # full speed toward the exit, no detour


def test_evac_paths_valid_and_no_accidental_finish():
    arena = _arena(_near_exit_squad(coins0=1))
    for c in _decide(arena):
        if c.path and not c.target:
            mouse = next(m for m in arena.mice if m.id == c.mouse_id)
            validate_path(mouse.position, c.path, mouse.speed or 5)
    # Far squad: nobody finishes on the exit without evacuation intent.
    far = [_mouse("m0", 4, 5), _mouse("m1", 3, 5), _mouse("m2", 2, 5),
           _mouse("m3", 1, 5), _mouse("m4", 0, 5)]
    for c in _decide(_arena(far)):
        if c.path:
            assert c.path[-1] != Coordinate(*_EXIT)
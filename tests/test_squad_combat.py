"""Step 8 combat (tank/ADC dash) and healing."""

from src.commands import validate_dash
from src.domain.arena_map import ArenaMap
from src.schemas import ArenaResponse, Coordinate
from src.strategies import SquadStrategy

_CORRIDOR = [(x, 5) for x in range(41)]
_EXIT = (20, 5)


def _mouse(mid, x, y, facing="right", speed=5, hp=100, coins=0, cheese=0,
           armor=0, belt=0, boots=0, cap=0, cooldown=0):
    return {
        "id": mid, "position": [x, y], "facing": facing, "speed": speed, "hp": hp,
        "pocket": {"coins": coins, "cheese": cheese},
        "equipment": {"armor": armor, "belt": belt, "boots": boots, "cap": cap},
        "dashCooldown": cooldown,
    }


def _enemy(eid, x, y, facing="up", hp=100, seen_by=(), armor=0, immunity=0):
    return {
        "id": eid, "position": [x, y], "facing": facing, "speed": 5, "hp": hp,
        "pocket": {"coins": 0, "cheese": 0},
        "equipment": {"armor": armor, "belt": 0, "boots": 0, "cap": 0},
        "seenBy": list(seen_by), "immunityTurns": immunity, "teamId": "t",
    }


def _squad(**overrides):
    base = {"m0": (4, 5), "m1": (3, 5), "m2": (2, 5), "m3": (1, 5), "m4": (0, 5)}
    return [_mouse(mid, x, y, **overrides.get(mid, {})) for mid, (x, y) in base.items()]


def _arena(mice, enemies=(), turn=1, cells=_CORRIDOR):
    return ArenaResponse.model_validate({
        "roundId": "r1", "turnNo": turn, "nextTurnIn": 1.5, "size": [41, 11],
        "mice": mice, "enemy": list(enemies), "cells": [list(c) for c in cells],
        "evacuationCells": [list(_EXIT)],
    })


def _decide(arena):
    strategy, amap = SquadStrategy(), ArenaMap()
    amap.update(arena)
    return strategy, {c.mouse_id: c for c in strategy.decide(arena, amap)}


def test_tank_dashes_nearest_visible_enemy():
    enemy = _enemy("e1", 8, 5, facing="up", hp=100, seen_by=["m4"])
    _, cmds = _decide(_arena(_squad(), [enemy]))
    c = cmds["m4"]
    assert c.target == "e1"
    assert c.path[-1] == Coordinate(8, 5)
    assert c.path[-2] == Coordinate(7, 5)
    assert not c.boost
    validate_dash(Coordinate(0, 5), c.path, "right", 11)


def test_adc_targets_lowest_hp():
    enemies = [
        _enemy("big", 5, 5, hp=100, seen_by=["m3"]),
        _enemy("weak", 6, 5, hp=30, seen_by=["m3"]),
    ]
    _, cmds = _decide(_arena(_squad(), enemies))
    assert cmds["m3"].target == "weak"


def test_immune_enemy_not_dashed():
    enemy = _enemy("e1", 8, 5, hp=30, seen_by=["m4"], immunity=1)
    _, cmds = _decide(_arena(_squad(), [enemy]))
    assert cmds["m4"].target is None


def test_cooldown_blocks_dash():
    enemy = _enemy("e1", 8, 5, hp=30, seen_by=["m4"])
    _, cmds = _decide(_arena(_squad(m4={"cooldown": 2}), [enemy]))
    assert cmds["m4"].target is None


def test_not_seen_by_blocks_dash():
    enemy = _enemy("e1", 8, 5, hp=30, seen_by=["m0"])  # scout sees it, tank does not
    _, cmds = _decide(_arena(_squad(), [enemy]))
    assert cmds["m4"].target is None


def test_facing_mismatch_turns_then_dashes():
    enemy = _enemy("e1", 8, 5, facing="up", hp=100, seen_by=["m4"])
    # Tank faces up; only corridor approaches need right/left -> setup turn.
    _, cmds = _decide(_arena(_squad(m4={"facing": "up"}), [enemy]))
    c = cmds["m4"]
    assert c.path == () and c.target is None and c.facing == "right"
    # Next turn the tank faces right: dash lands.
    mice = _squad(m4={"facing": "right"})
    _, cmds2 = _decide(_arena(mice, [enemy], turn=2))
    assert cmds2["m4"].target == "e1"


def test_boost_only_when_out_of_base_range():
    enemy = _enemy("e1", 13, 5, facing="up", hp=100, seen_by=["m4"])
    # approach (12,5) is 12 steps from tank (0,5): > base 11, <= boost 14.
    _, cmds = _decide(_arena(_squad(m4={"cheese": 1}), [enemy]))
    assert cmds["m4"].target == "e1" and cmds["m4"].boost
    # No cheese: out of base range, no dash at all.
    _, cmds2 = _decide(_arena(_squad(), [enemy]))
    assert cmds2["m4"].target is None


def test_boots_extend_base_range():
    enemy = _enemy("e1", 13, 5, facing="up", hp=100, seen_by=["m4"])
    # 12 steps > base 11, but boots give base 13 — dash without cheese.
    _, cmds = _decide(_arena(_squad(m4={"boots": 1}), [enemy]))
    assert cmds["m4"].target == "e1" and not cmds["m4"].boost


def test_finishing_dash_beats_heal():
    enemy = _enemy("e1", 8, 5, facing="up", hp=30, seen_by=["m4"])
    _, cmds = _decide(_arena(_squad(m4={"hp": 30, "cheese": 1}), [enemy]))
    assert cmds["m4"].target == "e1" and cmds["m4"].heal is None


def test_heal_when_not_finishing():
    enemy = _enemy("e1", 8, 5, facing="up", hp=100, seen_by=["m4"])
    _, cmds = _decide(_arena(_squad(m4={"hp": 30, "cheese": 1}), [enemy]))
    assert cmds["m4"].heal == 1 and cmds["m4"].target is None


def test_heal_pieces_and_threshold():
    # hp 30, cheese 2 -> ceil(70/50)=2 pieces; carrier (non-combat) heals.
    _, cmds = _decide(_arena(_squad(m1={"hp": 30, "cheese": 2})))
    assert cmds["m1"].heal == 2
    # hp 50 -> 1 piece; full hp -> no heal.
    _, cmds2 = _decide(_arena(_squad(m1={"hp": 50, "cheese": 1})))
    assert cmds2["m1"].heal == 1
    _, cmds3 = _decide(_arena(_squad(m1={"hp": 100, "cheese": 1})))
    assert cmds3["m1"].heal is None


def test_setup_turn_prefers_back_approach():
    # Enemy faces right; approach from the left (7,5) is its back (50 dmg).
    enemy = _enemy("e1", 8, 5, facing="right", hp=100, seen_by=["m4"])
    _, cmds = _decide(_arena(_squad(m4={"facing": "up"}), [enemy]))
    assert cmds["m4"].facing == "right"  # turns toward the back approach, not the front


def test_armored_enemy_not_finished():
    enemy = _enemy("e1", 8, 5, facing="up", hp=30, seen_by=["m3"], armor=1)
    _, cmds = _decide(_arena(_squad(m3={"hp": 30, "cheese": 1}), [enemy]))
    # Armor absorbs the hit -> not finishing -> ADC heals instead.
    assert cmds["m3"].heal == 1 and cmds["m3"].target is None

"""Step 7 loot rules: coins, cheese, equipment priority, closed bags, budget."""

from src.domain.arena_map import ArenaMap
from src.schemas import ArenaResponse, Coordinate
from src.strategies import Role, SquadStrategy

_CORRIDOR = [(x, 5) for x in range(41)]
_EXIT = (20, 5)


def _mouse(mid, x, y, facing="right", speed=5, hp=100, coins=0, cheese=0,
           armor=0, belt=0, boots=0, cap=0):
    return {
        "id": mid, "position": [x, y], "facing": facing, "speed": speed, "hp": hp,
        "pocket": {"coins": coins, "cheese": cheese},
        "equipment": {"armor": armor, "belt": belt, "boots": boots, "cap": cap},
    }


def _squad(**overrides):
    base = {"m0": (4, 5), "m1": (3, 5), "m2": (2, 5), "m3": (1, 5), "m4": (0, 5)}
    mice = []
    for mid, (x, y) in base.items():
        mice.append(_mouse(mid, x, y, **overrides.get(mid, {})))
    return mice


def _arena(mice, cells=_CORRIDOR, turn=1, coins=(), cheese=(), bags=(), evacuation=(_EXIT,)):
    return ArenaResponse.model_validate({
        "roundId": "r1", "turnNo": turn, "nextTurnIn": 1.5, "size": [41, 11],
        "mice": mice, "cells": [list(c) for c in cells],
        "evacuationCells": [list(c) for c in evacuation],
        "coins": [list(c) for c in coins], "cheese": [list(c) for c in cheese],
        "bags": list(bags),
    })


def _decide(arena):
    strategy, amap = SquadStrategy(), ArenaMap()
    amap.update(arena)
    cmds = strategy.decide(arena, amap)
    return strategy, {c.mouse_id: c for c in cmds}


def _end(cmds, mid):
    c = cmds.get(mid)
    return c.path[-1] if c is not None and c.path else None


def test_carrier_takes_nearest_reachable_coin():
    _, cmds = _decide(_arena(_squad(), coins=[(5, 5)]))
    assert _end(cmds, "m1") == Coordinate(5, 5)  # nearest carrier
    assert _end(cmds, "m0") != Coordinate(5, 5)  # scout not eligible while carriers have space


def test_full_carriers_pass_coin_to_other_role():
    mice = _squad(m1={"coins": 5}, m2={"coins": 5})
    strategy, cmds = _decide(_arena(mice, coins=[(5, 5)]))
    taker = next(mid for mid, c in cmds.items() if c.path and c.path[-1] == Coordinate(5, 5))
    assert strategy._roles[taker] is not Role.CARRIER


def test_belt_raises_capacity():
    # 5 coins would be full without a belt; belt=1 -> cap 7, carrier still collects.
    mice = _squad(m1={"coins": 5, "belt": 1})
    _, cmds = _decide(_arena(mice, coins=[(5, 5)]))
    assert _end(cmds, "m1") == Coordinate(5, 5)
    # Without the belt the same carrier is full and ignores the coin.
    _, cmds2 = _decide(_arena(_squad(m1={"coins": 5}), coins=[(5, 5)]))
    assert _end(cmds2, "m1") != Coordinate(5, 5)


def test_cheese_to_least_loaded():
    mice = _squad(m0={"cheese": 1}, m1={"cheese": 1}, m2={"cheese": 0},
                  m3={"cheese": 1}, m4={"cheese": 1})
    _, cmds = _decide(_arena(mice, cheese=[(5, 5)]))
    assert _end(cmds, "m2") == Coordinate(5, 5)


def test_cheese_capacity_with_belt():
    mice = _squad(m0={"cheese": 1}, m1={"cheese": 1}, m2={"cheese": 2, "belt": 1},
                  m3={"cheese": 1}, m4={"cheese": 1})
    # m2 has 2 cheese but belt cap 4 -> still least-loaded eligible? others have 1 < 2,
    # so a 1-cheese mouse takes it; m2 is NOT least loaded here.
    _, cmds = _decide(_arena(mice, cheese=[(5, 5)]))
    taker = next(mid for mid, c in cmds.items() if c.path and c.path[-1] == Coordinate(5, 5))
    assert taker != "m2"


def _bag(x, y, **counts):
    bag = {"position": [x, y], "coins": 0, "cheese": 0, "boots": 0, "belt": 0, "armor": 0, "cap": 0}
    bag.update(counts)
    return bag


def test_armor_priority_to_tank_or_adc():
    strategy, cmds = _decide(_arena(_squad(), bags=[_bag(5, 5, armor=1)]))
    taker = next(mid for mid, c in cmds.items() if c.path and c.path[-1] == Coordinate(5, 5))
    assert strategy._roles[taker] in (Role.TANK, Role.ADC)


def test_armor_fallback_when_priority_slots_full():
    mice = _squad(m3={"armor": 1}, m4={"armor": 1})
    strategy, cmds = _decide(_arena(mice, bags=[_bag(5, 5, armor=1)]))
    taker = next(mid for mid, c in cmds.items() if c.path and c.path[-1] == Coordinate(5, 5))
    assert strategy._roles[taker] in (Role.SCOUT, Role.CARRIER)


def test_cap_and_boots_priority_to_scout():
    for item in ("cap", "boots"):
        strategy, cmds = _decide(_arena(_squad(), bags=[_bag(5, 5, **{item: 1})]))
        taker = next(mid for mid, c in cmds.items() if c.path and c.path[-1] == Coordinate(5, 5))
        assert strategy._roles[taker] is Role.SCOUT


def test_belt_priority_to_carrier():
    strategy, cmds = _decide(_arena(_squad(), bags=[_bag(5, 5, belt=1)]))
    taker = next(mid for mid, c in cmds.items() if c.path and c.path[-1] == Coordinate(5, 5))
    assert strategy._roles[taker] is Role.CARRIER


def test_closed_bag_opened_by_nearest():
    strategy, cmds = _decide(_arena(_squad(), bags=[_bag(5, 5)]))
    taker = next(mid for mid, c in cmds.items() if c.path and c.path[-1] == Coordinate(5, 5))
    assert taker == "m0"  # scout nearest at (4,5), has empty slots


def test_loot_budget_trail_dist():
    # Coin far ahead (trail_dist 11 > 6) is ignored this turn.
    _, cmds = _decide(_arena(_squad(), coins=[(15, 5)]))
    assert all(_end(cmds, mid) != Coordinate(15, 5) for mid in cmds)


def test_two_mice_distinct_coin_targets():
    _, cmds = _decide(_arena(_squad(), coins=[(5, 5), (6, 5)]))
    assert _end(cmds, "m1") == Coordinate(5, 5)
    assert _end(cmds, "m2") == Coordinate(6, 5)

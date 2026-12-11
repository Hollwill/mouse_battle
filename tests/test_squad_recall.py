"""Recall: crippled squad with empty pockets, exit unknown or far away."""

from src.domain.arena_map import ArenaMap
from src.schemas import ArenaResponse
from src.strategies import ExploreStrategy, SquadStrategy


def _mouse(mid, x, y, coins=0, cheese=0):
    return {
        "id": mid, "position": [x, y], "facing": "right", "speed": 5, "hp": 100,
        "pocket": {"coins": coins, "cheese": cheese},
        "equipment": {"armor": 0, "belt": 0, "boots": 0, "cap": 0},
        "immunityTurns": 0, "dashCooldown": 0,
    }


def _arena(mice, cells, evacuation=(), size=(81, 11), turn=1):
    return ArenaResponse.model_validate({
        "roundId": "r1", "turnNo": turn, "nextTurnIn": 1.5, "size": list(size),
        "mice": mice, "cells": [list(c) for c in cells], "walls": [],
        "evacuationCells": [list(c) for c in evacuation],
    })


def _run(arena):
    strategy, amap = SquadStrategy(), ArenaMap()
    amap.update(arena)
    commands = strategy.decide(arena, amap)
    return strategy.recall_requested, commands


_CORRIDOR = [(x, 5) for x in range(81)]


def test_recall_when_crippled_empty_and_exit_unknown():
    mice = [_mouse("m0", 0, 5), _mouse("m1", 1, 5)]
    recall, commands = _run(_arena(mice, _CORRIDOR))
    assert recall is True
    assert commands == []


def test_recall_when_exit_far():
    mice = [_mouse("m0", 0, 5), _mouse("m1", 1, 5)]
    recall, _ = _run(_arena(mice, _CORRIDOR, evacuation=[(70, 5)]))
    assert recall is True  # BFS distance ~68 > 30


def test_no_recall_with_three_mice():
    # Наблюдаемый порог сервера — ≤2 (спека §12.13), не ≤3 из PDF.
    mice = [_mouse("m0", 0, 5), _mouse("m1", 1, 5), _mouse("m2", 2, 5)]
    recall, _ = _run(_arena(mice, _CORRIDOR))
    assert recall is False


def test_no_recall_with_coins():
    mice = [_mouse("m0", 0, 5, coins=1), _mouse("m1", 1, 5)]
    recall, commands = _run(_arena(mice, _CORRIDOR))
    assert recall is False
    assert commands


def test_no_recall_with_cheese():
    mice = [_mouse("m0", 0, 5, cheese=1), _mouse("m1", 1, 5)]
    recall, _ = _run(_arena(mice, _CORRIDOR))
    assert recall is False


def test_no_recall_with_full_squad():
    mice = [_mouse(f"m{i}", i, 5) for i in range(5)]
    recall, _ = _run(_arena(mice, _CORRIDOR))
    assert recall is False


def test_no_recall_when_exit_near():
    mice = [_mouse("m0", 18, 5), _mouse("m1", 17, 5)]
    recall, _ = _run(_arena(mice, _CORRIDOR, evacuation=[(20, 5)]))
    assert recall is False  # distance 2 <= 30


def test_no_recall_without_mice():
    recall, commands = _run(_arena([], _CORRIDOR))
    assert recall is False
    assert commands == []


def test_base_strategy_recall_default_false():
    assert ExploreStrategy().recall_requested is False
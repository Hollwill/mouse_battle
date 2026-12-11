"""Typed fields per Swagger: equipment, enemy extras, move results, bags/traps/exit."""

import json
from pathlib import Path

from src.schemas import ArenaResponse, Coordinate, Equipment, LootBag, VisibleTrap

FIXTURES = Path(__file__).parent / "fixtures"


def _load(name: str) -> ArenaResponse:
    return ArenaResponse.model_validate(json.loads((FIXTURES / name).read_text()))


def test_mouse_typed_fields() -> None:
    arena = _load("arena_0281.json")
    assert arena.size == (823, 823)
    assert len(arena.mice) == 5
    for mouse in arena.mice:
        assert isinstance(mouse.equipment, Equipment)
        assert (mouse.equipment.armor, mouse.equipment.belt) == (0, 0)
        assert (mouse.equipment.boots, mouse.equipment.cap) == (0, 0)
        assert mouse.dash_cooldown == 0
        assert mouse.immunity_turns == 0


def test_enemy_typed_fields() -> None:
    arena = _load("arena_0282.json")
    walked_enemies = [enemy for enemy in arena.enemy if enemy.walked]
    assert walked_enemies
    for enemy in walked_enemies:
        assert all(isinstance(cell, Coordinate) for cell in enemy.walked)
        assert len(enemy.walked) <= 4
        assert isinstance(enemy.team_id, str) and enemy.team_id
        assert enemy.seen_by


def test_move_result_typed_fields() -> None:
    arena = _load("arena_0282.json")
    assert arena.moves
    for move in arena.moves:
        assert move.action == "move"
        assert move.alive is True
        assert move.facing in {"up", "down", "left", "right"}
    truncated = [move for move in arena.moves if move.reason == "wall"]
    assert truncated and truncated[0].steps < truncated[0].requested

    deaths = _load("arena_0311.json")
    dead = [move for move in deaths.moves if move.reason == "dead"]
    assert dead and all(move.alive is False for move in dead)


def test_single_coin_and_cheese_stacks() -> None:
    arena = _load("arena_0282.json")
    assert arena.coins and arena.coins[0].amount is None
    cheese = _load("arena_0302.json")
    assert cheese.cheese and cheese.cheese[0].amount is None


def test_synthetic_bags_traps_evacuation() -> None:
    arena = ArenaResponse.model_validate(
        {
            "roundId": "r-1",
            "turnNo": 7,
            "nextTurnIn": 1.5,
            "size": [823, 823],
            "bags": [
                {"position": [18, 9], "cheese": 0, "coins": 0,
                 "boots": 0, "belt": 0, "armor": 0, "cap": 1},
                {"position": [20, 9]},
            ],
            "traps": [{"position": [100, 100], "facing": "left", "type": "ball"}],
            "evacuationCells": [[411, 411], [412, 411]],
        }
    )
    assert isinstance(arena.bags[0], LootBag)
    assert arena.bags[0].position == Coordinate(18, 9)
    assert arena.bags[0].cap == 1 and arena.bags[0].coins == 0
    closed = arena.bags[1]
    assert (closed.coins, closed.cheese, closed.boots, closed.belt, closed.armor, closed.cap) == (0,) * 6
    assert isinstance(arena.traps[0], VisibleTrap)
    assert arena.traps[0].position == Coordinate(100, 100)
    assert arena.traps[0].facing == "left" and arena.traps[0].type == "ball"
    assert arena.evacuation_cells == [Coordinate(411, 411), Coordinate(412, 411)]


def test_api_aliases_round_trip() -> None:
    arena = ArenaResponse.model_validate(
        {
            "roundId": "r-1",
            "turnNo": 7,
            "nextTurnIn": 1.5,
            "size": [823, 823],
            "mice": [
                {"id": "m1", "position": [1, 2], "dashCooldown": 3,
                 "immunityTurns": 2, "equipment": {"armor": 1, "belt": 0, "boots": 1, "cap": 0}}
            ],
            "evacuationCells": [[411, 411]],
        }
    )
    dumped = arena.model_dump(mode="json", by_alias=True)
    assert dumped["size"] == [823, 823]
    assert dumped["evacuationCells"] == [[411, 411]]
    mouse = dumped["mice"][0]
    assert mouse["dashCooldown"] == 3 and mouse["immunityTurns"] == 2
    assert mouse["equipment"]["armor"] == 1 and mouse["equipment"]["boots"] == 1

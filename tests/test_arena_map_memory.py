"""ArenaMap trap memory (moves + logs), evacuation memory, typed sightings."""

from src.domain.arena_map import ArenaMap, Sighting
from src.schemas import ArenaResponse, Coordinate as C, LogEntry


def make_arena(
    turn_no=100,
    round_id="r1",
    moves=(),
    mice=(),
    traps=(),
    cells=(),
    walls=(),
    evacuation=(),
    size=(20, 20),
    coins=(),
):
    return ArenaResponse.model_validate(
        {
            "roundId": round_id,
            "turnNo": turn_no,
            "nextTurnIn": 1.5,
            "size": list(size) if size is not None else None,
            "mice": list(mice),
            "moves": list(moves),
            "traps": list(traps),
            "cells": [list(cell) for cell in cells],
            "walls": [list(cell) for cell in walls],
            "evacuationCells": [list(cell) for cell in evacuation],
            "coins": [list(cell) for cell in coins],
        }
    )


def make_move(mouse_id="m1", steps=0, reason="trap", position=(0, 0), alive=True):
    return {
        "mouseId": mouse_id,
        "action": "move",
        "requested": steps,
        "steps": steps,
        "completed": False,
        "reason": reason,
        "alive": alive,
        "position": list(position),
        "facing": "up",
    }


def test_teleport_entrance_from_path_not_landing():
    arena = make_arena(moves=[make_move(steps=2, reason="teleport", position=(9, 9))])
    arena_map = ArenaMap()
    arena_map.update(arena, {"m1": (C(1, 0), C(2, 0), C(3, 0))}, {"m1": C(0, 0)})
    assert dict(arena_map.trap_memory) == {C(2, 0): 99}


def test_teleport_zero_steps_entrance_is_start():
    arena = make_arena(moves=[make_move(steps=0, reason="teleport", position=(9, 9))])
    arena_map = ArenaMap()
    arena_map.update(arena, {}, {"m1": C(1, 1)})
    assert dict(arena_map.trap_memory) == {C(1, 1): 99}


def test_teleport_without_path_data_not_recorded():
    arena = make_arena(moves=[make_move(steps=2, reason="teleport", position=(9, 9))])
    arena_map = ArenaMap()
    arena_map.update(arena)
    assert dict(arena_map.trap_memory) == {}


def test_trap_with_path_recorded():
    arena = make_arena(moves=[make_move(steps=1, reason="trap", position=(4, 4))])
    arena_map = ArenaMap()
    arena_map.update(arena, {"m1": (C(4, 4),)}, {"m1": C(3, 4)})
    assert dict(arena_map.trap_memory) == {C(4, 4): 99}


def test_trap_in_ball_corridor_not_recorded():
    arena = make_arena(
        moves=[make_move(steps=1, reason="trap", position=(4, 4), alive=False)],
        traps=[{"position": [4, 4], "facing": "right", "type": "ball"}],
        cells=[(x, 4) for x in range(4, 9)],
    )
    arena_map = ArenaMap()
    arena_map.update(arena, {"m1": (C(4, 4),)}, {"m1": C(3, 4)})
    assert dict(arena_map.trap_memory) == {}


def test_trap_without_path_falls_back_to_position():
    arena = make_arena(moves=[make_move(steps=3, reason="trap", position=(5, 5))])
    arena_map = ArenaMap()
    arena_map.update(arena)
    assert dict(arena_map.trap_memory) == {C(5, 5): 99}


def test_refire_updates_turn():
    arena_map = ArenaMap()
    arena_map.update(make_arena(turn_no=100, moves=[make_move(position=(5, 5))]))
    arena_map.update(make_arena(turn_no=107, moves=[make_move(position=(5, 5))]))
    assert dict(arena_map.trap_memory) == {C(5, 5): 106}


def test_round_change_clears_traps_and_evacuation():
    arena_map = ArenaMap()
    arena_map.update(
        make_arena(moves=[make_move(position=(5, 5))], evacuation=[(10, 10)])
    )
    arena_map.update(make_arena(round_id="r2"))
    assert dict(arena_map.trap_memory) == {}
    assert arena_map.evacuation_cells == frozenset()


def test_logs_record_hatch_and_teleport():
    arena_map = ArenaMap()
    arena_map.update(make_arena())
    entries = [
        LogEntry(time="2026-12-11T10:00:00Z", message="mouse m1 fell into a hatch at [7 8]"),
        LogEntry(time="2026-12-11T10:00:01Z", message="mouse m1 hit a teleport at [2 3]"),
    ]
    arena_map.absorb_logs(entries, 99)
    assert dict(arena_map.trap_memory) == {C(7, 8): 99, C(2, 3): 99}


def test_logs_ball_does_not_create_stationary_memory():
    arena_map = ArenaMap()
    arena_map.update(make_arena())
    arena_map.absorb_logs(
        [LogEntry(time="2026-12-11T10:00:00Z", message="mouse m1 hit by a ball at [7 9]")], 99
    )
    assert dict(arena_map.trap_memory) == {}


def test_logs_old_entries_not_reprocessed():
    arena_map = ArenaMap()
    arena_map.update(make_arena())
    entries = [
        LogEntry(time="2026-12-11T10:00:00Z", message="hatch fired at [7 8]"),
    ]
    arena_map.absorb_logs(entries, 99)
    arena_map.absorb_logs(entries, 105)  # те же записи — не перезаписывать более поздним ходом
    assert dict(arena_map.trap_memory) == {C(7, 8): 99}
    arena_map.absorb_logs(
        [LogEntry(time="2026-12-11T09:59:59Z", message="hatch fired at [1 1]")], 105
    )
    assert C(1, 1) not in arena_map.trap_memory


def test_logs_garbage_ignored():
    arena_map = ArenaMap()
    arena_map.update(make_arena())
    arena_map.absorb_logs(
        [
            LogEntry(time="2026-12-11T10:00:00Z", message="move truncated at [1 1]: wall"),
            LogEntry(time="2026-12-11T10:00:01Z", message="trap triggered somewhere"),
        ],
        99,
    )
    assert dict(arena_map.trap_memory) == {}


def test_log_does_not_downgrade_newer_move_memory():
    arena_map = ArenaMap()
    arena_map.update(make_arena(turn_no=107, moves=[make_move(position=(5, 5))]))
    arena_map.absorb_logs(
        [LogEntry(time="2026-12-11T10:00:00Z", message="hatch fired at [5 5]")], 99
    )
    assert dict(arena_map.trap_memory) == {C(5, 5): 106}


def test_evacuation_accumulates_within_round():
    arena_map = ArenaMap()
    arena_map.update(make_arena(turn_no=100, evacuation=[(10, 10)]))
    arena_map.update(make_arena(turn_no=101, evacuation=[(10, 11)]))
    assert arena_map.evacuation_cells == frozenset({C(10, 10), C(10, 11)})


def test_exit_center_from_size():
    arena_map = ArenaMap()
    arena_map.update(make_arena(size=(823, 823)))
    assert arena_map.exit_center == C(411, 411)
    fresh = ArenaMap()
    assert fresh.exit_center is None


def test_sightings_typed_and_remembered_shape_unchanged():
    arena_map = ArenaMap()
    arena_map.update(make_arena(turn_no=100, coins=[(5, 5)]))
    sighting = arena_map.sightings("coins")[C(5, 5)]
    assert isinstance(sighting, Sighting)
    assert sighting.position == C(5, 5)
    assert sighting.last_seen_turn == 100
    assert sighting.entity == [5, 5]

    snapshot = arena_map.update(make_arena(turn_no=101))
    assert snapshot["remembered"]["coins"] == [
        {"position": [5, 5], "lastSeenTurn": 100, "entity": [5, 5]}
    ]


def test_absorb_logs_real_server_formats():
    # Реальные строки из живого smoke на тестовом сервере (ходы 451–458).
    entries = [
        LogEntry(time="2026-12-11T20:00:01Z", message=(
            "mouse 009f976c-1375-4640-98b3-672311f1b27e hit by rolling ball "
            "at [635 103], damage 75 (HP 5/100)")),
        LogEntry(time="2026-12-11T20:00:02Z", message=(
            "mouse 119a7c2d-8afc-4f8a-af37-687e939e4ed3 was crushed by a rolling "
            "ball at [635 103] (damage 75)")),
        LogEntry(time="2026-12-11T20:00:03Z", message=(
            "mouse 009f976c-1375-4640-98b3-672311f1b27e teleported "
            "[638 111] -> [644 115]")),
        LogEntry(time="2026-12-11T20:00:04Z", message=(
            "mouse 009f976c-1375-4640-98b3-672311f1b27e fell into a hatch "
            "at [647 113] and died (HP 5 of 100, at or below half max)")),
    ]
    arena_map = ArenaMap()
    arena_map.absorb_logs(entries, 460)
    # Шар не создаёт стационарную память; телепорт запоминает ВХОД (первая
    # координата), люк — свою клетку.
    assert dict(arena_map.trap_memory) == {C(638, 111): 460, C(647, 113): 460}
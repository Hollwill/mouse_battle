"""ArenaMap trap memory (moves + logs), evacuation memory, typed sightings."""

import pytest

from src.domain.arena_map import ArenaMap, BallSighting, Sighting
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


def make_mouse(mouse_id="m1", position=(0, 0)):
    return {
        "id": mouse_id,
        "position": list(position),
        "facing": "up",
        "hp": 100,
        "speed": 5,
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


def test_teleport_entrances_exposed_per_mouse():
    arena = make_arena(moves=[make_move(steps=2, reason="teleport", position=(9, 9))])
    arena_map = ArenaMap()
    arena_map.update(arena, {"m1": (C(1, 0), C(2, 0), C(3, 0))}, {"m1": C(0, 0)})
    assert dict(arena_map.teleport_entrances) == {"m1": (99, C(2, 0))}


def test_teleport_entrance_from_dash_path():
    # main.py passes dash paths too; the entrance is path[steps-1], not the landing.
    arena = make_arena(moves=[make_move(steps=3, reason="teleport", position=(9, 9))])
    arena_map = ArenaMap()
    arena_map.update(arena, {"m1": (C(1, 0), C(2, 0), C(3, 0))}, {"m1": C(0, 0)})
    assert dict(arena_map.teleport_entrances) == {"m1": (99, C(3, 0))}


def test_teleport_entrance_zero_steps_from_start():
    arena = make_arena(moves=[make_move(steps=0, reason="teleport", position=(9, 9))])
    arena_map = ArenaMap()
    arena_map.update(arena, {}, {"m1": C(1, 1)})
    assert dict(arena_map.teleport_entrances) == {"m1": (99, C(1, 1))}


def test_teleport_entrances_rebuilt_each_update():
    arena_map = ArenaMap()
    arena = make_arena(moves=[make_move(steps=1, reason="teleport", position=(9, 9))])
    arena_map.update(arena, {"m1": (C(2, 0),)}, {"m1": C(1, 0)})
    assert dict(arena_map.teleport_entrances) == {"m1": (99, C(2, 0))}
    arena_map.update(make_arena(turn_no=101))
    assert dict(arena_map.teleport_entrances) == {}


def test_teleport_entrances_reset_on_round_change():
    arena_map = ArenaMap()
    arena = make_arena(moves=[make_move(steps=1, reason="teleport", position=(9, 9))])
    arena_map.update(arena, {"m1": (C(2, 0),)}, {"m1": C(1, 0)})
    arena_map.update(make_arena(turn_no=1, round_id="r2"))
    assert dict(arena_map.teleport_entrances) == {}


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


def test_trap_type_from_moves_reasons():
    arena_map = ArenaMap()
    arena_map.update(
        make_arena(moves=[make_move(steps=1, reason="trap", position=(4, 4))]),
        {"m1": (C(4, 4),)},
        {"m1": C(3, 4)},
    )
    arena_map.update(
        make_arena(turn_no=101, moves=[make_move(steps=1, reason="teleport", position=(9, 9))]),
        {"m1": (C(6, 6),)},
        {"m1": C(5, 6)},
    )
    assert arena_map.trap_memory_records() == [
        {"position": [4, 4], "type": "hatch", "firedTurn": 99},
        {"position": [6, 6], "type": "teleport", "firedTurn": 100},
    ]


def test_trap_type_from_log_lines():
    arena_map = ArenaMap()
    arena_map.update(make_arena())
    arena_map.absorb_logs(
        [
            LogEntry(time="2026-12-11T10:00:00Z", message="mouse m1 fell into a hatch at [7 8]"),
            LogEntry(time="2026-12-11T10:00:01Z", message="mouse m1 hit a teleport at [2 3]"),
            LogEntry(time="2026-12-11T10:00:02Z", message="trap triggered at [5 5]"),
        ],
        99,
    )
    assert arena_map.trap_memory_records() == [
        {"position": [2, 3], "type": "teleport", "firedTurn": 99},
        {"position": [5, 5], "type": "unknown", "firedTurn": 99},
        {"position": [7, 8], "type": "hatch", "firedTurn": 99},
    ]


def test_trap_type_real_server_formats():
    entries = [
        LogEntry(time="2026-12-11T20:00:01Z", message=(
            "mouse 009f976c-1375-4640-98b3-672311f1b27e hit by rolling ball "
            "at [635 103], damage 75 (HP 5/100)")),
        LogEntry(time="2026-12-11T20:00:03Z", message=(
            "mouse 009f976c-1375-4640-98b3-672311f1b27e teleported "
            "[638 111] -> [644 115]")),
        LogEntry(time="2026-12-11T20:00:04Z", message=(
            "mouse 009f976c-1375-4640-98b3-672311f1b27e fell into a hatch "
            "at [647 113] and died (HP 5 of 100, at or below half max)")),
    ]
    arena_map = ArenaMap()
    arena_map.absorb_logs(entries, 460)
    assert arena_map.trap_memory_records() == [
        {"position": [638, 111], "type": "teleport", "firedTurn": 460},
        {"position": [647, 113], "type": "hatch", "firedTurn": 460},
    ]


def test_type_updated_on_newer_refire():
    arena_map = ArenaMap()
    arena_map.update(make_arena(turn_no=100, moves=[make_move(position=(5, 5))]))
    arena_map.update(
        make_arena(turn_no=107, moves=[make_move(steps=1, reason="teleport", position=(9, 9))]),
        {"m1": (C(5, 5),)},
        {"m1": C(4, 5)},
    )
    assert arena_map.trap_memory_records() == [
        {"position": [5, 5], "type": "teleport", "firedTurn": 106}
    ]


def test_older_log_does_not_downgrade_type():
    arena_map = ArenaMap()
    arena_map.update(make_arena(turn_no=107, moves=[make_move(position=(5, 5))]))
    arena_map.absorb_logs(
        [LogEntry(time="2026-12-11T10:00:00Z", message="mouse m1 hit a teleport at [5 5]")],
        99,
    )
    assert arena_map.trap_memory_records() == [
        {"position": [5, 5], "type": "hatch", "firedTurn": 106}
    ]


def test_trap_memory_records_empty_and_round_reset():
    arena_map = ArenaMap()
    assert arena_map.trap_memory_records() == []
    arena_map.update(make_arena(moves=[make_move(position=(5, 5))]))
    assert arena_map.trap_memory_records() == [
        {"position": [5, 5], "type": "hatch", "firedTurn": 99}
    ]
    arena_map.update(make_arena(round_id="r2"))
    assert arena_map.trap_memory_records() == []


def test_trap_memory_records_type_fallback_unknown():
    # Защита от расхождения параллельных словарей: клетка без типа — unknown.
    arena_map = ArenaMap()
    arena_map.update(make_arena())
    arena_map._traps[C(1, 2)] = 50
    assert arena_map.trap_memory_records() == [
        {"position": [1, 2], "type": "unknown", "firedTurn": 50}
    ]


def test_mouse_numbers_assigned_in_order_of_first_appearance():
    arena_map = ArenaMap()
    snapshot = arena_map.update(
        make_arena(mice=[make_mouse("m1"), make_mouse("m2"), make_mouse("m3")])
    )
    assert dict(arena_map.mouse_numbers) == {"m1": 1, "m2": 2, "m3": 3}
    assert snapshot["mouseNumbers"] == {"m1": 1, "m2": 2, "m3": 3}


def test_mouse_numbers_stable_after_death():
    arena_map = ArenaMap()
    arena_map.update(
        make_arena(mice=[make_mouse("m1"), make_mouse("m2"), make_mouse("m3")])
    )
    snapshot = arena_map.update(
        make_arena(turn_no=101, mice=[make_mouse("m1"), make_mouse("m3")])
    )
    # номер погибшей мыши не переиспользуется и не сдвигает выживших
    assert dict(arena_map.mouse_numbers) == {"m1": 1, "m2": 2, "m3": 3}
    assert snapshot["mouseNumbers"] == {"m1": 1, "m3": 3}


def test_new_mouse_gets_next_number_without_reuse():
    arena_map = ArenaMap()
    arena_map.update(
        make_arena(mice=[make_mouse("m1"), make_mouse("m2"), make_mouse("m3")])
    )
    arena_map.update(make_arena(turn_no=101, mice=[make_mouse("m1"), make_mouse("m3")]))
    snapshot = arena_map.update(
        make_arena(
            turn_no=102,
            mice=[make_mouse("m1"), make_mouse("m3"), make_mouse("m4")],
        )
    )
    assert dict(arena_map.mouse_numbers) == {"m1": 1, "m2": 2, "m3": 3, "m4": 4}
    assert snapshot["mouseNumbers"] == {"m1": 1, "m3": 3, "m4": 4}


def test_mouse_numbers_reset_on_round_change():
    arena_map = ArenaMap()
    arena_map.update(make_arena(mice=[make_mouse("m1"), make_mouse("m2")]))
    snapshot = arena_map.update(
        make_arena(turn_no=1, round_id="r2", mice=[make_mouse("m3"), make_mouse("m1")])
    )
    assert dict(arena_map.mouse_numbers) == {"m3": 1, "m1": 2}
    assert snapshot["mouseNumbers"] == {"m3": 1, "m1": 2}


def test_mouse_numbers_readonly():
    arena_map = ArenaMap()
    arena_map.update(make_arena(mice=[make_mouse("m1")]))
    with pytest.raises(TypeError):
        arena_map.mouse_numbers["m1"] = 5


def test_no_mouse_numbers_field_without_mice():
    arena_map = ArenaMap()
    snapshot = arena_map.update(make_arena())
    assert "mouseNumbers" not in snapshot
    assert dict(arena_map.mouse_numbers) == {}


# --- dead ends (R58) ------------------------------------------------------
# T-образная карта: коридор (0,0)-(4,0) с границами разведки на обоих концах
# ((-1,0) и (5,0) неизвестны) и настенный тупиковый отросток (2,1),(2,2).
_T_CELLS = [(0, 0), (1, 0), (2, 0), (3, 0), (4, 0), (2, 1), (2, 2)]
_T_WALLS = [(0, 1), (0, -1), (1, 1), (1, -1), (2, -1), (3, 1), (3, -1),
            (4, 1), (4, -1), (1, 2), (3, 2), (2, 3)]


def test_dead_end_tree_branch_marked():
    arena_map = ArenaMap()
    arena_map.update(make_arena(cells=_T_CELLS, walls=_T_WALLS))
    assert arena_map.dead_ends == frozenset({C(2, 1), C(2, 2)})


def test_dead_end_short_branch_at_frontier_junction_marked():
    # Развилка (2,0) сама граница разведки ((2,-1) неизвестна). Отросток из 2
    # клеток должен помечаться целиком, включая вход (2,1), который делит
    # защищённый блок с развилкой (правка R58: тупиком может быть и 2 клетки).
    cells = [(0, 0), (1, 0), (2, 0), (3, 0), (4, 0), (2, 1), (2, 2)]
    walls = [(0, 1), (0, -1), (1, 1), (1, -1), (3, 1), (3, -1),
             (4, 1), (4, -1), (1, 2), (3, 2), (2, 3)]
    arena_map = ArenaMap()
    arena_map.update(make_arena(cells=cells, walls=walls))
    assert arena_map.dead_ends == frozenset({C(2, 1), C(2, 2)})
    for cell in [(0, 0), (1, 0), (2, 0), (3, 0), (4, 0)]:
        assert C(*cell) not in arena_map.dead_ends


def test_dead_end_single_cell_pocket_at_frontier_junction_marked():
    # Карман из одной клетки (2,1) у защищённой развилки (2,0) — тупик.
    cells = [(0, 0), (1, 0), (2, 0), (3, 0), (4, 0), (2, 1)]
    walls = [(0, 1), (0, -1), (1, 1), (1, -1), (3, 1), (3, -1),
             (4, 1), (4, -1), (2, 2)]
    arena_map = ArenaMap()
    arena_map.update(make_arena(cells=cells, walls=walls))
    assert arena_map.dead_ends == frozenset({C(2, 1)})


def test_dead_end_four_cell_nook_single_entrance_marked():
    # Закуток из 4 клеток с единственным входом (2,1) у защищённой развилки:
    # все 4 клетки тупик, включая входную (правка R58).
    cells = [(0, 0), (1, 0), (2, 0), (3, 0), (4, 0),
             (2, 1), (2, 2), (2, 3), (3, 3)]
    walls = [(0, 1), (0, -1), (1, 1), (1, -1), (3, 1), (3, -1),
             (4, 1), (4, -1), (1, 2), (3, 2), (1, 3), (2, 4), (3, 4), (4, 3)]
    arena_map = ArenaMap()
    arena_map.update(make_arena(cells=cells, walls=walls))
    assert arena_map.dead_ends == frozenset({C(2, 1), C(2, 2), C(2, 3), C(3, 3)})
    assert C(2, 0) not in arena_map.dead_ends


def test_dead_end_isolated_cell_marked():
    # Одиночная клетка без проходов (из неё никуда нельзя пойти) — тупик, даже
    # если рядом есть коридор с границами разведки.
    cells = [(0, 0), (1, 0), (2, 0), (10, 10)]
    walls = [(0, 1), (0, -1), (1, 1), (1, -1), (2, 1), (2, -1),
             (9, 10), (11, 10), (10, 9), (10, 11)]
    arena_map = ArenaMap()
    arena_map.update(make_arena(cells=cells, walls=walls))
    assert arena_map.dead_ends == frozenset({C(10, 10)})


def test_dead_end_lollipop_marked():
    # Коридор (0,0)-(4,0) с границами на концах; от (2,0) вниз отходит «леденец»:
    # перешеек (2,1),(2,2) + цикл (2,2),(3,2),(3,3),(2,3) без границ/выхода.
    cells = [(0, 0), (1, 0), (2, 0), (3, 0), (4, 0),
             (2, 1), (2, 2), (3, 2), (3, 3), (2, 3)]
    walls = [(0, 1), (0, -1), (1, 1), (1, -1), (2, -1), (3, 1), (3, -1),
             (4, 1), (4, -1), (1, 2), (4, 2), (4, 3), (3, 4), (1, 3), (2, 4)]
    arena_map = ArenaMap()
    arena_map.update(make_arena(cells=cells, walls=walls))
    # леденец отсекается целиком, узел (2,0) на коридоре к границам сохраняется
    assert arena_map.dead_ends == frozenset(
        {C(2, 1), C(2, 2), C(3, 2), C(3, 3), C(2, 3)}
    )
    assert C(2, 0) not in arena_map.dead_ends


def test_dead_end_enclosed_region_marked():
    # Замкнутая область 2x2 без границ разведки и эвакуации — целиком тупик.
    cells = [(0, 0), (1, 0), (0, 1), (1, 1)]
    walls = [(-1, 0), (-1, 1), (0, -1), (1, -1), (2, 0), (2, 1), (0, 2), (1, 2)]
    arena_map = ArenaMap()
    arena_map.update(make_arena(cells=cells, walls=walls))
    assert arena_map.dead_ends == frozenset(C(*cell) for cell in cells)


def test_evacuation_and_frontier_cells_not_marked():
    # Коридор от границы разведки (0,0) до клетки эвакуации (3,0): тупиков нет.
    cells = [(0, 0), (1, 0), (2, 0), (3, 0)]
    walls = [(0, 1), (0, -1), (1, 1), (1, -1), (2, 1), (2, -1), (3, 1), (3, -1)]
    arena_map = ArenaMap()
    arena_map.update(make_arena(cells=cells, walls=walls, evacuation=[(3, 0)]))
    assert arena_map.dead_ends == frozenset()
    assert C(0, 0) not in arena_map.dead_ends  # граница разведки
    assert C(3, 0) not in arena_map.dead_ends  # эвакуация


def test_path_to_frontier_not_marked():
    # Гарантия связности: клетки коридора на пути к границам не тупики,
    # тупиком является только настенный отросток.
    arena_map = ArenaMap()
    arena_map.update(make_arena(cells=_T_CELLS, walls=_T_WALLS))
    for cell in [(0, 0), (1, 0), (2, 0), (3, 0), (4, 0)]:
        assert C(*cell) not in arena_map.dead_ends
    assert C(2, 1) in arena_map.dead_ends and C(2, 2) in arena_map.dead_ends


def test_dead_end_mark_removed_when_cells_opened():
    arena_map = ArenaMap()
    arena_map.update(make_arena(cells=_T_CELLS, walls=_T_WALLS))
    assert C(2, 2) in arena_map.dead_ends
    # Открываем клетку за концом отростка — появляется граница, тупик снимается.
    opened_cells = _T_CELLS + [(2, 3)]
    opened_walls = [w for w in _T_WALLS if w != (2, 3)]
    arena_map.update(make_arena(turn_no=101, cells=opened_cells, walls=opened_walls))
    assert arena_map.dead_ends == frozenset()


def test_dead_ends_reset_on_round_change():
    arena_map = ArenaMap()
    arena_map.update(make_arena(cells=_T_CELLS, walls=_T_WALLS))
    assert arena_map.dead_ends != frozenset()
    # Новый раунд: простой коридор с границами на концах, тупиков нет.
    cells = [(0, 0), (1, 0), (2, 0)]
    walls = [(0, 1), (0, -1), (1, 1), (1, -1), (2, 1), (2, -1)]
    snapshot = arena_map.update(make_arena(turn_no=1, round_id="r2", cells=cells, walls=walls))
    assert arena_map.dead_ends == frozenset()
    assert "deadEnds" not in snapshot


def test_dead_ends_snapshot_shape_sort_and_absence():
    arena_map = ArenaMap()
    snapshot = arena_map.update(make_arena(cells=_T_CELLS, walls=_T_WALLS))
    assert snapshot["deadEnds"] == [[2, 1], [2, 2]]
    # Пустое множество — поле отсутствует (одиночная клетка-граница, тупиков нет).
    fresh = ArenaMap()
    snapshot = fresh.update(make_arena(cells=[(0, 0)], walls=[]))
    assert fresh.dead_ends == frozenset()
    assert "deadEnds" not in snapshot


def test_dead_ends_long_corridor_iterative_no_recursion_error():
    # Длинный коридор (>1000 клеток) — итеративный DFS не должен падать.
    n = 1500
    cells = [(x, 0) for x in range(n)] + [(750, 1), (750, 2)]
    walls = ([(x, 1) for x in range(n) if x != 750]
             + [(x, -1) for x in range(n)]
             + [(749, 1), (751, 1), (749, 2), (751, 2), (750, 3)])
    arena_map = ArenaMap()
    arena_map.update(make_arena(cells=cells, walls=walls, size=(n + 2, 5)))
    assert arena_map.dead_ends == frozenset({C(750, 1), C(750, 2)})


def _ball(position, facing="right"):
    trap = {"position": list(position), "type": "ball"}
    if facing is not None:
        trap["facing"] = facing
    return trap


_ROW_CELLS = [(x, 5) for x in range(2, 15)]
_ROW_WALLS = [(1, 5), (15, 5)]


def test_ball_memory_survives_sighting_removal():
    amap = ArenaMap()
    amap.update(make_arena(turn_no=100, traps=[_ball((5, 5))], cells=[(5, 5), (6, 5)]))
    assert len(amap.ball_memory) == 1
    # Бывшая клетка шара снова видна и пуста: наблюдение удаляется (R21),
    # память шара остаётся (R61).
    amap.update(make_arena(turn_no=101, cells=[(5, 5), (6, 5)]))
    assert len(amap.sightings("traps")) == 0
    assert len(amap.ball_memory) == 1
    assert amap.ball_memory[0].last_seen_turn == 100


def test_ball_reobservation_updates_record():
    amap = ArenaMap()
    amap.update(make_arena(turn_no=100, traps=[_ball((5, 5))],
                           cells=_ROW_CELLS, walls=_ROW_WALLS))
    amap.update(make_arena(turn_no=101, traps=[_ball((11, 5))],
                           cells=_ROW_CELLS, walls=_ROW_WALLS))
    assert len(amap.ball_memory) == 1
    record = amap.ball_memory[0]
    assert record.position == C(11, 5)
    assert record.facing == "right"
    assert record.last_seen_turn == 101
    assert record.crossing_banned is False


def test_ball_other_segment_separate_record():
    cells = [(x, 5) for x in range(2, 6)] + [(x, 5) for x in range(7, 12)]
    walls = [(1, 5), (6, 5), (12, 5)]
    amap = ArenaMap()
    amap.update(make_arena(turn_no=100, traps=[_ball((3, 5)), _ball((9, 5))],
                           cells=cells, walls=walls))
    assert len(amap.ball_memory) == 2
    assert {b.position for b in amap.ball_memory} == {C(3, 5), C(9, 5)}


def test_ball_facing_acquired_on_same_position():
    amap = ArenaMap()
    amap.update(make_arena(turn_no=100, traps=[_ball((5, 5), facing=None)],
                           cells=[(5, 5)]))
    amap.update(make_arena(turn_no=101, traps=[_ball((5, 5))], cells=[(5, 5)]))
    assert len(amap.ball_memory) == 1
    assert amap.ball_memory[0].facing == "right"


def test_ball_facing_preserved_without_facing_observation():
    amap = ArenaMap()
    amap.update(make_arena(turn_no=100, traps=[_ball((5, 5))],
                           cells=[(5, 5), (6, 5)]))
    amap.update(make_arena(turn_no=101, traps=[_ball((5, 5), facing=None)],
                           cells=[(5, 5), (6, 5)]))
    assert len(amap.ball_memory) == 1
    assert amap.ball_memory[0].facing == "right"


def test_ball_without_facing_other_position_separate_record():
    amap = ArenaMap()
    amap.update(make_arena(turn_no=100, traps=[_ball((5, 5))],
                           cells=_ROW_CELLS, walls=_ROW_WALLS))
    amap.update(make_arena(turn_no=101, traps=[_ball((9, 5), facing=None)],
                           cells=_ROW_CELLS, walls=_ROW_WALLS))
    assert len(amap.ball_memory) == 2


def test_ball_incompatible_prediction_bans_crossing_sticky():
    amap = ArenaMap()
    amap.update(make_arena(turn_no=100, traps=[_ball((5, 5))],
                           cells=_ROW_CELLS, walls=_ROW_WALLS))
    # Предсказание на ход 101: (11,5); наблюдение (8,5) — несовместимо.
    amap.update(make_arena(turn_no=101, traps=[_ball((8, 5))],
                           cells=_ROW_CELLS, walls=_ROW_WALLS))
    assert len(amap.ball_memory) == 1
    assert amap.ball_memory[0].crossing_banned is True
    assert amap.ball_memory[0].position == C(8, 5)
    # Совместимое наблюдение не снимает липкий запрет.
    amap.update(make_arena(turn_no=102, traps=[_ball((14, 5))],
                           cells=_ROW_CELLS, walls=_ROW_WALLS))
    assert amap.ball_memory[0].crossing_banned is True
    assert amap.ball_memory[0].position == C(14, 5)


def test_ball_memory_reset_on_round_change():
    amap = ArenaMap()
    amap.update(make_arena(turn_no=100, traps=[_ball((5, 5))], cells=[(5, 5)]))
    amap.update(make_arena(turn_no=1, round_id="r2", cells=[(0, 0)]))
    assert amap.ball_memory == ()


def test_ball_memory_not_exported_to_snapshot():
    amap = ArenaMap()
    snapshot = amap.update(make_arena(turn_no=100, traps=[_ball((5, 5))],
                                      cells=[(5, 5)]))
    assert "ballMemory" not in snapshot


def test_ball_memory_is_readonly_tuple():
    amap = ArenaMap()
    amap.update(make_arena(turn_no=100, traps=[_ball((5, 5))], cells=[(5, 5)]))
    assert isinstance(amap.ball_memory, tuple)
    assert isinstance(amap.ball_memory[0], BallSighting)
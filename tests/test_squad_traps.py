"""Step 9 stationary traps and rolling balls in path planning (T36: corridors)."""

from src.domain.arena_map import ArenaMap
from src.domain.traps import ball_corridor, ball_swept_cells
from src.schemas import ArenaResponse, Coordinate
from src.strategies import SquadStrategy

_CORRIDOR = [(x, 5) for x in range(41)]
_ROOM = [(x, y) for x in range(21) for y in range(3, 8)]
# Две горизонтальные галереи (y=5, y=7) и вертикальный коридор шара (x=10).
_GRID = (
    [(x, 5) for x in range(21)]
    + [(x, 7) for x in range(21)]
    + [(10, y) for y in range(11)]
)


def _mouse(mid, x, y, facing="right", speed=5, coins=0, cheese=0, cooldown=0, hp=100):
    return {
        "id": mid, "position": [x, y], "facing": facing, "speed": speed, "hp": hp,
        "pocket": {"coins": coins, "cheese": cheese},
        "equipment": {"armor": 0, "belt": 0, "boots": 0, "cap": 0},
        "dashCooldown": cooldown,
    }


def _enemy(eid, x, y, facing="up", hp=100, seen_by=(), immunity=0):
    return {
        "id": eid, "position": [x, y], "facing": facing, "speed": 5, "hp": hp,
        "pocket": {"coins": 0, "cheese": 0},
        "equipment": {"armor": 0, "belt": 0, "boots": 0, "cap": 0},
        "seenBy": list(seen_by), "immunityTurns": immunity, "teamId": "t",
    }


def _squad(xs):
    return [_mouse(f"m{i}", x, 5) for i, x in enumerate(xs)]


def _squad_at(xs, y):
    return [_mouse(f"m{i}", x, y) for i, x in enumerate(xs)]


def _arena(mice, cells, turn, exit_cell, size=(41, 11), traps=(), enemies=()):
    return ArenaResponse.model_validate({
        "roundId": "r1", "turnNo": turn, "nextTurnIn": 1.5,
        "size": list(size) if size is not None else None,
        "mice": mice, "cells": [list(c) for c in cells],
        "evacuationCells": [list(exit_cell)], "traps": list(traps),
        "enemy": list(enemies),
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
    # Мыши ВНЕ коридорного ряда y=5: проверяют обход коридора, а не побег.
    traps = [{"position": [10, 5], "facing": "right", "type": "ball"}]
    arena = _arena(_squad_at([4, 3, 2, 1, 0], 4), _ROOM, turn=1, exit_cell=(20, 3), traps=traps)
    amap, strategy = ArenaMap(), SquadStrategy()
    amap.update(arena)
    cmds = strategy.decide(arena, amap)
    swept = ball_swept_cells(Coordinate(10, 5), "right", amap.walls, amap.cells, arena.size)
    corridor = ball_corridor(Coordinate(10, 5), "right", amap.walls, amap.cells, arena.size)
    assert swept
    for path in _paths(cmds):
        assert not (set(path) & swept)
        assert not (set(path) & corridor)  # весь коридор запрещён, не только заметание
    scout = next(c for c in cmds if c.mouse_id == "m0")
    assert scout.path  # обходит коридор, продолжает движение


def test_ball_bounce_sweeps_behind_start():
    # Ball at (18,5) rolling right hits the x=20 border and bounces back over (18,5).
    traps = [{"position": [18, 5], "facing": "right", "type": "ball"}]
    arena = _arena(_squad_at([4, 3, 2, 1, 0], 4), _ROOM, turn=1, exit_cell=(20, 3),
                   size=(21, 11), traps=traps)
    amap, strategy = ArenaMap(), SquadStrategy()
    amap.update(arena)
    cmds = strategy.decide(arena, amap)
    swept = ball_swept_cells(Coordinate(18, 5), "right", amap.walls, amap.cells, arena.size)
    assert Coordinate(18, 5) in swept  # bounce covers the start cell and behind
    for path in _paths(cmds):
        assert not (set(path) & swept)


# --- T36: коридор шара (R63/R64) -----------------------------------------

_BALL_UP = [{"position": [10, 9], "facing": "up", "type": "ball"}]


def _two_mice():
    return [_mouse("m0", 12, 7), _mouse("m1", 8, 7)]


def _seed_and_decide(arena1, arena2):
    amap, strategy = ArenaMap(), SquadStrategy()
    amap.update(arena1)
    strategy.decide(arena1, amap)
    amap.update(arena2)
    return amap, strategy, strategy.decide(arena2, amap)


def test_corridor_blocks_formation_routing():
    # Шар (10,5) right, коридор — ряд y=5 до границ карты; мыши в ряду y=4.
    traps = [{"position": [10, 5], "facing": "right", "type": "ball"}]
    arena = _arena(_squad_at([4, 3, 2, 1, 0], 4), _ROOM, turn=1,
                   exit_cell=(20, 3), traps=traps)
    amap, strategy = ArenaMap(), SquadStrategy()
    amap.update(arena)
    cmds = strategy.decide(arena, amap)
    corridor = ball_corridor(Coordinate(10, 5), "right", amap.walls, amap.cells, arena.size)
    for path in _paths(cmds):
        assert not (set(path) & corridor)
        assert path[-1] not in corridor


def test_remembered_ball_predicted_sweep_far_allows_crossing():
    # Шар наблюден на ходу 1 в (10,9) up; ход 2 вне обзора. Предсказание: 6 шагов
    # вверх от (10,9) → (10,3); заметание хода 2 — y0..3, далеко от пересечения y=7.
    arena1 = _arena(_two_mice(), _GRID, turn=1, exit_cell=(14, 7), size=(21, 11), traps=_BALL_UP)
    arena2 = _arena(_two_mice(), _GRID, turn=2, exit_cell=(14, 7), size=(21, 11))
    amap, strategy, cmds = _seed_and_decide(arena1, arena2)
    assert amap.ball_memory and amap.ball_memory[0].last_seen_turn == 1
    follower = next(c for c in cmds if c.mouse_id == "m1")
    assert follower.path, "ведомый должен пересечь коридор к следу разведчика"
    assert Coordinate(10, 7) in follower.path  # поперечное пересечение
    swept = {Coordinate(10, y) for y in range(0, 4)}
    assert not (set(follower.path) & swept)
    # изолированная коридорная клетка и запас 2
    corridor = ball_corridor(Coordinate(10, 9), "up", amap.walls, amap.cells, (21, 11))
    assert follower.path[-1] not in corridor
    assert follower.path[-2] not in corridor
    assert not any(a in corridor and b in corridor
                   for a, b in zip(follower.path, follower.path[1:]))


def test_remembered_ball_predicted_sweep_near_forbids_crossing():
    # Ход 7: 36 шагов от (10,9) up → (10,7); заметание y2..7 задевает пересечение y=7.
    arena1 = _arena(_two_mice(), _GRID, turn=1, exit_cell=(14, 7), size=(21, 11), traps=_BALL_UP)
    arena2 = _arena(_two_mice(), _GRID, turn=7, exit_cell=(14, 7), size=(21, 11))
    _, _, cmds = _seed_and_decide(arena1, arena2)
    swept = {Coordinate(10, y) for y in range(2, 8)}
    for path in _paths(cmds):
        assert not (set(path) & swept), "заметание предсказанного шара запрещено"
        assert Coordinate(10, 7) not in path


def test_unknown_corridor_cells_forbid_crossing():
    # Колонка известна лишь частично (y3..7) → fully_known ложен → транзита нет.
    cells = [(x, 5) for x in range(21)] + [(x, 7) for x in range(21)] + [(10, y) for y in range(3, 8)]
    arena = _arena(_two_mice(), cells, turn=1, exit_cell=(14, 7), size=(21, 11), traps=_BALL_UP)
    amap, strategy = ArenaMap(), SquadStrategy()
    amap.update(arena)
    cmds = strategy.decide(arena, amap)
    corridor = ball_corridor(Coordinate(10, 9), "up", amap.walls, amap.cells, (21, 11))
    follower = next((c for c in cmds if c.mouse_id == "m1"), None)
    if follower is not None and follower.path:
        assert not (set(follower.path) & corridor)


def test_crossing_banned_forbids_transit():
    # Несовместимое наблюдение хода 2 (10,8) ≠ предсказание из (10,5) up → липкий бан.
    ball1 = [{"position": [10, 5], "facing": "up", "type": "ball"}]
    ball2 = [{"position": [10, 8], "facing": "up", "type": "ball"}]
    arena1 = _arena(_two_mice(), _GRID, turn=1, exit_cell=(14, 7), size=(21, 11), traps=ball1)
    arena2 = _arena(_two_mice(), _GRID, turn=2, exit_cell=(14, 7), size=(21, 11), traps=ball2)
    amap, _, cmds = _seed_and_decide(arena1, arena2)
    assert amap.ball_memory[0].crossing_banned
    corridor = ball_corridor(Coordinate(10, 8), "up", amap.walls, amap.cells, (21, 11))
    for path in _paths(cmds):
        assert not (set(path) & corridor)


def test_margin_two_cells_after_crossing():
    # Цель следа (11,7) сразу за коридором: путь (9,7),(10,7),(11,7) обрезается до (9,7).
    arena1 = _arena([_mouse("m0", 11, 7), _mouse("m1", 8, 7)], _GRID, turn=1,
                    exit_cell=(13, 7), size=(21, 11), traps=_BALL_UP)
    arena2 = _arena([_mouse("m0", 11, 7), _mouse("m1", 8, 7)], _GRID, turn=2,
                    exit_cell=(13, 7), size=(21, 11))
    _, _, cmds = _seed_and_decide(arena1, arena2)
    follower = next(c for c in cmds if c.mouse_id == "m1")
    assert follower.path == (Coordinate(9, 7),)


def test_trim_end_corridor_rules():
    c = frozenset({Coordinate(10, 7)})
    allow = frozenset({Coordinate(10, 7)})
    # запас 2: финиш сразу за коридором обрезается, allow= не освобождает
    assert SquadStrategy._trim_end(
        (Coordinate(9, 7), Coordinate(10, 7), Coordinate(11, 7)),
        frozenset(), set(), {}, 1, allow=Coordinate(11, 7), corridor=c,
    ) == (Coordinate(9, 7),)
    # изолированный эвакуационный финиш на коридорной клетке разрешён
    assert SquadStrategy._trim_end(
        (Coordinate(9, 7), Coordinate(10, 7)),
        frozenset(), set(), {}, 1, corridor=c, corridor_allow=allow,
    ) == (Coordinate(9, 7), Coordinate(10, 7))
    # неизолированный финиш (предпоследняя в коридоре) обрезается
    assert SquadStrategy._trim_end(
        (Coordinate(9, 7), Coordinate(10, 7), Coordinate(10, 8)),
        frozenset(), set(), {}, 1, corridor=c | {Coordinate(10, 8)},
        corridor_allow=frozenset({Coordinate(10, 8)}),
    ) == (Coordinate(9, 7),)


def test_evac_finish_on_isolated_corridor_exit_cell():
    # Клетка эвакуации (10,7) в коридоре; заметание далеко (y0..3) → финиш разрешён.
    # Полный зал нужен, чтобы поле расстояний достигало мыши (прокси-источник).
    cells = _ROOM + [(10, y) for y in range(11)]
    arena1 = _arena([_mouse("m0", 8, 7, coins=3)], cells, turn=1,
                    exit_cell=(10, 7), size=(21, 11), traps=_BALL_UP)
    arena2 = _arena([_mouse("m0", 8, 7, coins=3)], cells, turn=2,
                    exit_cell=(10, 7), size=(21, 11))
    _, _, cmds = _seed_and_decide(arena1, arena2)
    scout = next(c for c in cmds if c.mouse_id == "m0")
    assert scout.path[-1] == Coordinate(10, 7)
    assert scout.path[-2] == Coordinate(9, 7)  # изолированная клетка коридора


def _combat_squad():
    return [
        _mouse("m0", 0, 3), _mouse("m1", 1, 3), _mouse("m2", 2, 3),
        _mouse("m3", 3, 3), _mouse("m4", 5, 7),
    ]


def test_dash_through_corridor_rejected():
    # Враг (12,7) за коридором: все подходы требуют пересечения → рывок запрещён.
    enemy = _enemy("e1", 12, 7, seen_by=["m4"])
    arena = _arena(_combat_squad(), _GRID, turn=1, exit_cell=(20, 7),
                   size=(21, 11), traps=_BALL_UP, enemies=[enemy])
    amap, strategy = ArenaMap(), SquadStrategy()
    amap.update(arena)
    cmds = strategy.decide(arena, amap)
    tank = next((c for c in cmds if c.mouse_id == "m4"), None)
    assert tank is None or tank.target is None


def test_dash_enemy_in_corridor_stop_outside_allowed():
    # Враг (10,7) В коридоре, подход (9,7) вне: замыкающая клетка цели не считается.
    enemy = _enemy("e1", 10, 7, seen_by=["m4"])
    arena = _arena(_combat_squad(), _GRID, turn=1, exit_cell=(20, 7),
                   size=(21, 11), traps=_BALL_UP, enemies=[enemy])
    amap, strategy = ArenaMap(), SquadStrategy()
    amap.update(arena)
    cmds = strategy.decide(arena, amap)
    tank = next(c for c in cmds if c.mouse_id == "m4")
    assert tank.target == "e1"
    assert tank.path[-1] == Coordinate(10, 7)
    assert tank.path[-2] == Coordinate(9, 7)


def test_dash_single_cell_stop_in_corridor_rejected():
    # Танк (10,6) в коридоре, враг (10,7) прямо перед головой: остановка = текущая
    # позиция в коридоре → рывок из одной клетки отбраковывается.
    mice = _combat_squad()
    mice[4] = _mouse("m4", 10, 6, facing="down")
    enemy = _enemy("e1", 10, 7, seen_by=["m4"])
    arena = _arena(mice, _GRID, turn=1, exit_cell=(20, 7),
                   size=(21, 11), traps=_BALL_UP, enemies=[enemy])
    amap, strategy = ArenaMap(), SquadStrategy()
    amap.update(arena)
    cmds = strategy.decide(arena, amap)
    tank = next((c for c in cmds if c.mouse_id == "m4"), None)
    assert tank is None or tank.target is None


def test_size_unknown_without_walls_forbids_crossing():
    # size=None, коридор до экстремума известных клеток, стены нет → fully_known ложен.
    arena = _arena(_two_mice(), _GRID, turn=1, exit_cell=(14, 7), size=None, traps=_BALL_UP)
    amap, strategy = ArenaMap(), SquadStrategy()
    amap.update(arena)
    cmds = strategy.decide(arena, amap)
    corridor = ball_corridor(Coordinate(10, 9), "up", amap.walls, amap.cells, None)
    for path in _paths(cmds):
        assert not (set(path) & corridor)


def test_teleport_entrance_in_corridor_resets_pending():
    arena1 = _arena([_mouse("m0", 8, 7), _mouse("m1", 6, 7)], _GRID, turn=1,
                    exit_cell=(20, 7), size=(21, 11), traps=_BALL_UP)
    amap, strategy = ArenaMap(), SquadStrategy()
    amap.update(arena1)
    strategy.decide(arena1, amap)
    # Прошлый ход разведчика: путь через вход (10,7), телепорт на (15,7).
    strategy._last_paths = {"m0": (Coordinate(9, 7), Coordinate(10, 7))}
    strategy._last_starts = {"m0": Coordinate(8, 7)}
    arena2 = ArenaResponse.model_validate({
        "roundId": "r1", "turnNo": 2, "nextTurnIn": 1.5, "size": [21, 11],
        "mice": [_mouse("m0", 15, 7), _mouse("m1", 6, 7)],
        "cells": [list(c) for c in _GRID], "evacuationCells": [[20, 7]],
        "moves": [{
            "mouseId": "m0", "requested": 2, "steps": 2, "completed": False,
            "reason": "teleport", "position": [15, 7], "action": "move", "alive": True,
        }],
    })
    amap.update(arena2, strategy._last_paths, strategy._last_starts)
    cmds = strategy.decide(arena2, amap)
    assert not strategy._teleport_pending  # вход в коридоре недостижим → pending сброшен
    for path in _paths(cmds):
        assert path[-1] != Coordinate(10, 7)


# --- T37: побег из коридора (R65) ----------------------------------------


def test_escape_perpendicular_with_margin():
    # Планировщик побега: мышь (10,7) в коридоре, шар далеко (заметание y0..3).
    # Ближайший выход с запасом 2 — поперёк галереи y=7: ((9,7),(8,7)).
    from src.strategies.pathfinding import bfs
    arena1 = _arena([_mouse("m0", 10, 7)], _GRID, turn=1, exit_cell=(20, 5),
                    size=(21, 11), traps=_BALL_UP)
    arena2 = _arena([_mouse("m0", 10, 7)], _GRID, turn=2, exit_cell=(20, 5),
                    size=(21, 11))
    amap, strat, _ = _seed_and_decide(arena1, arena2)
    balls = strat._ball_context(arena2, amap, amap.cells, amap.walls, strat._blocked, 2)
    base = amap.cells - strat._blocked - balls.corridor
    allowed = base | {Coordinate(10, 7)}
    dist, parent = bfs(Coordinate(10, 7), (allowed | balls.escape) - balls.swept)
    path = strat._plan_escape(arena2.mice[0], 5, dist, parent, balls)
    assert path == (Coordinate(9, 7), Coordinate(8, 7))
    corridor = balls.corridor
    assert path[-1] not in corridor and path[-2] not in corridor
    assert not (set(path) & balls.swept)


def test_escape_along_width_one_corridor():
    # Коридор шириной 1 (ряд y=5), поперечных выходов нет; шар (20,5) right,
    # заметание x20..26. Мышь (15,5) бежит вдоль от шара к (0,5), скорость 5.
    traps = [{"position": [20, 5], "facing": "right", "type": "ball"}]
    arena = _arena([_mouse("m0", 15, 5)], _CORRIDOR, turn=1, exit_cell=(40, 5),
                   traps=traps)
    amap, strategy = ArenaMap(), SquadStrategy()
    amap.update(arena)
    cmds = strategy.decide(arena, amap)
    scout = next(c for c in cmds if c.mouse_id == "m0")
    assert scout.path == tuple(Coordinate(x, 5) for x in (14, 13, 12, 11, 10))
    swept = ball_swept_cells(Coordinate(20, 5), "right", amap.walls, amap.cells, arena.size)
    assert not (set(scout.path) & swept)


def test_escape_overrides_heal():
    # HP 30 + сыр в коридоре: лечение стационарно, побег приоритетнее.
    arena1 = _arena([_mouse("m0", 10, 7, cheese=1, hp=30)], _GRID, turn=1,
                    exit_cell=(20, 5), size=(21, 11), traps=_BALL_UP)
    arena2 = _arena([_mouse("m0", 10, 7, cheese=1, hp=30)], _GRID, turn=2,
                    exit_cell=(20, 5), size=(21, 11))
    _, _, cmds = _seed_and_decide(arena1, arena2)
    scout = next(c for c in cmds if c.mouse_id == "m0")
    assert scout.heal is None and scout.path
    assert scout.path[-1] not in ball_corridor(
        Coordinate(10, 9), "up", frozenset(),
        frozenset(Coordinate(*c) for c in _GRID), (21, 11))


def test_escape_overrides_scan_for_follower():
    # Группа в осмотре (истинный тупик): ведомый skip_formation без команды слоя
    # получает побег, а не поворот. Тупик форсируется подменой _plan_scout.
    mice = [_mouse("m0", 10, 7, coins=1), _mouse("m1", 10, 6, coins=1)]
    arena1 = _arena(mice, _GRID, turn=1, exit_cell=(20, 5), size=(21, 11), traps=_BALL_UP)
    arena2 = _arena(mice, _GRID, turn=2, exit_cell=(20, 5), size=(21, 11))
    amap, strat, _ = _seed_and_decide(arena1, arena2)
    strat._plan_scout = lambda *a, **k: (None, True)
    cmds = strat.decide(arena2, amap)
    follower = next(c for c in cmds if c.mouse_id == "m1")
    assert follower.path and follower.facing is None
    balls = strat._ball_context(arena2, amap, amap.cells, amap.walls, strat._blocked, 2)
    assert follower.path[-1] not in balls.corridor
    assert follower.path[-2] not in balls.corridor


def test_start_in_swept_keeps_normal_layers():
    # Старт (10,7) в заметании видимого шара (10,9) up (y3..9): побега нет,
    # обычные слои — лечение сохраняется.
    arena = _arena([_mouse("m0", 10, 7, cheese=1, hp=30)], _GRID, turn=1,
                   exit_cell=(20, 5), size=(21, 11), traps=_BALL_UP)
    amap, strategy = ArenaMap(), SquadStrategy()
    amap.update(arena)
    cmds = strategy.decide(arena, amap)
    scout = next(c for c in cmds if c.mouse_id == "m0")
    assert scout.heal == 1 and not scout.path


def test_layer_movement_outside_corridor_accepted():
    # Выход (20,7) справа: градиент ведёт вправо вдоль галереи — команда слоя
    # валидна (финиш вне коридора с запасом) и не заменяется побегом влево.
    arena1 = _arena([_mouse("m0", 10, 7)], _GRID, turn=1, exit_cell=(20, 7),
                    size=(21, 11), traps=_BALL_UP)
    arena2 = _arena([_mouse("m0", 10, 7)], _GRID, turn=2, exit_cell=(20, 7),
                    size=(21, 11))
    _, _, cmds = _seed_and_decide(arena1, arena2)
    scout = next(c for c in cmds if c.mouse_id == "m0")
    assert scout.path[0] == Coordinate(11, 7)
    assert scout.path[-1] == Coordinate(15, 7)


def test_stuck_trim_breaks_margin_replaced_by_escape():
    # (12,7) неизвестна; путь слоя ((11,7),(12,7)) обрезается stuck-правилом до
    # ((11,7),) — запас 2 сломан (старт в коридоре) → побег.
    cells = [c for c in _GRID if c != (12, 7)]
    arena1 = _arena([_mouse("m0", 10, 7, coins=1)], cells, turn=1, exit_cell=(20, 7),
                    size=(21, 11), traps=_BALL_UP)
    amap, strategy = ArenaMap(), SquadStrategy()
    amap.update(arena1)
    strategy.decide(arena1, amap)
    strategy._last_paths = {"m0": (Coordinate(11, 7),)}
    arena2 = ArenaResponse.model_validate({
        "roundId": "r1", "turnNo": 2, "nextTurnIn": 1.5, "size": [21, 11],
        "mice": [_mouse("m0", 10, 7, coins=1)], "cells": [list(c) for c in cells],
        "evacuationCells": [[20, 7]],
        "moves": [{
            "mouseId": "m0", "requested": 1, "steps": 0, "completed": False,
            "reason": "collision", "position": [10, 7], "action": "move", "alive": True,
        }],
    })
    amap.update(arena2, strategy._last_paths, {"m0": Coordinate(10, 7)})
    cmds = strategy.decide(arena2, amap)
    scout = next(c for c in cmds if c.mouse_id == "m0")
    assert scout.path == (Coordinate(9, 7), Coordinate(8, 7))


def test_escape_move_valid_rules():
    corridor = frozenset({Coordinate(10, y) for y in range(11)})
    swept = frozenset({Coordinate(10, y) for y in range(0, 4)})
    exit_cells = frozenset({Coordinate(10, 7)})
    start = Coordinate(10, 6)
    valid = SquadStrategy._escape_move_valid
    # финиш вне коридора с запасом 2
    assert valid((Coordinate(9, 7), Coordinate(8, 7)), start, corridor, swept, exit_cells)
    # изолированный эвакуационный финиш на коридорной клетке эвакуации
    assert valid((Coordinate(9, 7), Coordinate(10, 7)), start, corridor, swept, exit_cells)
    # len 1 вне коридора: укорочение оставит мышь в коридоре
    assert not valid((Coordinate(9, 7),), start, corridor, swept, exit_cells)
    # неизолированный эвакуационный финиш
    assert not valid((Coordinate(10, 7),), start, corridor, swept, exit_cells)
    # финиш в коридоре не на клетке эвакуации
    assert not valid((Coordinate(10, 5),), start, corridor, swept, exit_cells)
    # пересечение заметания (клетка (10,3) в заметании y0..3)
    assert not valid((Coordinate(10, 3), Coordinate(9, 3), Coordinate(8, 3)),
                     start, corridor, swept, exit_cells)
    # старт в заметании
    assert not valid((Coordinate(9, 7), Coordinate(8, 7)),
                     Coordinate(10, 3), corridor, swept, exit_cells)

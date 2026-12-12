"""Ball sweep simulation, corridor geometry and stationary trap cycle (spec §8)."""

from src.domain.traps import (
    ball_corridor,
    ball_swept_cells,
    can_stop,
    corridor_fully_known,
    is_active,
    is_dormant,
    predict_ball_position,
    reactivation_turn,
)
from src.schemas import Coordinate as C


def test_ball_straight_six_steps():
    known = {C(x, 5) for x in range(5, 12)}
    swept = ball_swept_cells(C(5, 5), "right", set(), known, (20, 20))
    assert swept == {C(x, 5) for x in range(5, 12)}


def test_ball_bounces_off_known_wall():
    known = {C(x, 5) for x in range(2, 8)}
    swept = ball_swept_cells(C(6, 5), "right", {C(8, 5)}, known, (20, 20))
    # 6 шагов: (7,5), отскок, (6,5), (5,5), (4,5), (3,5), (2,5)
    assert swept == {C(x, 5) for x in range(2, 8)}


def test_ball_bounces_off_map_border():
    known = {C(x, 5) for x in range(4, 10)}
    swept = ball_swept_cells(C(8, 5), "right", set(), known, (10, 10))
    assert swept == {C(x, 5) for x in range(4, 10)}


def test_ball_unknown_ahead_extends_backward():
    known = {C(5, 5), C(6, 5)}
    swept = ball_swept_cells(C(5, 5), "right", set(), known, (20, 20))
    # 6 вперёд (до 11) + 6 назад (до границы 0)
    assert swept == {C(x, 5) for x in range(0, 12)}


def test_ball_backward_extension_bounded_by_wall():
    known = {C(5, 5), C(6, 5)}
    swept = ball_swept_cells(C(5, 5), "right", {C(3, 5)}, known, (20, 20))
    assert swept == {C(x, 5) for x in range(4, 12)}


def test_ball_unknown_facing_only_start():
    assert ball_swept_cells(C(5, 5), "sideways", set(), set(), (20, 20)) == {C(5, 5)}


def test_trap_cycle_window():
    assert reactivation_turn(10) == 16
    assert not is_active(10, 15)
    assert is_active(10, 16)
    assert is_dormant(10, 10)
    assert is_dormant(10, 15)
    assert not is_dormant(10, 16)
    assert not is_dormant(10, 9)


def test_stop_safe_until_turn_before_reactivation():
    assert can_stop(10, 14)  # N+4: следующий ход ещё неактивен
    assert not can_stop(10, 15)  # N+5: на N+6 ловушка сработает под мышью


# --- ball corridor (R62) --------------------------------------------------


def test_corridor_both_directions_to_walls():
    known = {C(x, 5) for x in range(3, 9)}
    walls = {C(2, 5), C(9, 5)}
    # facing вправо, но опасны обе стороны: шар отскакивает
    corridor = ball_corridor(C(5, 5), "right", walls, known, (20, 20))
    assert corridor == {C(x, 5) for x in range(3, 9)}
    assert ball_corridor(C(5, 5), "left", walls, known, (20, 20)) == corridor


def test_corridor_to_map_borders():
    known = {C(x, 5) for x in range(10)} | {C(5, y) for y in range(10)}
    horizontal = ball_corridor(C(8, 5), "right", set(), known, (10, 10))
    assert horizontal == {C(x, 5) for x in range(10)}
    vertical = ball_corridor(C(5, 8), "down", set(), known, (10, 10))
    assert vertical == {C(5, y) for y in range(10)}


def test_corridor_through_unknown_cells():
    known = {C(5, 5), C(6, 5)}
    walls = {C(2, 5), C(9, 5)}
    # клетки 3,4,7,8 неизвестны, но коридор продолжается до стен
    corridor = ball_corridor(C(5, 5), "right", walls, known, (20, 20))
    assert corridor == {C(x, 5) for x in range(3, 9)}


def test_corridor_size_none_to_known_extremum():
    known = {C(x, 5) for x in range(3, 10)}
    corridor = ball_corridor(C(5, 5), "right", set(), known, None)
    # назад до min=3, вперёд до max=9 (экстремум по каждому направлению)
    assert corridor == {C(x, 5) for x in range(3, 10)}


def test_corridor_size_none_extremum_along_axis_only():
    known = {C(x, 5) for x in range(4, 8)} | {C(x, 6) for x in range(0, 21)}
    corridor = ball_corridor(C(5, 5), "right", set(), known, None)
    # соседняя строка не расширяет коридор своей оси
    assert corridor == {C(x, 5) for x in range(4, 8)}


def test_corridor_size_none_stops_at_wall():
    known = {C(x, 5) for x in range(3, 9)}
    walls = {C(2, 5), C(9, 5)}
    corridor = ball_corridor(C(5, 5), "right", walls, known, None)
    assert corridor == {C(x, 5) for x in range(3, 9)}


def test_corridor_unknown_facing_only_cell():
    assert ball_corridor(C(5, 5), "sideways", set(), set(), (20, 20)) == {C(5, 5)}
    assert ball_corridor(C(5, 5), "", set(), set(), None) == {C(5, 5)}


# --- ball position prediction (R64) ---------------------------------------


def test_predict_straight_six_steps():
    walls = {C(0, 5), C(10, 5)}
    # ход наблюдения K=10, текущий N=11: 6·(N−K) = 6 шагов
    assert predict_ball_position(C(2, 5), "right", 6, walls, (12, 12)) == C(8, 5)


def test_predict_bounce_reverses_direction():
    walls = {C(0, 5), C(10, 5)}
    # 12 шагов: 2→9 (7 шагов), отскок, 9→4 (5 шагов)
    assert predict_ball_position(C(2, 5), "right", 12, walls, (12, 12)) == C(4, 5)
    # короткий отскок: 8→7 (отскок от стены 9), 7→6
    assert predict_ball_position(C(8, 5), "right", 2, {C(9, 5)}, (12, 12)) == C(6, 5)


def test_predict_border_bounce():
    # граница карты x=10: 8→9, отскок, 9→8, 8→7
    assert predict_ball_position(C(8, 5), "right", 3, set(), (10, 10)) == C(7, 5)


def test_predict_unknown_facing_unchanged():
    assert predict_ball_position(C(5, 5), "sideways", 100, set(), (20, 20)) == C(5, 5)
    assert predict_ball_position(C(5, 5), "", 100, set(), None) == C(5, 5)


def test_predict_zero_steps():
    assert predict_ball_position(C(5, 5), "right", 0, set(), (20, 20)) == C(5, 5)


def test_corridor_fully_known_walled_both_ends():
    known = {C(x, 5) for x in range(2, 9)}
    walls = {C(1, 5), C(9, 5)}
    assert corridor_fully_known(C(5, 5), "right", walls, known, (20, 20))
    vertical = {C(5, y) for y in range(2, 9)}
    assert corridor_fully_known(C(5, 5), "down", {C(5, 1), C(5, 9)}, vertical, (20, 20))


def test_corridor_fully_known_border_and_wall_ends():
    known = {C(x, 5) for x in range(0, 9)}
    assert corridor_fully_known(C(5, 5), "right", {C(9, 5)}, known, (10, 10))
    assert corridor_fully_known(
        C(5, 5), "right", set(), {C(x, 5) for x in range(10)}, (10, 10)
    )


def test_corridor_fully_known_unknown_cell_false():
    known = {C(x, 5) for x in range(2, 6)}
    assert not corridor_fully_known(C(5, 5), "right", {C(1, 5)}, known, (20, 20))


def test_corridor_fully_known_size_none_no_wall_false():
    known = {C(x, 5) for x in range(2, 9)}
    assert not corridor_fully_known(C(5, 5), "right", {C(1, 5)}, known, None)


def test_corridor_fully_known_size_none_walled_true():
    known = {C(x, 5) for x in range(2, 9)}
    assert corridor_fully_known(C(5, 5), "right", {C(1, 5), C(9, 5)}, known, None)


def test_corridor_fully_known_unknown_facing_false():
    assert not corridor_fully_known(C(5, 5), "", set(), {C(5, 5)}, (20, 20))
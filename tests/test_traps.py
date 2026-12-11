"""Ball sweep simulation and stationary trap cycle (spec §8)."""

from src.domain.traps import (
    ball_swept_cells,
    can_stop,
    is_active,
    is_dormant,
    reactivation_turn,
)
from src.schemas import Coordinate as C


def test_ball_straight_four_steps():
    known = {C(x, 5) for x in range(5, 10)}
    swept = ball_swept_cells(C(5, 5), "right", set(), known, (20, 20))
    assert swept == {C(x, 5) for x in range(5, 10)}


def test_ball_bounces_off_known_wall():
    known = {C(x, 5) for x in range(3, 8)}
    swept = ball_swept_cells(C(6, 5), "right", {C(8, 5)}, known, (20, 20))
    # 4 шага: (7,5), отскок, (6,5), (5,5), (4,5)
    assert swept == {C(4, 5), C(5, 5), C(6, 5), C(7, 5)}


def test_ball_bounces_off_map_border():
    known = {C(x, 5) for x in range(6, 10)}
    swept = ball_swept_cells(C(8, 5), "right", set(), known, (10, 10))
    assert swept == {C(6, 5), C(7, 5), C(8, 5), C(9, 5)}


def test_ball_unknown_ahead_extends_backward():
    known = {C(5, 5), C(6, 5)}
    swept = ball_swept_cells(C(5, 5), "right", set(), known, (20, 20))
    assert swept == {C(x, 5) for x in range(1, 10)}


def test_ball_backward_extension_bounded_by_wall():
    known = {C(5, 5), C(6, 5)}
    swept = ball_swept_cells(C(5, 5), "right", {C(3, 5)}, known, (20, 20))
    assert swept == {C(x, 5) for x in range(4, 10)}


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
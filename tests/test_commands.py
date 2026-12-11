"""MouseCommand payloads per Swagger and dash path validation boundaries."""

import pytest

from src.commands import MouseCommand, validate_dash
from src.schemas import Coordinate


def c(x: int, y: int) -> Coordinate:
    return Coordinate(x, y)


class TestPayloads:
    def test_heal(self) -> None:
        assert MouseCommand("mouse-1", heal=1).to_payload() == {"id": "mouse-1", "heal": 1}

    def test_move(self) -> None:
        command = MouseCommand("mouse-2", path=(c(10, 5), c(11, 5)))
        assert command.to_payload() == {"id": "mouse-2", "path": [[10, 5], [11, 5]]}

    def test_turn(self) -> None:
        assert MouseCommand("mouse-3", facing="left").to_payload() == {
            "id": "mouse-3", "facing": "left"
        }

    def test_dash_with_boost(self) -> None:
        command = MouseCommand(
            "mouse-4", path=(c(20, 7), c(21, 7)), target="enemy-1", boost=True
        )
        assert command.to_payload() == {
            "id": "mouse-4", "path": [[20, 7], [21, 7]],
            "target": "enemy-1", "boost": True,
        }

    def test_dash_without_boost_omits_flag(self) -> None:
        command = MouseCommand("m", path=(c(1, 0),), target="e")
        assert command.to_payload() == {"id": "m", "path": [[1, 0]], "target": "e"}

    def test_wait(self) -> None:
        assert MouseCommand("m").to_payload() == {"id": "m"}


class TestInvalidCombinations:
    @pytest.mark.parametrize(
        "kwargs",
        [
            {"heal": 0},
            {"heal": -1},
            {"heal": 1, "path": (c(1, 0),)},
            {"heal": 1, "facing": "up"},
            {"heal": 1, "target": "e", "path": (c(1, 0),)},
            {"target": "e"},
            {"boost": True},
            {"boost": True, "path": (c(1, 0),)},
            {"path": (c(1, 0),), "facing": "up"},
            {"facing": "north"},
        ],
    )
    def test_rejected(self, kwargs: dict) -> None:
        with pytest.raises(ValueError):
            MouseCommand("m", **kwargs)


class TestValidateDash:
    def test_range_exactly_steps_before_target(self) -> None:
        validate_dash(c(0, 0), (c(1, 0), c(2, 0), c(3, 0)), "right", dash_range=2)

    def test_range_exceeded(self) -> None:
        with pytest.raises(ValueError, match="exceeds range"):
            validate_dash(c(0, 0), (c(1, 0), c(2, 0), c(3, 0)), "right", dash_range=1)

    def test_target_already_ahead_single_cell(self) -> None:
        validate_dash(c(0, 0), (c(1, 0),), "right", dash_range=0)

    def test_facing_mismatch(self) -> None:
        with pytest.raises(ValueError, match="facing"):
            validate_dash(c(0, 0), (c(1, 0), c(2, 0)), "up", dash_range=8)

    def test_single_cell_facing_mismatch(self) -> None:
        with pytest.raises(ValueError, match="facing"):
            validate_dash(c(0, 0), (c(1, 0),), "up", dash_range=8)

    def test_gap_rejected(self) -> None:
        with pytest.raises(ValueError, match="side-adjacent"):
            validate_dash(c(0, 0), (c(1, 0), c(3, 0)), "right", dash_range=8)

    def test_diagonal_rejected(self) -> None:
        with pytest.raises(ValueError, match="side-adjacent"):
            validate_dash(c(0, 0), (c(1, 1),), "right", dash_range=8)

    def test_empty_path_rejected(self) -> None:
        with pytest.raises(ValueError, match="at least"):
            validate_dash(c(0, 0), (), "right", dash_range=8)

    def test_unknown_facing_rejected(self) -> None:
        with pytest.raises(ValueError, match="facing"):
            validate_dash(c(0, 0), (c(1, 0),), None, dash_range=8)

    def test_winding_path_last_step_along_facing(self) -> None:
        path = (c(0, 1), c(1, 1), c(1, 0), c(2, 0))
        validate_dash(c(0, 0), path, "right", dash_range=3)

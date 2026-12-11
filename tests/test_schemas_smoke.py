"""Every captured arena snapshot must parse with the response models (offline)."""

import json
from pathlib import Path

import pytest

from src.schemas import ArenaResponse, LogEntry

FIXTURES = Path(__file__).parent / "fixtures"
ARENA_FILES = sorted(FIXTURES.glob("arena_*.json"))


@pytest.mark.parametrize("path", ARENA_FILES, ids=lambda p: p.stem)
def test_arena_snapshot_parses(path: Path) -> None:
    arena = ArenaResponse.model_validate(json.loads(path.read_text()))
    assert arena.round_id
    assert arena.turn_no >= 0
    assert arena.next_turn_in > 0


def test_logs_sample_parses() -> None:
    entries = [
        LogEntry.model_validate(item)
        for item in json.loads((FIXTURES / "logs_sample.json").read_text())
    ]
    assert entries
    assert all(entry.time and entry.message for entry in entries)

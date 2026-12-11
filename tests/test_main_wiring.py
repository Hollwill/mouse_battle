"""run_loop passes last turn's paths/starts into ArenaMap and feeds it logs."""

import json
from pathlib import Path

import pytest

import main
from src.commands import MouseCommand
from src.domain.arena_map import ArenaMap
from src.schemas import ArenaResponse, Coordinate, MoveResponse
from src.strategies import ExploreStrategy, SquadStrategy, Strategy

FIXTURE = Path(__file__).parent / "fixtures" / "arena_0281.json"


class StopLoop(Exception):
    pass


class FakeClient:
    def __init__(self, arenas):
        self.arenas = list(arenas)
        self.move_calls = []

    def get_arena(self):
        if not self.arenas:
            raise StopLoop
        return self.arenas.pop(0)

    def move(self, round_id, turn_no, mice, *, recall=False):
        self.move_calls.append((round_id, turn_no, mice, recall))
        return MoveResponse(code=0, errors=[])

    def get_logs(self):
        return []


class StubStrategy(Strategy):
    def decide(self, arena, arena_map):
        mouse = arena.mice[0]
        step = Coordinate(mouse.position.x + 1, mouse.position.y)
        return [MouseCommand(mouse.id, path=(step,))]


class RecallStrategy(Strategy):
    @property
    def recall_requested(self):
        return True

    def decide(self, arena, arena_map):
        return []


class SpyMap(ArenaMap):
    created: list["SpyMap"] = []

    def __init__(self):
        super().__init__()
        self.update_calls = []
        self.absorb_calls = []
        SpyMap.created.append(self)

    def update(self, arena, last_paths={}, last_starts={}):
        self.update_calls.append((arena.turn_no, dict(last_paths), dict(last_starts)))
        return super().update(arena, last_paths, last_starts)

    def absorb_logs(self, entries, event_turn):
        self.absorb_calls.append((len(entries), event_turn))
        return super().absorb_logs(entries, event_turn)


def test_run_loop_wiring(monkeypatch):
    base = json.loads(FIXTURE.read_text())
    arenas = [
        ArenaResponse.model_validate(dict(base, turnNo=turn, nextTurnIn=0.01))
        for turn in (281, 282, 283)
    ]
    client = FakeClient(arenas)
    SpyMap.created.clear()
    monkeypatch.setattr(main, "ArenaMap", SpyMap)
    monkeypatch.setattr(main, "write_map_snapshot", lambda path, snapshot: None)
    monkeypatch.setattr(main.time, "sleep", lambda seconds: None)

    with pytest.raises(StopLoop):
        main.run_loop(client, StubStrategy())

    spy = SpyMap.created[0]
    mouse = arenas[0].mice[0]
    expected_path = (Coordinate(mouse.position.x + 1, mouse.position.y),)

    assert spy.update_calls[0][1] == {}
    assert spy.update_calls[0][2] == {}
    assert spy.update_calls[1][1] == {mouse.id: expected_path}
    assert spy.update_calls[1][2] == {mouse.id: mouse.position}
    assert spy.update_calls[2][1] == {mouse.id: expected_path}
    assert [call[1] for call in spy.absorb_calls] == [280, 281, 282]
    assert len(client.move_calls) == 3


def test_make_strategy_selection(monkeypatch):
    monkeypatch.delenv("DATS_STRATEGY", raising=False)
    assert isinstance(main._make_strategy(), SquadStrategy)
    monkeypatch.setenv("DATS_STRATEGY", "explore")
    assert isinstance(main._make_strategy(), ExploreStrategy)
    monkeypatch.setenv("DATS_STRATEGY", " EXPLORE ")
    assert isinstance(main._make_strategy(), ExploreStrategy)
    monkeypatch.setenv("DATS_STRATEGY", "bogus")
    with pytest.raises(ValueError, match="DATS_STRATEGY"):
        main._make_strategy()


def test_recall_flag_reaches_client(monkeypatch):
    base = json.loads(FIXTURE.read_text())
    arenas = [
        ArenaResponse.model_validate(dict(base, turnNo=281, nextTurnIn=0.01)),
        ArenaResponse.model_validate(dict(base, turnNo=282, nextTurnIn=0.01)),
    ]
    client = FakeClient(arenas)
    monkeypatch.setattr(main, "ArenaMap", SpyMap)
    monkeypatch.setattr(main, "write_map_snapshot", lambda path, snapshot: None)
    monkeypatch.setattr(main.time, "sleep", lambda seconds: None)

    with pytest.raises(StopLoop):
        main.run_loop(client, RecallStrategy())

    # Recall skips mouse actions: empty mice list, request-level flag set.
    assert client.move_calls == [
        ("18520-fa89b5", 281, [], True),
        ("18520-fa89b5", 282, [], True),
    ]
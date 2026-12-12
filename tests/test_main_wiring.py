"""run_loop passes last turn's paths/starts into ArenaMap and feeds it logs."""

import json
from pathlib import Path

import pytest

import main
from src.commands import MouseCommand
from src.domain.arena_map import ArenaMap
from src.schemas import ArenaResponse, Coordinate, LogEntry, MoveResponse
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


class LogClient(FakeClient):
    def get_logs(self):
        return [
            LogEntry(
                time="2026-12-11T10:00:00Z",
                message="mouse m1 fell into a hatch at [7 8]",
            )
        ]


class ScriptedStrategy(Strategy):
    """Выдаёт заранее заданные команды по ходам; дальше — пустой план."""

    def __init__(self, script):
        self.script = list(script)

    def decide(self, arena, arena_map):
        return self.script.pop(0) if self.script else []


def wiring_mouse(mouse_id, x, y):
    return {
        "id": mouse_id,
        "position": [x, y],
        "facing": "right",
        "hp": 100,
        "speed": 5,
    }


def wiring_arena(turn_no, mice, moves=(), round_id="r1"):
    return ArenaResponse.model_validate(
        {
            "roundId": round_id,
            "turnNo": turn_no,
            "nextTurnIn": 0.01,
            "size": [40, 40],
            "mice": mice,
            "moves": list(moves),
        }
    )


def wiring_move(
    mouse_id, steps, position, action="move", requested=None, reason=None, alive=True
):
    move = {
        "mouseId": mouse_id,
        "action": action,
        "requested": steps if requested is None else requested,
        "steps": steps,
        "completed": reason is None,
        "position": list(position),
        "alive": alive,
        "facing": "right",
    }
    if reason is not None:
        move["reason"] = reason
    return move


def run_scripted(monkeypatch, arenas, strategy):
    client = FakeClient(arenas)
    snapshots = []
    monkeypatch.setattr(main, "ArenaMap", SpyMap)
    monkeypatch.setattr(
        main, "write_map_snapshot", lambda path, snapshot: snapshots.append(snapshot)
    )
    monkeypatch.setattr(main.time, "sleep", lambda seconds: None)
    with pytest.raises(StopLoop):
        main.run_loop(client, strategy)
    return snapshots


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


def test_trap_memory_in_snapshot(monkeypatch):
    base = json.loads(FIXTURE.read_text())
    mouse_id = base["mice"][0]["id"]
    teleport_move = {
        "mouseId": mouse_id,
        "action": "move",
        "requested": 1,
        "steps": 1,
        "completed": False,
        "reason": "teleport",
        "alive": True,
        "position": [9, 9],
        "facing": "up",
    }
    arenas = [
        ArenaResponse.model_validate(dict(base, turnNo=281, nextTurnIn=0.01)),
        ArenaResponse.model_validate(
            dict(base, turnNo=282, nextTurnIn=0.01, moves=[teleport_move])
        ),
    ]
    client = LogClient(arenas)
    snapshots = []
    monkeypatch.setattr(main, "ArenaMap", SpyMap)
    monkeypatch.setattr(
        main, "write_map_snapshot", lambda path, snapshot: snapshots.append(snapshot)
    )
    monkeypatch.setattr(main.time, "sleep", lambda seconds: None)

    with pytest.raises(StopLoop):
        main.run_loop(client, StubStrategy())

    # Журнальная запись того же хода должна попасть в снимок: поле добавляется
    # после absorb_logs, а не внутри ArenaMap.update.
    assert snapshots[0]["trapMemory"] == [
        {"position": [7, 8], "type": "hatch", "firedTurn": 280}
    ]
    # Вход телепорта — исполненный шаг прошлого хода (StubStrategy: x+1).
    entrance = [base["mice"][0]["position"][0] + 1, base["mice"][0]["position"][1]]
    assert snapshots[1]["trapMemory"] == [
        {"position": [7, 8], "type": "hatch", "firedTurn": 280},
        {"position": entrance, "type": "teleport", "firedTurn": 281},
    ]


def test_no_trap_memory_field_when_empty(monkeypatch):
    base = json.loads(FIXTURE.read_text())
    arenas = [
        ArenaResponse.model_validate(dict(base, turnNo=turn, nextTurnIn=0.01))
        for turn in (281, 282)
    ]
    client = FakeClient(arenas)
    snapshots = []
    monkeypatch.setattr(main, "ArenaMap", SpyMap)
    monkeypatch.setattr(
        main, "write_map_snapshot", lambda path, snapshot: snapshots.append(snapshot)
    )
    monkeypatch.setattr(main.time, "sleep", lambda seconds: None)

    with pytest.raises(StopLoop):
        main.run_loop(client, StubStrategy())

    assert len(snapshots) == 2
    assert all("trapMemory" not in snapshot for snapshot in snapshots)


def test_mouse_numbers_in_snapshot(monkeypatch):
    base = json.loads(FIXTURE.read_text())
    ids = [m["id"] for m in base["mice"]]
    arenas = [
        ArenaResponse.model_validate(dict(base, turnNo=281, nextTurnIn=0.01)),
        # последняя мышь выбыла: номер выживших не сдвигается
        ArenaResponse.model_validate(
            dict(base, turnNo=282, nextTurnIn=0.01, mice=base["mice"][:-1])
        ),
    ]
    client = FakeClient(arenas)
    snapshots = []
    monkeypatch.setattr(main, "ArenaMap", SpyMap)
    monkeypatch.setattr(
        main, "write_map_snapshot", lambda path, snapshot: snapshots.append(snapshot)
    )
    monkeypatch.setattr(main.time, "sleep", lambda seconds: None)

    with pytest.raises(StopLoop):
        main.run_loop(client, StubStrategy())

    expected = {mid: i + 1 for i, mid in enumerate(ids)}
    assert snapshots[0]["mouseNumbers"] == expected
    assert snapshots[1]["mouseNumbers"] == {
        mid: expected[mid] for mid in ids[:-1]
    }


def test_no_mouse_numbers_field_without_mice(monkeypatch):
    base = json.loads(FIXTURE.read_text())
    arenas = [
        ArenaResponse.model_validate(
            dict(base, turnNo=281, nextTurnIn=0.01, mice=[])
        )
    ]
    client = FakeClient(arenas)
    snapshots = []
    monkeypatch.setattr(main, "ArenaMap", SpyMap)
    monkeypatch.setattr(
        main, "write_map_snapshot", lambda path, snapshot: snapshots.append(snapshot)
    )
    monkeypatch.setattr(main.time, "sleep", lambda seconds: None)

    with pytest.raises(StopLoop):
        main.run_loop(client, RecallStrategy())

    assert len(snapshots) == 1
    assert "mouseNumbers" not in snapshots[0]


def test_walked_paths_from_previous_turn_commands(monkeypatch):
    # Ключевая проверка: путь собирается из команд ПРОШЛОГО хода (до их
    # переприсвоения), а не из команд текущего хода.
    arenas = [
        wiring_arena(281, [wiring_mouse("m1", 5, 5), wiring_mouse("m2", 10, 10)]),
        wiring_arena(
            282,
            [wiring_mouse("m1", 7, 5), wiring_mouse("m2", 12, 10)],
            moves=[
                wiring_move("m1", 2, (7, 5), requested=3, reason="collision"),
                wiring_move("m2", 2, (12, 10)),
            ],
        ),
    ]
    strategy = ScriptedStrategy(
        [
            [
                MouseCommand("m1", path=(Coordinate(6, 5), Coordinate(7, 5), Coordinate(8, 5))),
                MouseCommand("m2", path=(Coordinate(11, 10), Coordinate(12, 10))),
            ],
            # команды текущего хода другие — путь не должен им соответствовать
            [MouseCommand("m1", path=(Coordinate(7, 6),))],
        ]
    )
    snapshots = run_scripted(monkeypatch, arenas, strategy)
    assert "walkedPaths" not in snapshots[0]
    assert snapshots[1]["walkedPaths"] == {
        "m1": [[5, 5], [6, 5], [7, 5]],
        "m2": [[10, 10], [11, 10], [12, 10]],
    }


def test_walked_paths_dash_excludes_target_cell(monkeypatch):
    arenas = [
        wiring_arena(281, [wiring_mouse("m1", 5, 5)]),
        wiring_arena(
            282,
            [wiring_mouse("m1", 7, 5)],
            moves=[wiring_move("m1", 2, (7, 5), action="dash", requested=3)],
        ),
    ]
    strategy = ScriptedStrategy(
        [[MouseCommand("m1", path=(Coordinate(6, 5), Coordinate(7, 5), Coordinate(8, 5)), target="e1")]]
    )
    snapshots = run_scripted(monkeypatch, arenas, strategy)
    # замыкающая клетка цели (8, 5) в пройденный путь не входит
    assert snapshots[1]["walkedPaths"] == {"m1": [[5, 5], [6, 5], [7, 5]]}


def test_walked_paths_dash_only_target_no_entry(monkeypatch):
    # Цель уже перед головой: путь — только клетка цели, движения нет.
    arenas = [
        wiring_arena(281, [wiring_mouse("m1", 5, 5)]),
        wiring_arena(
            282,
            [wiring_mouse("m1", 5, 5)],
            moves=[wiring_move("m1", 1, (5, 5), action="dash", requested=1)],
        ),
    ]
    strategy = ScriptedStrategy([[MouseCommand("m1", path=(Coordinate(6, 5),), target="e1")]])
    snapshots = run_scripted(monkeypatch, arenas, strategy)
    assert "walkedPaths" not in snapshots[1]


def test_walked_paths_teleport_ends_at_entrance(monkeypatch):
    arenas = [
        wiring_arena(281, [wiring_mouse("m1", 5, 5)]),
        wiring_arena(
            282,
            [wiring_mouse("m1", 20, 20)],
            moves=[wiring_move("m1", 2, (20, 20), reason="teleport")],
        ),
    ]
    strategy = ScriptedStrategy(
        [[MouseCommand("m1", path=(Coordinate(6, 5), Coordinate(7, 5), Coordinate(8, 5)))]]
    )
    snapshots = run_scripted(monkeypatch, arenas, strategy)
    # путь заканчивается на входе (path[steps-1]), приземление не включается
    assert snapshots[1]["walkedPaths"] == {"m1": [[5, 5], [6, 5], [7, 5]]}


def test_walked_paths_skips_zero_steps_dead_and_pathless(monkeypatch):
    arenas = [
        wiring_arena(
            281,
            [
                wiring_mouse("m1", 5, 5),
                wiring_mouse("m2", 10, 10),
                wiring_mouse("m3", 15, 15),
                wiring_mouse("m4", 20, 20),
            ],
        ),
        wiring_arena(
            282,
            [
                wiring_mouse("m1", 7, 5),
                wiring_mouse("m2", 10, 10),
                wiring_mouse("m3", 15, 15),
                # m4 погибла: её нет в mice, но moves остался
            ],
            moves=[
                wiring_move("m1", 2, (7, 5)),
                wiring_move("m2", 0, (10, 10), action="turn"),
                wiring_move("m3", 0, (15, 15), action="heal"),
                wiring_move("m4", 2, (22, 20), reason="trap", alive=False),
            ],
        ),
    ]
    strategy = ScriptedStrategy(
        [
            [
                MouseCommand("m1", path=(Coordinate(6, 5), Coordinate(7, 5))),
                MouseCommand("m2", facing="up"),
                MouseCommand("m3", heal=1),
                MouseCommand("m4", path=(Coordinate(21, 20), Coordinate(22, 20))),
                # m5 ждёт: команды нет вовсе
            ]
        ]
    )
    snapshots = run_scripted(monkeypatch, arenas, strategy)
    assert snapshots[1]["walkedPaths"] == {"m1": [[5, 5], [6, 5], [7, 5]]}


def test_walked_paths_absent_on_round_change(monkeypatch):
    arenas = [
        wiring_arena(281, [wiring_mouse("m1", 5, 5)]),
        wiring_arena(
            282,
            [wiring_mouse("m1", 7, 5)],
            moves=[wiring_move("m1", 2, (7, 5))],
        ),
        # новый раунд: команды сброшены, даже при moves прошлого раунда поля нет
        wiring_arena(
            1,
            [wiring_mouse("m1", 7, 5)],
            moves=[wiring_move("m1", 2, (7, 5))],
            round_id="r2",
        ),
    ]
    strategy = ScriptedStrategy(
        [[MouseCommand("m1", path=(Coordinate(6, 5), Coordinate(7, 5)))]]
    )
    snapshots = run_scripted(monkeypatch, arenas, strategy)
    assert snapshots[1]["walkedPaths"] == {"m1": [[5, 5], [6, 5], [7, 5]]}
    assert "walkedPaths" not in snapshots[2]


def test_walked_paths_absent_on_recall(monkeypatch):
    arenas = [
        wiring_arena(281, [wiring_mouse("m1", 5, 5)]),
        wiring_arena(
            282,
            [wiring_mouse("m1", 5, 5)],
            moves=[wiring_move("m1", 0, (5, 5), action="recall")],
        ),
    ]
    snapshots = run_scripted(monkeypatch, arenas, RecallStrategy())
    assert all("walkedPaths" not in snapshot for snapshot in snapshots)
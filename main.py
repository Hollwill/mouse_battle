"""Read and report the current DatsEscape arena."""

import logging
import os
import time
from http.client import HTTPException
from pathlib import Path

from dotenv import load_dotenv

from src.clients import TEST_SERVER, DatsEscapeAPIError, DatsEscapeClient
from src.commands import MouseCommand
from src.domain.arena_map import ArenaMap, write_map_snapshot
from src.domain.mouse_logs import MouseLogs
from src.schemas import ArenaResponse, Coordinate
from src.strategies import ExploreStrategy, SquadStrategy, Strategy

logger = logging.getLogger(__name__)
MAP_PATH = Path(__file__).with_name("local") / "map.json"


def run_loop(client: DatsEscapeClient, strategy: Strategy) -> None:
    last_turn: tuple[str, int] | None = None
    last_round: str | None = None
    last_paths: dict[str, tuple[Coordinate, ...]] = {}
    last_starts: dict[str, Coordinate] = {}
    mouse_logs = MouseLogs(client)
    arena_map = ArenaMap()

    while True:
        try:
            arena = client.get_arena()
        except DatsEscapeAPIError as exc:
            if exc.status not in {408, 429} and exc.status < 500:
                raise
            logger.warning("%s, повтор через 2 с", exc)
            time.sleep(2)
            continue
        except (OSError, HTTPException) as exc:
            logger.warning("Ошибка соединения (%s), повтор через 2 с", type(exc).__name__)
            time.sleep(2)
            continue

        received_at = time.monotonic()
        turn = (arena.round_id, arena.turn_no)
        if turn != last_turn:
            if arena.round_id != last_round:
                last_round = arena.round_id
                last_paths = {}
                last_starts = {}
            snapshot = arena_map.update(arena, last_paths, last_starts)
            commands = strategy.decide(arena, arena_map)
            recall = strategy.recall_requested
            if commands or recall:
                _send_commands(client, arena, commands, recall)
            positions = {mouse.id: mouse.position for mouse in arena.mice}
            last_paths = {command.mouse_id: command.path for command in commands if command.path}
            last_starts = {
                command.mouse_id: positions[command.mouse_id]
                for command in commands
                if command.path and command.mouse_id in positions
            }
            snapshot.update(mouse_logs.update(arena.round_id))
            arena_map.absorb_logs(mouse_logs.entries, arena.turn_no - 1)
            write_map_snapshot(MAP_PATH, snapshot)
            logger.info(
                "Раунд %s, ход %d | мышей %d, видимых соперников %d, "
                "видимых клеток %d, стен %d, монет на карте в обзоре %d",
                arena.round_id,
                arena.turn_no,
                len(arena.mice),
                len(arena.enemy),
                len(arena.cells),
                len(arena.walls),
                sum(stack.amount if stack.amount is not None else 1 for stack in arena.coins),
            )
            last_turn = turn

        time.sleep(max(0.1, arena.next_turn_in - (time.monotonic() - received_at)))


def _send_commands(
    client: DatsEscapeClient,
    arena: ArenaResponse,
    commands: list[MouseCommand],
    recall: bool = False,
) -> None:
    try:
        result = client.move(
            arena.round_id,
            arena.turn_no,
            [command.to_payload() for command in commands],
            recall=recall,
        )
    except DatsEscapeAPIError as exc:
        # Устаревший ход или отказ: новый снимок в следующей итерации пересчитает план.
        logger.warning("Ход не принят: %s, %s", exc, exc.payload)
        return
    except (OSError, HTTPException) as exc:
        # Исход запроса неизвестен — не повторяем, ждём новый снимок арены.
        logger.warning("Ошибка отправки хода (%s), ждём новый снимок", type(exc).__name__)
        return
    if result.errors:
        logger.warning("Сервер сообщил об ошибках хода: %s", result.errors)


def _make_strategy() -> Strategy:
    name = os.getenv("DATS_STRATEGY", "squad").strip().lower()
    if name == "squad":
        return SquadStrategy()
    if name == "explore":
        return ExploreStrategy()
    raise ValueError(f"DATS_STRATEGY={name!r}: ожидалось 'squad' или 'explore'")


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    load_dotenv(Path(__file__).with_name(".env"), override=False)
    token = os.getenv("DATS_TOKEN", "").strip()
    if not token:
        logger.error("Укажи токен в переменной окружения DATS_TOKEN")
        return 1

    try:
        strategy = _make_strategy()
    except ValueError as exc:
        logger.error("%s", exc)
        return 1

    base_url = os.getenv("DATS_BASE_URL") or TEST_SERVER
    try:
        with DatsEscapeClient(token, base_url) as client:
            run_loop(client, strategy)
    except KeyboardInterrupt:
        logger.info("Опрос арены остановлен")
    except DatsEscapeAPIError as exc:
        logger.error("%s", exc)
        return 1
    except ValueError as exc:
        logger.error("Ошибка конфигурации или формата ответа (%s)", type(exc).__name__)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

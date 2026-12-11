"""Explore as much of the map as possible, grabbing visible coins on the way."""

from src.commands import MouseCommand, validate_path
from src.domain.arena_map import ArenaMap
from src.schemas import ArenaResponse, Coordinate, Mouse
from src.strategies.base import Strategy
from src.strategies.pathfinding import (
    bfs as _bfs,
    frontier_anchors as _frontier_anchors,
    multi_source_dist as _multi_source_dist,
    neighbors as _neighbors,
    path_to as _path_to,
    scan_facing as _scan_facing,
)

_BASE_SPEED = 5
_COIN_CAPACITY = 5  # базовый карман; пояс даёт +2, но equipment пока нетипизирован
_SPREAD_WEIGHT = 4  # насколько важнее разойтись, чем сократить путь до границы


class ExploreStrategy(Strategy):
    """Fan the squad out over the map; detour for coins reachable this turn.

    Keeps per-round state: last turn's paths and cells learned to be blocked
    (walls or spawn zones the server refused to enter). Reset on round change.
    """

    def __init__(self) -> None:
        self._round_id: str | None = None
        self._blocked: set[Coordinate] = set()
        self._last_paths: dict[str, tuple[Coordinate, ...]] = {}

    def decide(self, arena: ArenaResponse, arena_map: ArenaMap) -> list[MouseCommand]:
        if arena.round_id != self._round_id:
            self._round_id = arena.round_id
            self._blocked.clear()
            self._last_paths.clear()
        if not arena.mice:
            return []
        known = arena_map.cells
        walls = arena_map.walls
        stuck = self._learn_blocked(arena)
        blocked = self._blocked
        frontier = _frontier_anchors(known, walls | blocked)
        coins = [(cell, amount) for cell, amount in self._visible_coins(arena)]
        # Источники расхождения: где другие мыши сейчас и куда уже направлены.
        sources = {mouse.position for mouse in arena.mice}
        # Резервируем только уже выбранные конечные клетки и клетки мышей, которые
        # остаются на месте: движущаяся мышь освобождает свою стартовую клетку.
        reserved: set[Coordinate] = set()
        commands: list[MouseCommand] = []
        for mouse in arena.mice:
            speed = mouse.speed or _BASE_SPEED
            passable = (known - blocked) | {mouse.position}
            dist, parent = _bfs(mouse.position, passable)
            spread_dist = _multi_source_dist(sources - {mouse.position}, passable)
            command = self._plan_mouse(
                mouse, speed, dist, parent, frontier, coins, reserved, spread_dist,
                known, walls, mouse.id in stuck,
            )
            if command is not None and command.path:
                validate_path(mouse.position, command.path, speed)
                reserved.add(command.path[-1])
                sources.discard(mouse.position)
                end = command.path[-1]
                anchor = command.path[-2] if len(command.path) > 1 else mouse.position
                sources.add(end if end in known else anchor)
                commands.append(command)
            else:
                # Мышь ждёт или поворачивает — её клетка остаётся занятой.
                reserved.add(mouse.position)
                if command is not None:
                    commands.append(command)
        self._last_paths = {c.mouse_id: c.path for c in commands if c.path}
        return commands

    def _learn_blocked(self, arena: ArenaResponse) -> set[str]:
        """From last turn's results, learn blocked cells and find mice that never moved."""
        stuck: set[str] = set()
        for move in arena.moves:
            path = self._last_paths.get(move.mouse_id)
            if not path:
                continue
            if move.steps < len(path):
                # Клетка, в которую сервер не пустил: стена или вход в спавн.
                self._blocked.add(path[move.steps])
            if move.steps == 0:
                stuck.add(move.mouse_id)
        return stuck

    @staticmethod
    def _visible_coins(arena: ArenaResponse) -> list[tuple[Coordinate, int]]:
        return [
            (Coordinate(stack.x, stack.y), stack.amount if stack.amount is not None else 1)
            for stack in arena.coins
            if stack.amount is None or stack.amount > 0
        ]

    def _plan_mouse(
        self,
        mouse: Mouse,
        speed: int,
        dist: dict[Coordinate, int],
        parent: dict[Coordinate, Coordinate],
        frontier: dict[Coordinate, list[Coordinate]],
        coins: list[tuple[Coordinate, int]],
        reserved: set[Coordinate],
        spread_dist: dict[Coordinate, int],
        known: frozenset[Coordinate],
        walls: frozenset[Coordinate],
        stuck: bool = False,
    ) -> MouseCommand | None:
        coin_path = self._coin_path(mouse, speed, dist, parent, coins, reserved)
        if coin_path is not None:
            return MouseCommand(mouse.id, path=coin_path)

        for anchor, step in self._ranked_frontier(dist, frontier, reserved, spread_dist):
            path = (_path_to(parent, mouse.position, anchor) + (step,))[:speed]
            # Обрезка до speed может свести путь на занятую клетку — берём следующую цель.
            if path[-1] in reserved:
                continue
            if stuck and path[-1] not in known:
                # Мышь не сдвинулась в прошлый ход: гарантируем движение по заведомо
                # проходимой клетке, отбросив последний шаг в неизвестность.
                path = path[:-1] or (step,)
            return MouseCommand(mouse.id, path=path)

        facing = self._scan_facing(mouse, known, walls)
        if facing is not None:
            return MouseCommand(mouse.id, facing=facing)
        return None

    @staticmethod
    def _coin_path(
        mouse: Mouse,
        speed: int,
        dist: dict[Coordinate, int],
        parent: dict[Coordinate, Coordinate],
        coins: list[tuple[Coordinate, int]],
        reserved: set[Coordinate],
    ) -> tuple[Coordinate, ...] | None:
        carried = mouse.pocket.coins if mouse.pocket else 0
        if carried >= _COIN_CAPACITY:
            return None
        reachable = [
            (dist[cell], -amount, cell)
            for cell, amount in coins
            if cell in dist and dist[cell] <= speed and cell not in reserved
        ]
        if not reachable:
            return None
        _, _, cell = min(reachable)
        return _path_to(parent, mouse.position, cell)

    @staticmethod
    def _ranked_frontier(
        dist: dict[Coordinate, int],
        frontier: dict[Coordinate, list[Coordinate]],
        reserved: set[Coordinate],
        spread_dist: dict[Coordinate, int],
    ) -> list[tuple[Coordinate, Coordinate]]:
        ranked: list[tuple[tuple[float, int, Coordinate], tuple[Coordinate, Coordinate]]] = []
        for step, anchors in frontier.items():
            if step in reserved:
                continue
            reachable = [a for a in anchors if a in dist]
            if not reachable:
                continue
            anchor = min(reachable, key=lambda a: dist[a])
            cost = dist[anchor] + 1
            # Близость к другим мышам — по длине пути, а не по прямой:
            # в лабиринте соседние коридоры ведут в разные ветки.
            spread = spread_dist.get(anchor, 0) + 1
            key = (-(_SPREAD_WEIGHT * spread - cost), cost, step)
            ranked.append((key, (anchor, step)))
        ranked.sort(key=lambda item: item[0])
        return [pair for _, pair in ranked]

    @staticmethod
    def _scan_facing(
        mouse: Mouse, known: frozenset[Coordinate], walls: frozenset[Coordinate]
    ) -> str | None:
        return _scan_facing(mouse.position, mouse.facing, known, walls)
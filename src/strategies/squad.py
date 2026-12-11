"""Role-based squad: a scout leads toward the exit, the group follows its trail.

Roles per group of five: scout, two carriers, ADC, tank. The scout descends a
single reverse-BFS distance field built from the exit (or the map center until
the exit is seen); followers keep spaced offsets along the scout's cell trail.

_plan_mouse layers, in priority order: evacuation (deliver coins, flee threats,
search loot near the exit) > combat (tank/ADC dash, heal) > loot detour >
formation. Trap memory and rolling-ball sweeps shape the passable set and
forbid unsafe stops. Recall is requested when the crippled squad found nothing
and the exit is far away.
"""

import math
from collections import deque
from enum import Enum
from typing import Mapping

from src.commands import MouseCommand, validate_dash, validate_path
from src.domain.arena_map import ArenaMap
from src.domain.traps import ball_swept_cells, can_stop, is_active, is_dormant
from src.schemas import (
    ArenaResponse,
    Coordinate,
    EnemyMouse,
    Equipment,
    LootBag,
    Mouse,
    Pocket,
)
from src.strategies.base import Strategy
from src.strategies.pathfinding import (
    FACING_BY_STEP,
    bfs,
    frontier_anchors,
    multi_source_dist,
    neighbors,
    path_to,
    scan_facing,
)

_BASE_SPEED = 5
_GROUP_SIZE = 5
_TRAIL_LEN = 64
_BIG = 10**9
_STEP_BY_FACING = {facing: step for step, facing in FACING_BY_STEP.items()}
_BLOCK_REASONS = {"wall", "spawn", "border"}

_COIN_BASE = 5
_CHEESE_BASE = 2
_BELT_BONUS = 2
_LOOT_BUDGET = 6
_LOOT_FRESH = 30
_EQUIP_SLOTS = ("armor", "belt", "boots", "cap")

_MAX_HP = 100
_HEAL_HP = 50
_HEAL_THRESHOLD = 50
_DASH_BASE = 8
_DASH_BOOST = 11
_BOOTS_BONUS = 2

_EVAC_RADIUS = 8
# PDF говорит ≤3, но спека §12.13 и правила проекта фиксируют наблюдаемое ≤2.
_RECALL_MICE = 2
_RECALL_EXIT_DIST = 30


class Role(Enum):
    SCOUT = "scout"
    CARRIER = "carrier"
    TANK = "tank"
    ADC = "adc"


_FULL_GROUP_ROLES = (Role.SCOUT, Role.CARRIER, Role.CARRIER, Role.ADC, Role.TANK)
_MISSING_PRIORITY = (Role.SCOUT, Role.TANK, Role.ADC)
_ROSTER_ORDER = {Role.SCOUT: 0, Role.CARRIER: 1, Role.ADC: 2, Role.TANK: 3}
_ROLE_EQUIP_PRIORITY = {
    Role.TANK: ("armor",),
    Role.ADC: ("armor",),
    Role.SCOUT: ("cap", "boots"),
    Role.CARRIER: ("belt",),
}


def _pocket(mouse: Mouse) -> Pocket:
    return mouse.pocket or Pocket()


def _equip(mouse: Mouse) -> Equipment:
    return mouse.equipment or Equipment()


def _coin_cap(mouse: Mouse) -> int:
    return _COIN_BASE + _BELT_BONUS * _equip(mouse).belt


def _cheese_cap(mouse: Mouse) -> int:
    return _CHEESE_BASE + _BELT_BONUS * _equip(mouse).belt


def _dash_ranges(mouse: Mouse) -> tuple[int, int]:
    bonus = _BOOTS_BONUS if _equip(mouse).boots else 0
    return _DASH_BASE + bonus, _DASH_BOOST + bonus


def _hit_damage(approach: Coordinate, enemy: EnemyMouse) -> int:
    """Damage by approach direction relative to the enemy's head: back 50, side 30, front 20."""
    step = _STEP_BY_FACING.get(enemy.facing or "")
    if step is None:
        return 30
    off = (approach.x - enemy.position.x, approach.y - enemy.position.y)
    if off == (-step[0], -step[1]):
        return 50
    if off == step:
        return 20
    return 30


class SquadStrategy(Strategy):
    """Sticky roles per expedition; formation movement toward the central exit."""

    def __init__(self) -> None:
        self._round_id: str | None = None
        self._blocked: set[Coordinate] = set()
        self._last_paths: dict[str, tuple[Coordinate, ...]] = {}
        self._last_starts: dict[str, Coordinate] = {}
        self._roles: dict[str, Role] = {}
        self._groups: dict[str, int] = {}
        self._scouts: dict[int, str] = {}
        self._trails: dict[int, deque[Coordinate]] = {}
        self._planned_trails: dict[int, list[Coordinate]] = {}
        self._frontier_targets: dict[int, Coordinate] = {}
        self._recall_requested = False

    @property
    def recall_requested(self) -> bool:
        return self._recall_requested

    def decide(self, arena: ArenaResponse, arena_map: ArenaMap) -> list[MouseCommand]:
        if arena.round_id != self._round_id:
            self._round_id = arena.round_id
            self._blocked.clear()
            self._last_paths.clear()
            self._last_starts.clear()
            self._roles.clear()
            self._groups.clear()
            self._scouts.clear()
            self._trails.clear()
            self._planned_trails.clear()
            self._frontier_targets.clear()
        self._recall_requested = False
        if not arena.mice:
            return []

        self._assign_roles(arena.mice)
        moves_by_id = {move.mouse_id: move for move in arena.moves}
        stuck = self._learn_blocked(arena)
        self._refresh_trails(arena.mice, moves_by_id)

        known = arena_map.cells
        walls = arena_map.walls
        blocked = self._blocked
        exit_cells = arena_map.evacuation_cells
        trap_memory = arena_map.trap_memory
        turn = arena.turn_no
        positions = {mouse.position for mouse in arena.mice}

        hazard = self._hazard_cells(arena, arena_map, known, walls, turn)
        base_passable = known - blocked - hazard
        passable = base_passable | positions
        field = multi_source_dist(self._field_sources(arena_map, passable, positions), passable)
        if self._should_recall(arena, exit_cells, field):
            self._recall_requested = True
            return []
        frontier = frontier_anchors(known, walls | blocked)
        mice_by_id = {mouse.id: mouse for mouse in arena.mice}

        reserved: set[Coordinate] = set()
        commands: list[MouseCommand] = []
        self._planned_trails = {}
        for group in sorted(set(self._groups.values())):
            roster = self._roster(group)
            scout_pos = mice_by_id[roster[0]].position
            trail_dist = multi_source_dist(
                set(self._trails.get(group, ())) | {scout_pos}, passable
            )
            per_mouse = {
                mid: bfs(mice_by_id[mid].position, base_passable | {mice_by_id[mid].position})
                for mid in roster
            }
            loot_targets = self._assign_loot(
                group, roster, mice_by_id, per_mouse, arena, arena_map,
                passable, trail_dist, exit_cells, reserved, turn,
            )
            # Protect assigned loot cells from formation ends; the targeting mouse
            # is allowed to finish on its own cell (allow= in _loot_path).
            reserved.update(loot_targets.values())
            for index, mouse_id in enumerate(roster):
                mouse = mice_by_id[mouse_id]
                speed = mouse.speed or _BASE_SPEED
                dist, parent = per_mouse[mouse_id]
                offset = 2 * index  # scout 0; followers 2, 4, 6, 8, ...
                command = self._plan_mouse(
                    mouse, speed, offset, group, dist, parent, field, frontier,
                    exit_cells, reserved, known, walls, mouse.id in stuck,
                    arena.enemy, trap_memory, turn, loot_targets.get(mouse_id), trail_dist,
                    arena,
                )
                if command is not None and command.path:
                    if command.target:
                        stop = command.path[-2] if len(command.path) > 1 else mouse.position
                        reserved.add(stop)
                    else:
                        validate_path(mouse.position, command.path, speed)
                        reserved.add(command.path[-1])
                    commands.append(command)
                else:
                    reserved.add(mouse.position)
                    if command is not None:
                        commands.append(command)
                    elif index == 0:
                        facing = scan_facing(mouse.position, mouse.facing, known, walls)
                        if facing is not None:
                            commands.append(MouseCommand(mouse.id, facing=facing))
                if index == 0:
                    # Followers this turn follow actual trail + the scout's plan;
                    # the plan becomes actual trail only via next turn's moves.
                    scout_path = (
                        command.path if command is not None and command.path and not command.target
                        else ()
                    )
                    self._planned_trails[group] = list(self._trails[group]) + list(scout_path)
        self._last_paths = {c.mouse_id: c.path for c in commands if c.path and not c.target}
        self._last_starts = {
            m.id: m.position for m in arena.mice if m.id in self._last_paths
        }
        return commands

    def _should_recall(
        self, arena: ArenaResponse, exit_cells: frozenset[Coordinate],
        field: dict[Coordinate, int],
    ) -> bool:
        """Crippled squad that found nothing, with the exit unknown or far away."""
        if len(arena.mice) > _RECALL_MICE:
            return False
        if any(_pocket(m).coins + _pocket(m).cheese > 0 for m in arena.mice):
            return False
        if not exit_cells:
            return True
        return min(field.get(m.position, _BIG) for m in arena.mice) > _RECALL_EXIT_DIST

    # --- roles and groups -------------------------------------------------

    def _assign_roles(self, mice: list[Mouse]) -> None:
        alive = {mouse.id for mouse in mice}
        for mouse_id in list(self._roles):
            if mouse_id not in alive:
                del self._roles[mouse_id]
                self._groups.pop(mouse_id, None)
        for group in list(self._scouts):
            if not any(g == group for g in self._groups.values()):
                del self._scouts[group]
                self._trails.pop(group, None)

        newcomers = sorted(mouse.id for mouse in mice if mouse.id not in self._roles)
        if not self._roles:
            self._assign_fresh(newcomers)
        else:
            for mouse_id in newcomers:
                group = min(
                    set(self._groups.values()),
                    key=lambda g: sum(1 for m in self._groups.values() if m == g),
                )
                role = self._first_missing(group) or Role.CARRIER
                self._groups[mouse_id] = group
                self._roles[mouse_id] = role
        self._promote_missing()

    def _assign_fresh(self, sorted_ids: list[str]) -> None:
        full_groups = len(sorted_ids) // _GROUP_SIZE
        last_group = max(0, full_groups - 1)
        for index, mouse_id in enumerate(sorted_ids):
            if index < full_groups * _GROUP_SIZE or full_groups == 0:
                group = index // _GROUP_SIZE
                role = _FULL_GROUP_ROLES[index % _GROUP_SIZE]
            else:
                # Leftover mice (< a full group) join the last group as carriers.
                group = last_group
                role = Role.CARRIER
            self._groups[mouse_id] = group
            self._roles[mouse_id] = role

    def _group_roles(self, group: int) -> list[Role]:
        return [self._roles[m] for m, g in self._groups.items() if g == group]

    def _first_missing(self, group: int) -> Role | None:
        roles = self._group_roles(group)
        for role in _MISSING_PRIORITY:
            if role not in roles:
                return role
        if roles.count(Role.CARRIER) < 2:
            return Role.CARRIER
        return None

    def _promote_missing(self) -> None:
        for group in sorted(set(self._groups.values())):
            while missing := self._first_missing(group):
                if missing is Role.CARRIER:
                    break
                carriers = sorted(
                    m for m, g in self._groups.items()
                    if g == group and self._roles[m] is Role.CARRIER
                )
                if not carriers:
                    break
                self._roles[carriers[0]] = missing

    def _roster(self, group: int) -> list[str]:
        members = [m for m, g in self._groups.items() if g == group]
        return sorted(members, key=lambda m: (_ROSTER_ORDER[self._roles[m]], m))

    # --- trail ------------------------------------------------------------

    def _refresh_trails(self, mice: list[Mouse], moves_by_id: dict) -> None:
        by_id = {mouse.id: mouse for mouse in mice}
        for group in sorted(set(self._groups.values())):
            leader = self._roster(group)[0]
            mouse = by_id[leader]
            if self._scouts.get(group) != leader:
                self._scouts[group] = leader
                self._trails[group] = deque([mouse.position], maxlen=_TRAIL_LEN)
                self._frontier_targets.pop(group, None)
                continue
            trail = self._trails.setdefault(
                group, deque([mouse.position], maxlen=_TRAIL_LEN)
            )
            move = moves_by_id.get(leader)
            if move is None:
                continue
            if move.reason == "teleport":
                trail.clear()
                trail.append(mouse.position)
                continue
            walked = self._last_paths.get(leader, ())[: move.steps]
            trail.extend(walked)

    # --- movement ---------------------------------------------------------

    def _field_sources(
        self, arena_map: ArenaMap, passable: set[Coordinate], positions: set[Coordinate]
    ) -> set[Coordinate]:
        sources = set(arena_map.evacuation_cells) & passable
        if sources:
            return sources
        center = arena_map.exit_center
        if center is not None and passable:
            nearest = min(
                passable,
                key=lambda c: ((c.x - center.x) ** 2 + (c.y - center.y) ** 2, c.x, c.y),
            )
            return {nearest}
        return set(positions)

    def _hazard_cells(
        self,
        arena: ArenaResponse,
        arena_map: ArenaMap,
        known: frozenset[Coordinate],
        walls: frozenset[Coordinate],
        turn: int,
    ) -> set[Coordinate]:
        """Active stationary traps plus rolling-ball sweeps: never path or stop here."""
        hazard = {
            cell for cell, fired in arena_map.trap_memory.items() if is_active(fired, turn)
        }
        for trap in arena.traps:
            hazard |= ball_swept_cells(
                trap.position, trap.facing or "", walls, known, arena.size
            )
        return hazard

    def _learn_blocked(self, arena: ArenaResponse) -> set[str]:
        stuck: set[str] = set()
        for move in arena.moves:
            path = self._last_paths.get(move.mouse_id)
            if not path:
                continue
            if move.steps < len(path) and move.reason in _BLOCK_REASONS:
                self._blocked.add(path[move.steps])
            if move.steps == 0:
                stuck.add(move.mouse_id)
        return stuck

    def _plan_mouse(
        self,
        mouse: Mouse,
        speed: int,
        offset: int,
        group: int,
        dist: dict[Coordinate, int],
        parent: dict[Coordinate, Coordinate],
        field: dict[Coordinate, int],
        frontier: dict[Coordinate, list[Coordinate]],
        exit_cells: frozenset[Coordinate],
        reserved: set[Coordinate],
        known: frozenset[Coordinate],
        walls: frozenset[Coordinate],
        stuck: bool,
        enemies: list[EnemyMouse],
        trap_memory: Mapping[Coordinate, int],
        turn: int,
        loot_target: Coordinate | None,
        trail_dist: dict[Coordinate, int],
        arena: ArenaResponse,
    ) -> MouseCommand | None:
        role = self._roles[mouse.id]
        # 0) evacuation at the exit zone: delivering coins and fleeing threats.
        evac = self._plan_evac(
            mouse, speed, dist, parent, field, exit_cells, reserved,
            enemies, trap_memory, turn, arena, known, stuck, loot_target,
        )
        if evac:
            return MouseCommand(mouse.id, path=evac)
        # 1) combat and healing: finishing dash > heal > normal dash.
        if role in (Role.TANK, Role.ADC):
            combat, finishing = self._plan_combat(
                mouse, dist, parent, enemies, role, trap_memory, turn
            )
            if finishing and combat is not None:
                return combat
            heal = self._plan_heal(mouse)
            if heal is not None:
                return heal
            if combat is not None:
                return combat
        else:
            heal = self._plan_heal(mouse)
            if heal is not None:
                return heal

        # 2) loot detour within the cohesion budget.
        if loot_target is not None:
            path = self._loot_path(
                mouse, speed, dist, parent, loot_target, exit_cells, reserved,
                trap_memory, turn, known, stuck, trail_dist,
            )
            if path:
                return MouseCommand(mouse.id, path=path)

        # 3) formation.
        if offset == 0:
            path = self._plan_scout(
                mouse, speed, dist, parent, field, frontier, exit_cells, reserved,
                known, walls, stuck, trap_memory, turn, group,
            )
        else:
            path = self._plan_follower(
                mouse, speed, offset, group, dist, parent, exit_cells, reserved,
                known, stuck, trap_memory, turn,
            )
        if path:
            return MouseCommand(mouse.id, path=path)
        return None

    # --- evacuation --------------------------------------------------------

    def _plan_evac(
        self,
        mouse: Mouse,
        speed: int,
        dist: dict[Coordinate, int],
        parent: dict[Coordinate, Coordinate],
        field: dict[Coordinate, int],
        exit_cells: frozenset[Coordinate],
        reserved: set[Coordinate],
        enemies: list[EnemyMouse],
        trap_memory: Mapping[Coordinate, int],
        turn: int,
        arena: ArenaResponse,
        known: frozenset[Coordinate],
        stuck: bool,
        loot_target: Coordinate | None,
    ) -> tuple[Coordinate, ...] | None:
        if not exit_cells:
            return None
        d_exit = field.get(mouse.position, _BIG)
        if d_exit > _EVAC_RADIUS:
            return None
        coins = _pocket(mouse).coins
        cheese = _pocket(mouse).cheese
        hp = mouse.hp or _MAX_HP
        enemy_threat = self._threatened(mouse, dist, enemies)
        if hp <= _HEAL_THRESHOLD and cheese >= 1 and not enemy_threat:
            return None  # heal this turn, evacuate later
        threatened = enemy_threat or (hp <= _HEAL_THRESHOLD and cheese == 0)
        if coins == 0 and not threatened and coins < _coin_cap(mouse):
            # Empty pockets at the exit: grab visible loot around the zone first.
            loot = self._exit_loot_path(
                mouse, speed, dist, parent, field, exit_cells, reserved,
                arena, trap_memory, turn, loot_target,
            )
            if loot:
                return loot
        # Carrying coins, threatened, or empty with no loot nearby: evacuate.
        return self._evac_path(
            mouse, speed, dist, parent, exit_cells, reserved,
            trap_memory, turn, known, stuck,
        )

    def _threatened(
        self, mouse: Mouse, dist: dict[Coordinate, int], enemies: list[EnemyMouse]
    ) -> bool:
        base, boost = _dash_ranges(mouse)
        reach = boost if _pocket(mouse).cheese >= 1 else base
        return any(
            mouse.id in enemy.seen_by and dist.get(enemy.position, _BIG) <= reach
            for enemy in enemies
        )

    def _exit_loot_path(
        self,
        mouse: Mouse,
        speed: int,
        dist: dict[Coordinate, int],
        parent: dict[Coordinate, Coordinate],
        field: dict[Coordinate, int],
        exit_cells: frozenset[Coordinate],
        reserved: set[Coordinate],
        arena: ArenaResponse,
        trap_memory: Mapping[Coordinate, int],
        turn: int,
        loot_target: Coordinate | None,
    ) -> tuple[Coordinate, ...] | None:
        candidates = {Coordinate(s.x, s.y) for s in arena.coins}
        candidates |= {Coordinate(s.x, s.y) for s in arena.cheese}
        candidates |= {bag.position for bag in arena.bags}
        reachable = [
            cell for cell in candidates
            if cell not in exit_cells and cell in dist
            and (cell not in reserved or cell == loot_target)
            and field.get(cell, _BIG) <= _EVAC_RADIUS
        ]
        if not reachable:
            return None
        target = min(reachable, key=lambda c: (dist[c], c))
        path = path_to(parent, mouse.position, target)[:speed]
        return self._trim_end(path, exit_cells, reserved, trap_memory, turn, allow=target) or None

    def _evac_path(
        self,
        mouse: Mouse,
        speed: int,
        dist: dict[Coordinate, int],
        parent: dict[Coordinate, Coordinate],
        exit_cells: frozenset[Coordinate],
        reserved: set[Coordinate],
        trap_memory: Mapping[Coordinate, int],
        turn: int,
        known: frozenset[Coordinate],
        stuck: bool,
    ) -> tuple[Coordinate, ...] | None:
        in_range = [cell for cell in exit_cells if cell in dist]
        if not in_range:
            return None
        free = [cell for cell in in_range if cell not in reserved]
        target = min(free or in_range, key=lambda c: (dist[c], c))
        path = path_to(parent, mouse.position, target)[:speed]
        # Finishing on ANY exit cell evacuates; that is the intent here, so the
        # exit-end ban is lifted (empty exit_cells in _trim_end).
        path = self._trim_end(path, frozenset(), reserved, trap_memory, turn)
        if stuck and path and path[-1] not in known:
            path = path[:-1]
        return path or None

    # --- combat and healing ----------------------------------------------

    def _plan_heal(self, mouse: Mouse) -> MouseCommand | None:
        hp = mouse.hp
        cheese = _pocket(mouse).cheese
        if hp is None or hp > _HEAL_THRESHOLD or cheese < 1:
            return None
        pieces = min(math.ceil((_MAX_HP - hp) / _HEAL_HP), cheese)
        if pieces < 1:
            return None
        return MouseCommand(mouse.id, heal=pieces)

    def _plan_combat(
        self,
        mouse: Mouse,
        dist: dict[Coordinate, int],
        parent: dict[Coordinate, Coordinate],
        enemies: list[EnemyMouse],
        role: Role,
        trap_memory: Mapping[Coordinate, int],
        turn: int,
    ) -> tuple[MouseCommand | None, bool]:
        """Return (command, finishing). Command may be a dash or a setup turn."""
        if mouse.dash_cooldown != 0:
            return None, False
        base, boost = _dash_ranges(mouse)
        max_range = boost if _pocket(mouse).cheese >= 1 else base
        facing = mouse.facing
        # (enemy, approach, steps_before, damage, effective, required_facing, dashable)
        candidates: list[tuple[EnemyMouse, Coordinate, int, int, int, str, bool]] = []
        for enemy in enemies:
            if mouse.id not in enemy.seen_by or enemy.immunity_turns != 0:
                continue
            for approach in neighbors(enemy.position):
                if approach not in dist:
                    continue
                fired = trap_memory.get(approach)
                if fired is not None and is_dormant(fired, turn) and not can_stop(fired, turn):
                    continue
                step = (enemy.position.x - approach.x, enemy.position.y - approach.y)
                required = FACING_BY_STEP.get(step)
                if required is None:
                    continue
                steps_before = dist[approach]
                if steps_before > max_range:
                    continue
                damage = _hit_damage(approach, enemy)
                effective = 0 if _equip(enemy).armor > 0 else damage
                candidates.append(
                    (enemy, approach, steps_before, damage, effective, required, required == facing)
                )
        if not candidates:
            return None, False

        dashable = [c for c in candidates if c[6]]
        if dashable:
            if role is Role.TANK:
                nearest = min(dashable, key=lambda c: (c[2], c[0].id))[0]
                pool = [c for c in dashable if c[0].id == nearest.id]
                chosen = min(pool, key=lambda c: (-c[3], c[2]))
            else:  # ADC: finish the weakest reachable enemy.
                chosen = min(
                    dashable,
                    key=lambda c: (
                        0 if 0 < c[4] >= (c[0].hp or 0) else 1,
                        c[0].hp or 0,
                        c[2],
                    ),
                )
            enemy, approach, steps_before, _, effective, _, _ = chosen
            path = path_to(parent, mouse.position, approach) + (enemy.position,)
            use_boost = steps_before > base
            validate_dash(mouse.position, path, facing, boost if use_boost else base)
            finishing = 0 < effective >= (enemy.hp or 0)
            return MouseCommand(mouse.id, path=path, target=enemy.id, boost=use_boost), finishing

        # Facing matches no reachable approach: turn toward the best one, dash next turn.
        best = min(candidates, key=lambda c: (-c[3], c[2]))
        if best[5] != facing:
            return MouseCommand(mouse.id, facing=best[5]), False
        return None, False

    # --- loot -------------------------------------------------------------

    def _loot_candidates(
        self,
        arena: ArenaResponse,
        arena_map: ArenaMap,
        passable: set[Coordinate],
        trail_dist: dict[Coordinate, int],
        exit_cells: frozenset[Coordinate],
        reserved: set[Coordinate],
        turn: int,
    ) -> tuple[dict[Coordinate, int], dict[Coordinate, int], dict[Coordinate, LootBag], set[Coordinate]]:
        coin_cells: dict[Coordinate, int] = {}
        cheese_cells: dict[Coordinate, int] = {}
        equip_bags: dict[Coordinate, LootBag] = {}
        closed_bags: set[Coordinate] = set()

        def ok(cell: Coordinate) -> bool:
            return (
                cell in passable
                and cell not in exit_cells
                and cell not in reserved
                and trail_dist.get(cell, _BIG) <= _LOOT_BUDGET
            )

        def add_bag(bag: LootBag) -> None:
            cell = bag.position
            if not ok(cell):
                return
            if bag.coins > 0:
                coin_cells[cell] = max(coin_cells.get(cell, 0), bag.coins)
            if bag.cheese > 0:
                cheese_cells[cell] = max(cheese_cells.get(cell, 0), bag.cheese)
            if any(getattr(bag, name) > 0 for name in _EQUIP_SLOTS):
                equip_bags[cell] = bag
            elif bag.coins == 0 and bag.cheese == 0:
                closed_bags.add(cell)

        for stack in arena.coins:
            cell = Coordinate(stack.x, stack.y)
            if ok(cell):
                coin_cells[cell] = max(coin_cells.get(cell, 0), stack.amount or 1)
        for stack in arena.cheese:
            cell = Coordinate(stack.x, stack.y)
            if ok(cell):
                cheese_cells[cell] = max(cheese_cells.get(cell, 0), stack.amount or 1)
        for bag in arena.bags:
            add_bag(bag)

        fresh = turn - _LOOT_FRESH
        for sighting in arena_map.sightings("coins").values():
            cell = sighting.position
            if sighting.last_seen_turn < fresh or not ok(cell) or cell in coin_cells:
                continue
            entity = sighting.entity
            amount = entity[2] if isinstance(entity, list) and len(entity) > 2 else 1
            coin_cells[cell] = amount
        for sighting in arena_map.sightings("cheese").values():
            cell = sighting.position
            if sighting.last_seen_turn < fresh or not ok(cell) or cell in cheese_cells:
                continue
            entity = sighting.entity
            amount = entity[2] if isinstance(entity, list) and len(entity) > 2 else 1
            cheese_cells[cell] = amount
        for sighting in arena_map.sightings("bags").values():
            if sighting.last_seen_turn < fresh or not isinstance(sighting.entity, dict):
                continue
            bag = LootBag.model_validate(sighting.entity)
            cell = bag.position
            if cell in equip_bags or cell in closed_bags or cell in coin_cells or cell in cheese_cells:
                continue
            add_bag(bag)
        return coin_cells, cheese_cells, equip_bags, closed_bags

    def _assign_loot(
        self,
        group: int,
        roster: list[str],
        mice_by_id: dict[str, Mouse],
        per_mouse: dict[str, tuple[dict[Coordinate, int], dict[Coordinate, Coordinate]]],
        arena: ArenaResponse,
        arena_map: ArenaMap,
        passable: set[Coordinate],
        trail_dist: dict[Coordinate, int],
        exit_cells: frozenset[Coordinate],
        reserved: set[Coordinate],
        turn: int,
    ) -> dict[str, Coordinate]:
        coin_cells, cheese_cells, equip_bags, closed_bags = self._loot_candidates(
            arena, arena_map, passable, trail_dist, exit_cells, reserved, turn
        )
        members = [mice_by_id[mid] for mid in roster]
        targets: dict[str, Coordinate] = {}
        taken: set[Coordinate] = set()

        def dist_to(mouse: Mouse, cell: Coordinate) -> int:
            return per_mouse[mouse.id][0].get(cell, _BIG)

        # Revealed equipment bags: priority role with an empty slot, else any empty slot.
        for cell in sorted(equip_bags):
            bag = equip_bags[cell]
            items = [name for name in _EQUIP_SLOTS if getattr(bag, name) > 0]
            priority = [
                m for m in members
                if m.id not in targets
                and any(
                    name in _ROLE_EQUIP_PRIORITY[self._roles[m.id]] and getattr(_equip(m), name) == 0
                    for name in items
                )
            ]
            pool = priority or [
                m for m in members
                if m.id not in targets and any(getattr(_equip(m), name) == 0 for name in items)
            ]
            if not pool:
                continue
            best = min(pool, key=lambda m: (dist_to(m, cell), m.id))
            targets[best.id] = cell
            taken.add(cell)

        # Cheese: the least loaded mouse with spare capacity takes each piece.
        for cell in sorted(cheese_cells):
            if cell in taken:
                continue
            pool = [
                m for m in members
                if m.id not in targets and _pocket(m).cheese < _cheese_cap(m)
            ]
            if not pool:
                continue
            best = min(pool, key=lambda m: (_pocket(m).cheese, dist_to(m, cell), m.id))
            targets[best.id] = cell
            taken.add(cell)

        # Coins: carriers first; when all carriers are full (or none), any mouse with space.
        carriers_space = [
            m for m in members
            if self._roles[m.id] is Role.CARRIER and _pocket(m).coins < _coin_cap(m)
        ]
        coin_pool = carriers_space or [
            m for m in members if _pocket(m).coins < _coin_cap(m)
        ]
        for mouse in coin_pool:
            if mouse.id in targets:
                continue
            options = [
                (dist_to(mouse, cell), -amount, cell)
                for cell, amount in coin_cells.items()
                if cell not in taken and cell not in reserved
            ]
            options = [o for o in options if o[0] < _BIG]
            if not options:
                continue
            cell = min(options)[2]
            targets[mouse.id] = cell
            taken.add(cell)

        # Closed bags: nearest mouse with an empty slot or spare pocket capacity opens it.
        for cell in sorted(closed_bags):
            if cell in taken or cell in reserved:
                continue
            pool = [
                m for m in members
                if m.id not in targets
                and (
                    any(getattr(_equip(m), name) == 0 for name in _EQUIP_SLOTS)
                    or _pocket(m).coins < _coin_cap(m)
                    or _pocket(m).cheese < _cheese_cap(m)
                )
            ]
            if not pool:
                continue
            best = min(pool, key=lambda m: (dist_to(m, cell), m.id))
            targets[best.id] = cell
            taken.add(cell)
        return targets

    def _loot_path(
        self,
        mouse: Mouse,
        speed: int,
        dist: dict[Coordinate, int],
        parent: dict[Coordinate, Coordinate],
        target: Coordinate,
        exit_cells: frozenset[Coordinate],
        reserved: set[Coordinate],
        trap_memory: Mapping[Coordinate, int],
        turn: int,
        known: frozenset[Coordinate],
        stuck: bool,
        trail_dist: dict[Coordinate, int],
    ) -> tuple[Coordinate, ...] | None:
        if target not in dist:
            return None
        path = path_to(parent, mouse.position, target)[:speed]
        path = self._trim_end(path, exit_cells, reserved, trap_memory, turn, allow=target)
        if not path or trail_dist.get(path[-1], _BIG) > _LOOT_BUDGET:
            return None
        if stuck and path[-1] not in known:
            path = path[:-1]
            if not path or trail_dist.get(path[-1], _BIG) > _LOOT_BUDGET:
                return None
        return path

    # --- formation --------------------------------------------------------

    def _plan_scout(
        self,
        mouse: Mouse,
        speed: int,
        dist: dict[Coordinate, int],
        parent: dict[Coordinate, Coordinate],
        field: dict[Coordinate, int],
        frontier: dict[Coordinate, list[Coordinate]],
        exit_cells: frozenset[Coordinate],
        reserved: set[Coordinate],
        known: frozenset[Coordinate],
        walls: frozenset[Coordinate],
        stuck: bool,
        trap_memory: Mapping[Coordinate, int],
        turn: int,
        group: int,
    ) -> tuple[Coordinate, ...] | None:
        # While the exit is unknown the field source is a proxy (nearest known
        # cell to the center). A frontier farther than one turn's walk would
        # otherwise oscillate: the truncated approach never reaches unknown
        # ground, and the gradient pulls the scout back to the proxy source.
        # Keep approaching the chosen frontier step until it is explored.
        if not exit_cells:
            target = self._frontier_targets.get(group)
            if target is not None:
                anchors = frontier.get(target)
                reachable = [a for a in anchors if a in dist] if anchors else []
                if reachable:
                    anchor = min(reachable, key=lambda a: (dist[a], a.x, a.y))
                    path = (path_to(parent, mouse.position, anchor) + (target,))[:speed]
                    path = self._trim_end(path, exit_cells, reserved, trap_memory, turn)
                    if path and stuck and path[-1] not in known:
                        path = path[:-1]
                    if path:
                        return path
                self._frontier_targets.pop(group, None)
        gradient = self._gradient_path(mouse, speed, field, exit_cells, reserved, trap_memory, turn)
        if gradient is not None:
            return gradient
        for anchor, step in self._ranked_frontier(dist, frontier, field, exit_cells, reserved):
            path = (path_to(parent, mouse.position, anchor) + (step,))[:speed]
            path = self._trim_end(path, exit_cells, reserved, trap_memory, turn)
            if not path:
                continue
            if stuck and path[-1] not in known:
                path = path[:-1]
                if not path:
                    continue
            if not exit_cells:
                self._frontier_targets[group] = step
            return path
        return None

    def _gradient_path(
        self,
        mouse: Mouse,
        speed: int,
        field: dict[Coordinate, int],
        exit_cells: frozenset[Coordinate],
        reserved: set[Coordinate],
        trap_memory: Mapping[Coordinate, int],
        turn: int,
    ) -> tuple[Coordinate, ...] | None:
        """Greedy descent; None means no descent possible (try frontier).

        A non-None empty tuple means the descent exists but ends on a forbidden
        cell (exit boundary or reserved): the scout waits instead of exploring.
        """
        if field.get(mouse.position, 0) <= 0:
            return None
        facing_step = _STEP_BY_FACING.get(mouse.facing or "")
        path: list[Coordinate] = []
        cur = mouse.position
        for _ in range(speed):
            cur_field = field.get(cur)
            if cur_field is None or cur_field <= 0:
                break
            candidates = [
                nxt for nxt in neighbors(cur)
                if field.get(nxt, _BIG) == cur_field - 1
            ]
            if not candidates:
                break
            candidates.sort(
                key=lambda c: (
                    0 if (c.x - cur.x, c.y - cur.y) == facing_step else 1, c.x, c.y
                )
            )
            cur = candidates[0]
            path.append(cur)
        if not path:
            return None
        return self._trim_end(tuple(path), exit_cells, reserved, trap_memory, turn)

    def _ranked_frontier(
        self,
        dist: dict[Coordinate, int],
        frontier: dict[Coordinate, list[Coordinate]],
        field: dict[Coordinate, int],
        exit_cells: frozenset[Coordinate],
        reserved: set[Coordinate],
    ) -> list[tuple[Coordinate, Coordinate]]:
        ranked: list[tuple[tuple[int, int, int, int], tuple[Coordinate, Coordinate]]] = []
        for step, anchors in frontier.items():
            if step in reserved or step in exit_cells:
                continue
            reachable = [a for a in anchors if a in dist]
            if not reachable:
                continue
            anchor = min(reachable, key=lambda a: (dist[a], a.x, a.y))
            key = (field.get(anchor, _BIG), dist[anchor], step.x, step.y)
            ranked.append((key, (anchor, step)))
        ranked.sort(key=lambda item: item[0])
        return [pair for _, pair in ranked]

    def _plan_follower(
        self,
        mouse: Mouse,
        speed: int,
        offset: int,
        group: int,
        dist: dict[Coordinate, int],
        parent: dict[Coordinate, Coordinate],
        exit_cells: frozenset[Coordinate],
        reserved: set[Coordinate],
        known: frozenset[Coordinate],
        stuck: bool,
        trap_memory: Mapping[Coordinate, int],
        turn: int,
    ) -> tuple[Coordinate, ...] | None:
        trail = self._planned_trails.get(group)
        if not trail:
            return None
        cells = list(trail)
        for off in range(offset, len(cells) + offset + 1, 2):
            index = max(0, len(cells) - 1 - off)
            target = cells[index]
            if target in exit_cells or target not in dist:
                continue
            path = path_to(parent, mouse.position, target)[:speed]
            path = self._trim_end(path, exit_cells, reserved, trap_memory, turn)
            if not path:
                continue
            if stuck and path[-1] not in known:
                path = path[:-1]
                if not path:
                    continue
            return path
        return None

    @staticmethod
    def _trim_end(
        path: tuple[Coordinate, ...],
        exit_cells: frozenset[Coordinate],
        reserved: set[Coordinate],
        trap_memory: Mapping[Coordinate, int],
        turn: int,
        allow: Coordinate | None = None,
    ) -> tuple[Coordinate, ...]:
        while path:
            end = path[-1]
            if end in exit_cells or (end in reserved and end != allow):
                path = path[:-1]
                continue
            fired = trap_memory.get(end)
            if fired is not None and is_dormant(fired, turn) and not can_stop(fired, turn):
                path = path[:-1]
                continue
            break
        return path

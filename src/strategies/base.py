"""Strategy interface: decides one action per mouse for the current turn."""

from abc import ABC, abstractmethod

from src.commands import MouseCommand
from src.domain.arena_map import ArenaMap
from src.schemas import ArenaResponse


class Strategy(ABC):
    """Turn planner for the squad; a mouse without a command waits in place."""

    @property
    def recall_requested(self) -> bool:
        """Request-level recall flag for this turn (POST /api/move body)."""
        return False

    @abstractmethod
    def decide(self, arena: ArenaResponse, arena_map: ArenaMap) -> list[MouseCommand]:
        """Plan actions from a fresh arena snapshot and the accumulated map."""
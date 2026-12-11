"""Response models for the DatsEscape API."""

from dataclasses import dataclass
from datetime import datetime
from typing import Annotated

from pydantic import BaseModel, BeforeValidator, ConfigDict, Field, JsonValue, PlainSerializer


@dataclass(frozen=True, order=True)
class Coordinate:
    x: int
    y: int

    def as_pair(self) -> tuple[int, int]:
        return self.x, self.y


@dataclass(frozen=True)
class ResourceStack:
    x: int
    y: int
    amount: int | None = None

    def as_tuple(self) -> tuple[int, int] | tuple[int, int, int]:
        if self.amount is None:
            return self.x, self.y
        return self.x, self.y, self.amount


def _parse_coordinate(value: object) -> object:
    if isinstance(value, (list, tuple)) and len(value) == 2:
        return dict(zip(("x", "y"), value))
    return value


def _parse_resource_stack(value: object) -> object:
    if isinstance(value, (list, tuple)) and len(value) == 3:
        if value[2] is None:
            raise ValueError("A three-element resource stack requires an amount")
        return dict(zip(("x", "y", "amount"), value))
    return _parse_coordinate(value)


_APICoordinate = Annotated[
    Coordinate, BeforeValidator(_parse_coordinate), PlainSerializer(Coordinate.as_pair)
]
_APIResourceStack = Annotated[
    ResourceStack, BeforeValidator(_parse_resource_stack), PlainSerializer(ResourceStack.as_tuple)
]


class APIModel(BaseModel):
    model_config = ConfigDict(extra="allow", validate_by_name=True, serialize_by_alias=True)


class Pocket(APIModel):
    coins: int = 0
    cheese: int = 0


class Mouse(APIModel):
    id: str
    position: _APICoordinate
    facing: str | None = None
    speed: int | None = None
    hp: int | None = None
    pocket: Pocket | None = None
    equipment: JsonValue = None


class EnemyMouse(Mouse):
    seen_by: list[str] = Field(default_factory=list, alias="seenBy")


class MoveResult(APIModel):
    mouse_id: str = Field(alias="mouseId")
    requested: int
    steps: int
    completed: bool
    reason: str | None = None
    position: _APICoordinate


class ArenaResponse(APIModel):
    round_id: str = Field(alias="roundId")
    turn_no: int = Field(alias="turnNo")
    next_turn_in: float = Field(alias="nextTurnIn")
    mice: list[Mouse] = Field(default_factory=list)
    enemy: list[EnemyMouse] = Field(default_factory=list)
    moves: list[MoveResult] = Field(default_factory=list)
    cells: list[_APICoordinate] = Field(default_factory=list)
    walls: list[_APICoordinate] = Field(default_factory=list)
    coins: list[_APIResourceStack] = Field(default_factory=list)
    cheese: list[_APIResourceStack] = Field(default_factory=list)
    boots: list[_APICoordinate] = Field(default_factory=list)
    belts: list[_APICoordinate] = Field(default_factory=list)
    armors: list[_APICoordinate] = Field(default_factory=list)
    caps: list[_APICoordinate] = Field(default_factory=list)
    bags: list[JsonValue] = Field(default_factory=list)
    traps: list[JsonValue] = Field(default_factory=list)
    trap_events: list[JsonValue] = Field(default_factory=list, alias="trapEvents")


class MoveResponse(APIModel):
    code: int
    errors: list[str] = Field(default_factory=list)


class LogEntry(APIModel):
    time: str
    message: str


class RoundInfo(APIModel):
    name: str
    status: str
    start_at: datetime = Field(alias="startAt")
    end_at: datetime = Field(alias="endAt")
    duration: int
    repeat: int | None = None


class RoundsResponse(APIModel):
    event_id: str = Field(alias="eventId")
    now: datetime
    rounds: list[RoundInfo] = Field(default_factory=list)

"""Response models for the DatsEscape API."""

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, JsonValue

Coordinate = tuple[int, int]
ResourceStack = tuple[int, int, int]


class APIModel(BaseModel):
    model_config = ConfigDict(extra="allow", validate_by_name=True, serialize_by_alias=True)


class Pocket(APIModel):
    coins: int = 0
    cheese: int = 0


class Mouse(APIModel):
    id: str
    position: Coordinate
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
    position: Coordinate


class ArenaResponse(APIModel):
    round_id: str = Field(alias="roundId")
    turn_no: int = Field(alias="turnNo")
    next_turn_in: float = Field(alias="nextTurnIn")
    mice: list[Mouse] = Field(default_factory=list)
    enemy: list[EnemyMouse] = Field(default_factory=list)
    moves: list[MoveResult] = Field(default_factory=list)
    cells: list[Coordinate] = Field(default_factory=list)
    walls: list[Coordinate] = Field(default_factory=list)
    coins: list[ResourceStack] = Field(default_factory=list)
    cheese: list[ResourceStack] = Field(default_factory=list)
    boots: list[Coordinate] = Field(default_factory=list)
    belts: list[Coordinate] = Field(default_factory=list)
    armors: list[Coordinate] = Field(default_factory=list)
    caps: list[Coordinate] = Field(default_factory=list)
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

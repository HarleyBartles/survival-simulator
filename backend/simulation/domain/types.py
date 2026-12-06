from typing import Any, Literal, NotRequired, TypedDict


class DecisionRequest(TypedDict):
    id: str
    person_id: str
    moment: int
    context: dict[str, Any]
    options: list[dict[str, str]]


class DecisionAnswer(TypedDict):
    request_id: str
    option_id: str
    evidence: dict[str, Any]


class Event(TypedDict):
    id: str
    moment: int
    kind: str
    actors: list[str]
    location: str
    data: dict[str, Any]


class Intention(TypedDict):
    id: str
    kind: str
    target: str | None
    status: Literal['active', 'paused', 'completed', 'abandoned']
    started_at: int
    reason: str
    ended_at: NotRequired[int]
    end_reason: NotRequired[str]


class Approach(TypedDict):
    id: str
    kind: str
    target: str | None
    intention_id: str


class Attempt(TypedDict):
    intention_id: str
    approach: str
    target: str | None
    time: int
    outcome: str
    observed_change: str | None


class TravelActivity(TypedDict):
    id: str
    kind: Literal['travel']
    origin: str
    destination: str
    started_at: int
    ends_at: int
    pace: str
    status: Literal['travelling', 'interrupted', 'arrived', 'cancelled']


KnownConnection = TypedDict('KnownConnection', {'from': str, 'to': str})


WorldState = dict[str, Any]

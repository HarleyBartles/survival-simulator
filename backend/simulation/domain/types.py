from typing import Any, TypedDict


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


WorldState = dict[str, Any]

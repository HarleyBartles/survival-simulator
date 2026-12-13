"""Freeze System One Choice request bodies without sending them."""

from __future__ import annotations

import hashlib
from typing import Any

import httpx


def freeze_choice_request(packet: Any, model: str) -> dict[str, Any]:
    """Serialize a typed decision packet exactly as the provider client will."""
    from world.decision import build_decision_body

    body, _criteria = build_decision_body(packet, model)
    raw = httpx.Request("POST", "http://127.0.0.1/v1/systemone", json=body).read()
    request_json = raw.decode("utf-8")
    return {
        "body": body,
        "request_json": request_json,
        "request_sha256": hashlib.sha256(raw).hexdigest(),
    }

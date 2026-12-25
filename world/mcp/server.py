"""MCP tools backed by the local Survival Simulator HTTP API."""

from __future__ import annotations

import json
import os
import re
import sys
import asyncio
from pathlib import Path
from typing import Any
from uuid import UUID

from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ToolError

from world.mcp.api import McpApiError, SimulationApi
from world.mcp.lifecycle import ApplicationLifecycle, LifecycleError


MAX_OUTPUT_BYTES = 48_000
PERSON_CODE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
MAX_ID = 9_223_372_036_854_775_807


def _checked(value: dict[str, Any]) -> dict[str, Any]:
    if len(json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode("utf-8")) > MAX_OUTPUT_BYTES:
        raise ToolError("result_too_large: reduce the history page limit")
    return value


def create_server(api: SimulationApi, lifecycle: ApplicationLifecycle | None = None) -> MCPServer:
    server = MCPServer(
        "survival-simulator-local",
        version="0.1.0",
        instructions=("Control one explicitly configured local Survival Simulator worktree and its Runs. "
                      "Use get_app_status, start_app, and stop_app for its database, API, and Run dispatcher. "
                      "Run creation persists initial state; advance commands remain pending until their receipt completes."),
        log_level="WARNING",
    )

    @server.tool()
    async def list_runs(
        limit: int = 20,
        before_id: int | None = None,
        status: str | None = None,
        execution_version: str | None = "v3",
        provider: str | None = None,
        scenario_prefix: str | None = None,
    ) -> dict[str, Any]:
        """List a bounded, newest-first page of Runs with optional filters."""
        if not 1 <= limit <= 50:
            raise ToolError("invalid_request: limit must be between 1 and 50")
        if before_id is not None and not 1 <= before_id <= MAX_ID:
            raise ToolError("invalid_request: before_id must be a positive 64-bit integer")
        if status is not None and len(status) > 32:
            raise ToolError("invalid_request: status is too long")
        if execution_version is not None and execution_version not in {"v2", "v3"}:
            raise ToolError("invalid_request: execution_version must be v2 or v3")
        if provider is not None and len(provider) > 32:
            raise ToolError("invalid_request: provider is too long")
        if scenario_prefix is not None and not 1 <= len(scenario_prefix) <= 100:
            raise ToolError("invalid_request: scenario_prefix must contain 1 to 100 characters")
        try:
            page = await api.list_runs(
                limit=limit, before_id=before_id, status=status,
                execution_version=execution_version, provider=provider,
                scenario_prefix=scenario_prefix,
            )
        except McpApiError as error:
            raise ToolError(str(error)) from error
        fields = ("id", "execution_version", "scenario", "status", "simulation_time",
                  "clock", "revision", "provider", "seed")
        return _checked({
            "runs": [{key: run.get(key) for key in fields} for run in page.get("runs", [])],
            "has_older": page.get("has_older", False),
            "next_before_id": page.get("next_before_id"),
            "limit": page.get("limit", limit),
        })

    @server.tool()
    async def get_run(run_id: int) -> dict[str, Any]:
        """Read concise status, time, revision, pending decisions, and summary for one Run."""
        if not 1 <= run_id <= MAX_ID:
            raise ToolError("invalid_request: run_id must be a positive 64-bit integer")
        try:
            run = await api.get_run(run_id)
        except McpApiError as error:
            raise ToolError(str(error)) from error
        events = run.get("recent_events", [])
        people = run.get("people_preview", [])
        return _checked({
            "run_id": run["id"],
            "execution_version": run.get("execution_version"),
            "scenario": run.get("scenario"),
            "status": run.get("status"),
            "simulation_time": run.get("simulation_time"),
            "clock": run.get("clock"),
            "revision": run.get("revision"),
            "pending_decisions": run.get("pending_decisions", [])[:10],
            "pending_decisions_truncated": run.get("pending_decisions_truncated", False),
            "available_person_choice": run.get("available_person_choice", False),
            "summary": {
                "counts": run.get("counts", {}),
                "people": [{"code": person.get("code"), "role": person.get("role"),
                            "location": person.get("location"),
                            "intention": person.get("intention_label")}
                           for person in people[:20]],
                "recent_events": [{"sequence": event.get("sequence"),
                                   "time": event.get("time"), "kind": event.get("kind"),
                                   "actors": event.get("actors", [])}
                                  for event in events[-5:]],
            },
        })

    @server.tool()
    async def get_person(run_id: int, person_code: str) -> dict[str, Any]:
        """Read one person's situation, pressures, activities, and frozen available decisions."""
        if not 1 <= run_id <= MAX_ID or not PERSON_CODE.fullmatch(person_code):
            raise ToolError("invalid_request: run_id or person_code is invalid")
        try:
            person = await api.get_person(run_id, person_code)
        except McpApiError as error:
            raise ToolError(str(error)) from error
        return _checked({
            "run_id": person["run_id"],
            "revision": person["revision"],
            "person_code": person["id"],
            "name": person.get("name"),
            "role": person.get("role"),
            "location": person.get("location"),
            "needs": person.get("needs", {}),
            "conditions": person.get("conditions", {}),
            "intention": person.get("intention_label"),
            "activities": person.get("activities", [])[-10:],
            "available_decisions": person.get("available_decisions", []),
            "decision_options_status": person.get("decision_options_status", "none_frozen"),
            "run_choice_boundary_available": person.get("run_choice_boundary_available", False),
            "active_sleep": person.get("active_sleep"),
        })

    @server.tool()
    async def get_history(
        run_id: int,
        person_code: str | None = None,
        stream: str = "events",
        limit: int = 20,
        before_sequence: int | None = None,
        before_id: int | None = None,
        before_created_sequence: int | None = None,
    ) -> dict[str, Any]:
        """Read one bounded Run event page or one person's event, activity, or decision page."""
        if not 1 <= run_id <= MAX_ID or not 1 <= limit <= 25:
            raise ToolError("invalid_request: run_id must be positive and limit must be 1 to 25")
        if person_code is not None and not PERSON_CODE.fullmatch(person_code):
            raise ToolError("invalid_request: person_code is invalid")
        if stream not in {"events", "activities", "decisions"}:
            raise ToolError("invalid_request: stream must be events, activities, or decisions")
        cursors = [before_sequence, before_id, before_created_sequence]
        if any(value is not None and not 1 <= value <= MAX_ID for value in cursors):
            raise ToolError("invalid_request: cursor values must be positive")
        if person_code is None:
            if stream != "events" or before_id is not None or before_created_sequence is not None:
                raise ToolError("invalid_request: Run history supports only the event stream")
        elif stream == "events" and (before_id is not None or before_created_sequence is not None):
            raise ToolError("invalid_request: event history uses before_sequence")
        elif stream == "decisions" and (before_sequence is not None or before_created_sequence is not None):
            raise ToolError("invalid_request: decision history uses before_id")
        elif stream == "activities" and (before_sequence is not None
                or ((before_id is None) != (before_created_sequence is None))):
            raise ToolError("invalid_request: activity history uses both activity cursor fields")
        try:
            result = await api.get_history(
                run_id, person_code=person_code, stream=stream, limit=limit,
                before_sequence=before_sequence, before_id=before_id,
                before_created_sequence=before_created_sequence,
            )
        except McpApiError as error:
            raise ToolError(str(error)) from error
        return _checked({"run_id": run_id, "person_code": person_code,
                         "stream": stream, **result})

    @server.tool()
    async def advance_run(run_id: int, idempotency_key: str) -> dict[str, Any]:
        """Submit one existing advance command; queued does not mean completed."""
        if not 1 <= run_id <= MAX_ID or not 1 <= len(idempotency_key) <= 128:
            raise ToolError("invalid_request: run_id and idempotency_key are required")
        if idempotency_key.strip() != idempotency_key:
            raise ToolError("invalid_request: idempotency_key cannot have leading or trailing spaces")
        try:
            receipt = await api.advance_run(run_id, idempotency_key)
            return _checked({"run_id": run_id, "complete": receipt.get("status") == "complete",
                             **receipt})
        except McpApiError as error:
            raise ToolError(str(error)) from error

    @server.tool()
    async def get_command(run_id: int, command_id: UUID) -> dict[str, Any]:
        """Read one durable command status and its result only after completion."""
        if not 1 <= run_id <= MAX_ID:
            raise ToolError("invalid_request: run_id must be a positive 64-bit integer")
        try:
            receipt = await api.get_command(run_id, command_id)
            return _checked({"run_id": run_id, "complete": receipt.get("status") == "complete",
                             **receipt})
        except McpApiError as error:
            raise ToolError(str(error)) from error

    @server.tool()
    async def get_run_setup() -> dict[str, Any]:
        """Read supported v3 start options, setting defaults, and decision-provider choices."""
        try:
            return _checked(await api.get_run_setup())
        except McpApiError as error:
            raise ToolError(str(error)) from error

    @server.tool()
    async def create_run(
        idempotency_key: str,
        guest_count: int,
        scenario_code: str | None = None,
        start_time: int | None = None,
        cook_count: int | None = None,
        housekeeper_count: int | None = None,
        provider: str | None = None,
        meal_preparation_seconds: int | None = None,
        meal_eating_seconds: int | None = None,
        room_cleaning_seconds: int | None = None,
        restaurant_tables: int | None = None,
        seed: int | None = None,
    ) -> dict[str, Any]:
        """Create a v3 Run idempotently; this does not start execution or call a provider."""
        if (not 1 <= len(idempotency_key) <= 128
                or idempotency_key.strip() != idempotency_key):
            raise ToolError("invalid_request: idempotency_key must contain 1 to 128 characters")
        try:
            contract = await api.get_run_setup()
            setup = contract["setup"]
            scenario = scenario_code or setup["scenario"]["code"]
            provider_code = provider or contract["default_provider"]
            allowed_providers = {item.get("code") for item in contract["providers"]}
            if scenario != setup["scenario"]["code"]:
                raise ToolError("invalid_request: scenario_code is not supported by current setup")
            if type(guest_count) is not int or guest_count not in setup["guest_count_options"]:
                raise ToolError("invalid_request: guest_count is not supported by current setup")
            if provider_code not in allowed_providers:
                raise ToolError("invalid_request: provider is not supported by the decision-provider catalog")

            start_defaults = setup["start"]
            settings_defaults = setup["settings"]
            meal_seconds = (meal_preparation_seconds
                            if meal_preparation_seconds is not None
                            else settings_defaults["meal_preparation_seconds"]["default"])
            eating_seconds = (meal_eating_seconds
                              if meal_eating_seconds is not None
                              else settings_defaults["meal_eating_seconds"]["default"])
            cleaning_seconds = (room_cleaning_seconds
                                if room_cleaning_seconds is not None
                                else settings_defaults["room_cleaning_seconds"]["default"])
            for name, value in (("meal_preparation_seconds", meal_seconds),
                                ("meal_eating_seconds", eating_seconds)):
                setting = settings_defaults[name]
                if (type(value) is not int or value < setting["min"]
                        or value > setting["max"]):
                    raise ToolError(
                        f"invalid_request: {name} must be between "
                        f"{setting['min']} and {setting['max']} seconds"
                    )
            if cleaning_seconds not in settings_defaults["room_cleaning_seconds"]["options"]:
                raise ToolError("invalid_request: room_cleaning_seconds is not a supported setup option")

            start = {
                "code": scenario,
                "start_time": start_defaults["start_time"] if start_time is None else start_time,
                "guest_count": guest_count,
                "cook_count": start_defaults["cook_count"] if cook_count is None else cook_count,
                "housekeeper_count": (start_defaults["housekeeper_count"]
                                      if housekeeper_count is None else housekeeper_count),
            }
            settings = {
                "meal_preparation_seconds": meal_seconds,
                "meal_eating_seconds": eating_seconds,
                "room_cleaning_seconds": cleaning_seconds,
                "restaurant_tables": (settings_defaults["restaurant_tables"]["default"]
                                      if restaurant_tables is None else restaurant_tables),
            }
            if seed is not None:
                settings["seed"] = seed
            result = await api.create_run(
                {"start": start, "settings": settings, "provider": provider_code},
                idempotency_key,
            )
        except ToolError:
            raise
        except (KeyError, TypeError) as error:
            raise ToolError("invalid_api_response: setup contract is incomplete") from error
        except McpApiError as error:
            raise ToolError(str(error)) from error

        if result.get("status") == "unknown":
            return _checked({
                "status": "unknown", "idempotency_key": idempotency_key,
                "error": "creation_outcome_unknown",
                "message": "The API outcome could not be reconciled. Retry only with this same key and configuration.",
            })
        if not isinstance(result.get("id"), int):
            raise ToolError("invalid_api_response: Run creation did not return a persisted Run ID")
        return _checked({
            "status": ("reconciled" if result.get("reconciled") else
                       "replayed" if result.get("idempotent_replay") else "created"),
            "idempotency_key": idempotency_key,
            "run_id": result["id"],
            "execution_version": result.get("execution_version"),
            "scenario": result.get("scenario"),
            "provider": result.get("provider"),
            "run_status": result.get("status"),
            "simulation_time": result.get("simulation_time"),
            "revision": result.get("revision"),
            "worker_lease": result.get("worker_lease", {}).get("status"),
            "effective_configuration": result.get("configuration"),
        })

    @server.tool()
    async def get_app_status() -> dict[str, Any]:
        """Report the configured worktree database, API, dispatcher and schema state."""
        if lifecycle is None:
            raise ToolError("invalid_configuration: explicit worktree lifecycle settings are unavailable")
        try:
            return _checked(await asyncio.to_thread(lifecycle.status))
        except LifecycleError as error:
            raise ToolError(str(error)) from error

    @server.tool()
    async def start_app() -> dict[str, Any]:
        """Start the configured worktree database, API and durable Run dispatcher."""
        if lifecycle is None:
            raise ToolError("invalid_configuration: explicit worktree lifecycle settings are unavailable")
        try:
            result = await asyncio.to_thread(lifecycle.start)
            return _checked(result)
        except LifecycleError as error:
            try:
                state = await asyncio.to_thread(lifecycle.status)
            except LifecycleError:
                state = None
            return _checked({"ready": False, "error": str(error), "state": state})

    @server.tool()
    async def stop_app() -> dict[str, Any]:
        """Stop configured worktree services while preserving its database and Runs."""
        if lifecycle is None:
            raise ToolError("invalid_configuration: explicit worktree lifecycle settings are unavailable")
        try:
            return _checked(await asyncio.to_thread(lifecycle.stop))
        except LifecycleError as error:
            raise ToolError(str(error)) from error

    return server


async def run_local_server() -> None:
    base_url = os.environ.get("SURVIVAL_MCP_API_BASE_URL", "")
    expected_database = os.environ.get("SURVIVAL_MCP_EXPECTED_DATABASE_NAME", "")
    worktree_root = os.environ.get("SURVIVAL_MCP_WORKTREE_ROOT", "")
    lifecycle = ApplicationLifecycle(Path(worktree_root), expected_database, base_url)
    api = SimulationApi(base_url, expected_database)
    try:
        await create_server(api, lifecycle).run_stdio_async()
    finally:
        await api.close()


def main() -> None:
    import asyncio

    try:
        asyncio.run(run_local_server())
    except (McpApiError, LifecycleError) as error:
        print(f"MCP startup failed: {error}", file=sys.stderr)
        raise SystemExit(2) from error


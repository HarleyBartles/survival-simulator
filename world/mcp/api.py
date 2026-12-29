"""Bounded HTTP client for local Survival Simulator API routes."""

from __future__ import annotations

from dataclasses import dataclass
from urllib.parse import urlparse

import httpx


@dataclass
class McpApiError(Exception):
    code: str
    message: str
    status_code: int | None = None

    def __str__(self):
        return f"{self.code}: {self.message}"


class SimulationApi:
    def __init__(self, base_url: str, expected_database_name: str, *, transport=None):
        parsed = urlparse(base_url)
        if (parsed.scheme != "http" or parsed.hostname not in {"localhost", "127.0.0.1", "::1"}
                or parsed.username or parsed.password or parsed.query or parsed.fragment
                or parsed.path not in {"", "/"}):
            raise McpApiError("invalid_configuration", "API URL must be an explicit loopback HTTP origin")
        if not expected_database_name or len(expected_database_name) > 128:
            raise McpApiError("invalid_configuration", "Expected database identity is required")
        self.base_url = base_url.rstrip("/")
        self.expected_database_name = expected_database_name
        self._client = httpx.AsyncClient(
            base_url=self.base_url,
            timeout=httpx.Timeout(10.0, connect=2.0),
            follow_redirects=False,
            trust_env=False,
            transport=transport,
        )

    async def close(self):
        await self._client.aclose()

    async def verify(self, *, require_run_creation=False):
        try:
            health = await self._get("/api/health/")
        except McpApiError as error:
            if error.status_code == 503:
                raise McpApiError("schema_unavailable", "Configured API schema is unavailable") from error
            raise
        if (health.get("status") != "ok" or health.get("schema") != "current"
                or health.get("engine") != "simpy"):
            raise McpApiError("schema_unavailable", "Configured API is not on the current SimPy schema")
        identity = await self._get("/api/mcp/identity/")
        if (identity.get("service") != "survival-simulator"
                or identity.get("database_name") != self.expected_database_name
                or identity.get("schema") != "current"
                or identity.get("engine") != "simpy"):
            raise McpApiError("api_identity_mismatch", "Configured API does not match the expected worktree identity")
        if (require_run_creation
                and (identity.get("capabilities") or {}).get("v3_run_creation_idempotency") != 1):
            raise McpApiError(
                "api_capability_unavailable",
                "Configured API does not support idempotent v3 Run creation",
            )
        return identity

    async def get_run_setup(self):
        await self.verify()
        setup = await self._get("/api/runs/v3/setup/")
        provider_catalog = await self._get("/api/decision-providers/")
        providers = provider_catalog.get("providers", [])
        return {
            "setup": setup,
            "default_provider": provider_catalog.get("default_provider"),
            "providers": [{key: item.get(key) for key in ("code", "label", "default", "status")}
                          for item in providers],
        }

    async def create_run(self, payload, idempotency_key):
        await self.verify(require_run_creation=True)
        headers = {"Idempotency-Key": idempotency_key}
        try:
            return await self._request("POST", "/api/runs/v3/", headers=headers, json=payload)
        except McpApiError as error:
            if error.code != "api_unavailable":
                raise

        try:
            existing = await self._request(
                "POST", "/api/runs/v3/by-idempotency-key/", headers=headers, json=payload,
            )
            return {**existing, "reconciled": True}
        except McpApiError as error:
            if error.code == "idempotency_key_conflict":
                raise
            if error.code != "not_found":
                return {"status": "unknown", "idempotency_key": idempotency_key,
                        "error": "creation_outcome_unknown"}

        # The API persists a unique key and payload hash, so this replay cannot create a duplicate.
        try:
            return await self._request("POST", "/api/runs/v3/", headers=headers, json=payload)
        except McpApiError as error:
            if error.code != "api_unavailable":
                raise
        try:
            existing = await self._request(
                "POST", "/api/runs/v3/by-idempotency-key/", headers=headers, json=payload,
            )
            return {**existing, "reconciled": True}
        except McpApiError as error:
            if error.code == "idempotency_key_conflict":
                raise
            return {"status": "unknown", "idempotency_key": idempotency_key,
                    "error": "creation_outcome_unknown"}

    async def list_runs(self, *, limit, before_id, status, execution_version, provider, scenario_prefix):
        params = {"limit": limit}
        for key, value in (("before_id", before_id), ("status", status),
                           ("execution_version", execution_version), ("provider", provider),
                           ("scenario_prefix", scenario_prefix)):
            if value is not None:
                params[key] = value
        return await self._get("/api/runs/", params=params)

    async def get_run(self, run_id):
        return await self._get(f"/api/runs/{run_id}/mcp-summary/")

    async def get_person(self, run_id, person_code):
        return await self._get(f"/api/runs/{run_id}/people/{person_code}/mcp-summary/")

    async def get_history(self, run_id, *, person_code, stream, limit, before_sequence,
                          before_id, before_created_sequence):
        if person_code is None:
            params = {"limit": limit}
            if before_sequence is not None:
                params["before_sequence"] = before_sequence
            return await self._get(f"/api/runs/{run_id}/events/", params=params)
        params = {"limit": limit}
        if stream == "events" and before_sequence is not None:
            params["before_sequence"] = before_sequence
        elif stream == "decisions" and before_id is not None:
            params["before_id"] = before_id
        elif stream == "activities":
            if before_id is not None:
                params["before_id"] = before_id
                params["before_created_sequence"] = before_created_sequence
        return await self._get(
            f"/api/runs/{run_id}/people/{person_code}/history/{stream}/", params=params,
        )

    async def advance_run(self, run_id, idempotency_key):
        return await self._submit_run_command(run_id, "advance", idempotency_key)

    async def resolve_run(self, run_id, idempotency_key, *, expected_revision=None,
                          expected_decision_state_version=None):
        payload = {}
        if expected_revision is not None or expected_decision_state_version is not None:
            payload = {
                "expected_revision": expected_revision,
                "expected_decision_state_version": expected_decision_state_version,
            }
        return await self._submit_run_command(
            run_id, "resolve", idempotency_key, payload=payload,
        )

    async def _submit_run_command(self, run_id, action, idempotency_key, *, payload=None):
        headers = {"Idempotency-Key": idempotency_key}
        request_payload = payload or {}
        try:
            return await self._request(
                "POST", f"/api/runs/{run_id}/{action}/", headers=headers,
                json=request_payload,
            )
        except McpApiError as error:
            if error.code != "api_unavailable":
                raise
            try:
                receipt = await self._get(
                    f"/api/runs/{run_id}/commands/by-idempotency-key/",
                    params={"idempotency_key": idempotency_key},
                )
            except McpApiError:
                return {"status": "unknown", "idempotency_key": idempotency_key,
                        "error": "submission_outcome_unknown"}
            if receipt.get("kind") != action:
                raise McpApiError(
                    "idempotency_key_conflict",
                    "Idempotency key is already used for a different Run command",
                    409,
                )
            return {**receipt, "reconciled": True}

    async def get_command(self, run_id, command_id):
        return await self._get(f"/api/runs/{run_id}/commands/{command_id}/")

    async def _get(self, path, *, params=None):
        return await self._request("GET", path, params=params)

    async def _request(self, method, path, *, params=None, headers=None, json=None):
        try:
            response = await self._client.request(method, path, params=params, headers=headers, json=json)
        except httpx.TransportError as error:
            raise McpApiError("api_unavailable", "Configured API did not respond") from error
        try:
            body = response.json()
        except ValueError:
            body = {}
        if response.status_code >= 400:
            code = body.get("error") if isinstance(body, dict) else None
            code = code or ("not_found" if response.status_code == 404 else "api_error")
            message = body.get("message", code) if isinstance(body, dict) else code
            raise McpApiError(code, message, response.status_code)
        if not isinstance(body, dict):
            raise McpApiError("invalid_api_response", "API response was not a JSON object")
        return body

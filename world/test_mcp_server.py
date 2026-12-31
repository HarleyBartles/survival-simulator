"""MCP protocol adapter behavior and ambiguous-command recovery."""

import json

import httpx
from django.test import SimpleTestCase
try:
    from mcp.server.mcpserver.exceptions import ToolError
except ImportError:  # MCP SDK v1 compatibility for local legacy environments.
    from mcp.server.fastmcp.exceptions import ToolError
from world.mcp.api import McpApiError, SimulationApi
from world.mcp.server import create_server


def json_response(request, body, status=200):
    return httpx.Response(status, json=body, request=request)


def structured_content(result):
    """Read FastMCP's structured return value across SDK result forms."""
    if isinstance(result, tuple):
        return result[1]
    if isinstance(result, dict):
        return result
    return result.structured_content


class SimulationApiIdentityTests(SimpleTestCase):
    def test_endpoint_must_be_loopback_and_explicitly_bound_to_a_database(self):
        with self.assertRaises(McpApiError):
            SimulationApi("http://0.0.0.0:8000", "survival_simulator_wt_test")
        with self.assertRaises(McpApiError):
            SimulationApi("http://127.0.0.1:8000", "")

    async def test_identity_checks_api_schema_and_expected_worktree_database_without_posts(self):
        requests = []

        def handler(request):
            requests.append(request)
            if request.url.path == "/api/health/":
                return json_response(request, {"status": "ok", "engine": "simpy", "schema": "current"})
            return json_response(request, {
                "service": "survival-simulator",
                "database_name": "survival_simulator_wt_expected",
                "engine": "simpy",
                "schema": "current",
                "capabilities": {"v3_run_creation_idempotency": 1},
            })

        api = SimulationApi(
            "http://127.0.0.1:8123", "survival_simulator_wt_expected",
            transport=httpx.MockTransport(handler),
        )
        try:
            identity = await api.verify()
        finally:
            await api.close()

        self.assertEqual(identity["database_name"], "survival_simulator_wt_expected")
        self.assertEqual([request.method for request in requests], ["GET", "GET"])

    async def test_wrong_worktree_database_identity_is_rejected(self):
        def handler(request):
            if request.url.path == "/api/health/":
                return json_response(request, {"status": "ok", "engine": "simpy", "schema": "current"})
            return json_response(request, {
                "service": "survival-simulator", "database_name": "another_worktree",
                "engine": "simpy", "schema": "current",
            })

        api = SimulationApi("http://127.0.0.1:8123", "expected_worktree",
                            transport=httpx.MockTransport(handler))
        try:
            with self.assertRaises(McpApiError) as raised:
                await api.verify()
        finally:
            await api.close()

        self.assertEqual(raised.exception.code, "api_identity_mismatch")

    async def test_stale_schema_stops_startup_before_identity_or_tool_calls(self):
        seen_paths = []

        def handler(request):
            seen_paths.append(request.url.path)
            return json_response(request, {
                "status": "unavailable", "engine": "simpy", "schema": "migrations_pending",
            }, status=503)

        api = SimulationApi("http://127.0.0.1:8123", "expected_worktree",
                            transport=httpx.MockTransport(handler))
        try:
            with self.assertRaises(McpApiError) as raised:
                await api.verify()
        finally:
            await api.close()

        self.assertEqual(raised.exception.code, "schema_unavailable")
        self.assertEqual(seen_paths, ["/api/health/"])


class McpServerToolTests(SimpleTestCase):
    @staticmethod
    def _setup_contract():
        return {
            "schema_version": 3,
            "scenario": {"code": "first_hotel"},
            "start": {"start_time": 64_800, "guest_count": 12,
                      "cook_count": 4, "housekeeper_count": 2},
            "guest_count_options": [1, 4],
            "settings": {
                "meal_preparation_seconds": {"default": 300, "min": 1, "max": 32767},
                "meal_eating_seconds": {"default": 600, "min": 1, "max": 32767},
                "room_cleaning_seconds": {"default": 600, "options": [300, 600]},
                "restaurant_tables": {"default": 8, "default_by_guest_count": {"1": 1, "4": 2}},
            },
        }

    @staticmethod
    def _creation_identity(request):
        if request.url.path == "/api/health/":
            return json_response(request, {"status": "ok", "engine": "simpy", "schema": "current"})
        return json_response(request, {
            "service": "survival-simulator", "database_name": "test_db",
            "engine": "simpy", "schema": "current",
            "capabilities": {"v3_run_creation_idempotency": 1},
        })

    async def test_setup_discovery_remains_a_separate_read_only_tool(self):
        requests = []

        def handler(request):
            requests.append(request)
            if request.url.path in {"/api/health/", "/api/mcp/identity/"}:
                return self._creation_identity(request)
            if request.url.path == "/api/runs/v3/setup/":
                return json_response(request, self._setup_contract())
            if request.url.path == "/api/decision-providers/":
                return json_response(request, {"default_provider": "scripted", "providers": [
                    {"code": "scripted", "label": "Scripted", "default": True, "status": "ready"},
                ]})
            self.fail(f"unexpected request {request.method} {request.url}")

        api = SimulationApi("http://127.0.0.1:8123", "test_db",
                            transport=httpx.MockTransport(handler))
        try:
            result = await create_server(api).call_tool("get_run_setup", {})
        finally:
            await api.close()

        self.assertEqual(structured_content(result)["setup"]["start"]["guest_count"], 12)
        self.assertEqual(structured_content(result)["default_provider"], "scripted")
        self.assertTrue(all(request.method == "GET" for request in requests))

    async def test_start_app_tool_runs_while_api_is_down(self):
        requests = []

        def handler(request):
            requests.append(request)
            raise AssertionError("start_app must not contact the API")

        class Lifecycle:
            def start(self):
                return {"worktree_root": "Z:/owned/worktree", "ready": True}

        api = SimulationApi("http://127.0.0.1:8123", "test_db",
                            transport=httpx.MockTransport(handler))
        try:
            result = await create_server(api, Lifecycle()).call_tool("start_app", {})
        finally:
            await api.close()

        self.assertTrue(structured_content(result)["ready"])
        self.assertEqual(structured_content(result)["worktree_root"], "Z:/owned/worktree")
        self.assertEqual(requests, [])

    async def test_create_run_returns_persisted_identity_and_does_not_start_execution(self):
        requests = []
        receipt = {
            "id": 91, "execution_version": "v3", "scenario": "first_hotel",
            "provider": "system_one", "status": "ready", "simulation_time": 64_800,
            "revision": 0, "worker_lease": {"status": "unclaimed"},
            "configuration": {
                "start": {"guest_count": 1},
                "effective_settings": {
                    "seed": 41,
                    "meal_service_windows": {
                        "breakfast": {"start_seconds": 25_200, "end_seconds": 32_400},
                        "lunch": {"start_seconds": 43_200, "end_seconds": 50_400},
                        "dinner": {"start_seconds": 64_800, "end_seconds": 79_200},
                    },
                },
            },
        }

        def handler(request):
            requests.append(request)
            if request.url.path in {"/api/health/", "/api/mcp/identity/"}:
                return self._creation_identity(request)
            if request.method == "POST" and request.url.path == "/api/runs/v3/":
                self.assertEqual(request.headers["Idempotency-Key"], "mcp-create-91")
                body = __import__("json").loads(request.content)
                self.assertEqual(body, {
                    "start": {"guest_count": 1},
                    "settings": {"meal_slot_capacity": 6},
                    "provider": "system_one",
                })
                return json_response(request, receipt, status=201)
            self.fail(f"unexpected request {request.method} {request.url}")

        api = SimulationApi("http://127.0.0.1:8123", "test_db",
                            transport=httpx.MockTransport(handler))
        try:
            result = await create_server(api).call_tool("create_run", {
                "idempotency_key": "mcp-create-91", "guest_count": 1,
                "meal_slot_capacity": 6, "provider": "system_one",
            })
        finally:
            await api.close()

        self.assertEqual(structured_content(result)["status"], "created")
        self.assertEqual(structured_content(result)["run_id"], 91)
        self.assertEqual(structured_content(result)["effective_configuration"], receipt["configuration"])
        self.assertEqual(structured_content(result)["revision"], 0)
        self.assertEqual(structured_content(result)["worker_lease"], "unclaimed")
        self.assertEqual([request.method for request in requests].count("POST"), 1)
        self.assertFalse(any(request.url.path in {"/api/runs/v3/setup/", "/api/decision-providers/"}
                             for request in requests))
        self.assertTrue(all(request.url.path not in {"/api/advance/", "/api/resolve/"}
                            for request in requests))

    async def test_creation_delegates_validation_to_api_without_fetching_setup(self):
        requests = []

        def handler(request):
            requests.append(request)
            if request.url.path in {"/api/health/", "/api/mcp/identity/"}:
                return self._creation_identity(request)
            if request.method == "POST" and request.url.path == "/api/runs/v3/":
                return json_response(request, {"error": "guest_count unsupported"}, status=400)
            self.fail(f"unexpected request {request.method} {request.url}")

        api = SimulationApi("http://127.0.0.1:8123", "test_db",
                            transport=httpx.MockTransport(handler))
        server = create_server(api)
        try:
            with self.assertRaisesRegex(ToolError, "guest_count unsupported"):
                await server.call_tool("create_run", {
                    "idempotency_key": "mcp-create-invalid-population", "guest_count": 3,
                })
        finally:
            await api.close()

        self.assertEqual([request.method for request in requests].count("POST"), 1)
        self.assertFalse(any(request.url.path == "/api/runs/v3/setup/" for request in requests))

    async def test_creation_timeout_reconciles_the_durable_run_without_retrying_post(self):
        posts = []

        def handler(request):
            if request.url.path in {"/api/health/", "/api/mcp/identity/"}:
                return self._creation_identity(request)
            if request.method == "POST" and request.url.path == "/api/runs/v3/":
                posts.append(request)
                raise httpx.ReadTimeout("response lost", request=request)
            if request.method == "POST" and request.url.path.endswith("by-idempotency-key/"):
                self.assertEqual(request.headers["Idempotency-Key"], "mcp-create-92")
                return json_response(request, {
                    "id": 92, "execution_version": "v3", "scenario": "first_hotel",
                    "provider": "scripted", "status": "ready", "simulation_time": 64_800,
                    "revision": 0, "worker_lease": {"status": "unclaimed"},
                    "configuration": {"start": {"guest_count": 1}, "settings": {"seed": 42}},
                    "idempotent_replay": True,
                })
            self.fail(f"unexpected request {request.method} {request.url}")

        api = SimulationApi("http://127.0.0.1:8123", "test_db",
                            transport=httpx.MockTransport(handler))
        try:
            result = await api.create_run({"start": {}, "settings": {}}, "mcp-create-92")
        finally:
            await api.close()

        self.assertEqual(result["id"], 92)
        self.assertTrue(result["reconciled"])
        self.assertEqual(len(posts), 1)

    async def test_creation_remote_protocol_error_reconciles_the_durable_run(self):
        posts = []
        reconciliations = []

        def handler(request):
            if request.url.path in {"/api/health/", "/api/mcp/identity/"}:
                return self._creation_identity(request)
            if request.method == "POST" and request.url.path == "/api/runs/v3/":
                posts.append(request)
                raise httpx.RemoteProtocolError(
                    "Server disconnected without sending a response.", request=request,
                )
            if request.method == "POST" and request.url.path.endswith("by-idempotency-key/"):
                reconciliations.append(request)
                return json_response(request, {
                    "id": 93, "execution_version": "v3", "scenario": "first_hotel",
                    "provider": "scripted", "status": "ready", "simulation_time": 64_800,
                    "revision": 0, "worker_lease": {"status": "unclaimed"},
                    "configuration": {"start": {"guest_count": 1}, "settings": {"seed": 43}},
                    "idempotent_replay": True,
                })
            self.fail(f"unexpected request {request.method} {request.url}")

        api = SimulationApi("http://127.0.0.1:8123", "test_db",
                            transport=httpx.MockTransport(handler))
        try:
            result = await api.create_run({"start": {}, "settings": {}}, "mcp-create-93")
        finally:
            await api.close()

        self.assertEqual(result["id"], 93)
        self.assertTrue(result["reconciled"])
        self.assertEqual(len(posts), 1)
        self.assertEqual(len(reconciliations), 1)

    async def test_unknown_creation_outcome_is_explicit_after_same_key_retry_is_unresolved(self):
        post_count = 0

        def handler(request):
            nonlocal post_count
            if request.url.path in {"/api/health/", "/api/mcp/identity/"}:
                return self._creation_identity(request)
            if request.method == "POST" and request.url.path == "/api/runs/v3/":
                post_count += 1
                raise httpx.ReadTimeout("response lost", request=request)
            return json_response(request, {"error": "not_found"}, status=404)

        api = SimulationApi("http://127.0.0.1:8123", "test_db",
                            transport=httpx.MockTransport(handler))
        try:
            result = await api.create_run({"start": {}, "settings": {}}, "mcp-create-unknown")
        finally:
            await api.close()

        self.assertEqual(result, {
            "status": "unknown", "idempotency_key": "mcp-create-unknown",
            "error": "creation_outcome_unknown",
        })
        self.assertEqual(post_count, 2)

    async def test_lost_post_conflict_is_reconciled_as_conflict_not_success(self):
        create_posts = 0
        reconcile_posts = 0

        def handler(request):
            nonlocal create_posts, reconcile_posts
            if request.url.path in {"/api/health/", "/api/mcp/identity/"}:
                return self._creation_identity(request)
            if request.method == "POST" and request.url.path == "/api/runs/v3/":
                create_posts += 1
                raise httpx.ReadTimeout("response lost", request=request)
            if request.method == "POST" and request.url.path.endswith("by-idempotency-key/"):
                reconcile_posts += 1
                return json_response(request, {
                    "error": "idempotency_key_conflict",
                    "message": "key belongs to another effective configuration",
                }, status=409)
            self.fail(f"unexpected request {request.method} {request.url}")

        api = SimulationApi("http://127.0.0.1:8123", "test_db",
                            transport=httpx.MockTransport(handler))
        try:
            with self.assertRaises(McpApiError) as raised:
                await api.create_run({"start": {"guest_count": 2}, "settings": {}},
                                     "mcp-create-conflict-after-timeout")
        finally:
            await api.close()

        self.assertEqual(raised.exception.code, "idempotency_key_conflict")
        self.assertEqual(create_posts, 1)
        self.assertEqual(reconcile_posts, 1)

    async def test_creation_requires_advertised_idempotency_capability_before_post(self):
        seen = []

        def handler(request):
            seen.append((request.method, request.url.path))
            if request.url.path == "/api/health/":
                return json_response(request, {"status": "ok", "engine": "simpy", "schema": "current"})
            return json_response(request, {
                "service": "survival-simulator", "database_name": "test_db",
                "engine": "simpy", "schema": "current", "capabilities": {},
            })

        api = SimulationApi("http://127.0.0.1:8123", "test_db",
                            transport=httpx.MockTransport(handler))
        try:
            with self.assertRaisesRegex(McpApiError, "api_capability_unavailable"):
                await api.create_run({"start": {}, "settings": {}}, "mcp-create-unsupported")
        finally:
            await api.close()

        self.assertEqual(seen, [
            ("GET", "/api/health/"), ("GET", "/api/mcp/identity/"),
        ])

    async def test_server_exposes_six_inspection_tools_plus_setup_and_creation(self):
        def handler(request):
            if request.url.path in {"/api/health/", "/api/mcp/identity/"}:
                return self._creation_identity(request)
            if request.url.path == "/api/runs/v3/setup/":
                return json_response(request, self._setup_contract())
            if request.url.path == "/api/decision-providers/":
                return json_response(request, {"default_provider": "scripted", "providers": []})
            return json_response(request, {"runs": [], "has_older": False, "limit": 20})

        api = SimulationApi("http://127.0.0.1:8123", "test_db",
                            transport=httpx.MockTransport(handler))
        try:
            names = {tool.name for tool in await create_server(api).list_tools()}
        finally:
            await api.close()

        self.assertEqual(names, {
            "list_runs", "get_run", "get_person", "get_history", "advance_run", "get_command",
            "resolve_run",
            "get_run_setup", "create_run", "get_app_status", "start_app", "stop_app",
        })

    async def test_inspection_tools_use_only_bounded_get_routes(self):
        requests = []

        def handler(request):
            requests.append(request)
            if request.url.path.endswith("/mcp-summary/") and "/people/" in request.url.path:
                return json_response(request, {
                    "run_id": 7, "revision": 2, "run_choice_boundary_available": False,
                    "id": "guest-001", "name": "Guest 1", "role": "guest",
                    "location": "Room 1", "conditions": {}, "intention": None,
                    "intention_label": None, "needs": {"hunger": 0.3}, "activities": [],
                    "available_decisions": [], "decision_options_status": "frozen",
                    "room_visit": {"visit_id": 19, "role": "occupant", "response": "pending"},
                    "active_sleep": None,
                })
            return json_response(request, {
                "id": 7, "execution_version": "v3", "scenario": "hotel", "status": "ready",
                "simulation_time": 90, "clock": "00:01:30", "revision": 2,
                "decision_state_version": 4,
                "available_person_choice": False, "pending_decisions": [],
                "pending_decisions_truncated": False,
                "counts": {"people": 1, "events": 0, "activities": 0, "evidence": 0},
                "people_preview": [{"code": "guest-001", "role": "guest",
                                    "location": "Room 1", "intention": None}],
                "recent_events": [],
            })

        api = SimulationApi("http://127.0.0.1:8123", "test_db",
                            transport=httpx.MockTransport(handler))
        server = create_server(api)
        try:
            run = await server.call_tool("get_run", {"run_id": 7})
            person = await server.call_tool("get_person", {
                "run_id": 7, "person_code": "guest-001",
            })
        finally:
            await api.close()

        self.assertEqual(structured_content(run)["revision"], 2)
        self.assertEqual(structured_content(run)["decision_state_version"], 4)
        self.assertEqual(structured_content(person)["needs"]["hunger"], 0.3)
        self.assertEqual(structured_content(person)["revision"], 2)
        self.assertIsNone(structured_content(person)["active_sleep"])
        self.assertEqual(structured_content(person)["decision_options_status"], "frozen")
        self.assertEqual(structured_content(person)["room_visit"], {
            "visit_id": 19, "role": "occupant", "response": "pending",
        })
        self.assertEqual([request.method for request in requests], ["GET", "GET"])
        self.assertTrue(all("/mcp-summary/" in request.url.path for request in requests))

    async def test_empty_run_list_is_a_valid_empty_page(self):
        def handler(request):
            return json_response(request, {
                "runs": [], "has_older": False, "next_before_id": None, "limit": 20,
            })

        api = SimulationApi("http://127.0.0.1:8123", "test_db",
                            transport=httpx.MockTransport(handler))
        try:
            result = await create_server(api).call_tool("list_runs", {})
        finally:
            await api.close()

        self.assertEqual(structured_content(result)["runs"], [])
        self.assertFalse(structured_content(result)["has_older"])

    async def test_run_list_drops_unbounded_configuration_summaries(self):
        def handler(request):
            return json_response(request, {"runs": [{
                "id": 7, "execution_version": "v3", "scenario": "hotel",
                "status": "ready", "simulation_time": 90, "clock": "00:01:30",
                "revision": 2, "provider": "scripted", "seed": 7,
                "schedule": {"large": "not needed by the concise MCP summary" * 1000},
            }], "has_older": False, "next_before_id": None, "limit": 1})

        api = SimulationApi("http://127.0.0.1:8123", "test_db",
                            transport=httpx.MockTransport(handler))
        try:
            result = await create_server(api).call_tool("list_runs", {"limit": 1})
        finally:
            await api.close()

        self.assertEqual(structured_content(result)["runs"][0]["id"], 7)
        self.assertNotIn("schedule", structured_content(result)["runs"][0])

    async def test_server_exposes_twelve_bounded_tools_and_queued_stays_queued(self):
        requests = []

        def handler(request):
            requests.append(request)
            if request.method == "POST" and request.url.path.endswith(("/advance/", "/resolve/")):
                self.assertEqual(request.headers["Idempotency-Key"], "mcp-command-7-1")
                expected_body = ({"expected_revision": 12,
                                  "expected_decision_state_version": 8}
                                 if request.url.path.endswith("/resolve/") else {})
                self.assertEqual(json.loads(request.content or b"{}"), expected_body)
                return json_response(request, {
                    "command_id": "00000000-0000-0000-0000-000000000001",
                    "status": "queued", "created": True,
                }, status=202)
            return json_response(request, {"error": "not_found"}, status=404)

        api = SimulationApi("http://127.0.0.1:8123", "test_db",
                            transport=httpx.MockTransport(handler))
        server = create_server(api)
        try:
            tools = await server.list_tools()
            names = {tool.name for tool in tools}
            result = await server.call_tool("advance_run", {
                "run_id": 7, "idempotency_key": "mcp-command-7-1",
            })
            resolution = await server.call_tool("resolve_run", {
                "run_id": 7, "idempotency_key": "mcp-command-7-1",
                "expected_revision": 12, "expected_decision_state_version": 8,
            })
        finally:
            await api.close()

        self.assertEqual(names, {
            "list_runs", "get_run", "get_person", "get_history", "advance_run", "get_command",
            "resolve_run", "get_run_setup", "create_run", "get_app_status", "start_app", "stop_app",
        })
        self.assertEqual(structured_content(result)["status"], "queued")
        self.assertEqual(structured_content(result)["run_id"], 7)
        self.assertFalse(structured_content(result)["complete"])
        self.assertEqual(structured_content(resolution)["status"], "queued")
        self.assertEqual(structured_content(resolution)["run_id"], 7)
        self.assertFalse(structured_content(resolution)["complete"])
        self.assertEqual([request.url.path for request in requests if request.method == "POST"], [
            "/api/runs/7/advance/", "/api/runs/7/resolve/",
        ])

    async def test_resolve_timeout_reconciles_by_the_same_key_without_a_second_post(self):
        seen_posts = []

        def handler(request):
            if request.method == "POST":
                seen_posts.append(request)
                self.assertEqual(request.url.path, "/api/runs/7/resolve/")
                self.assertEqual(request.headers["Idempotency-Key"], "mcp-resolve-recover-1")
                self.assertEqual(json.loads(request.content or b"{}"), {
                    "expected_revision": 22,
                    "expected_decision_state_version": 5,
                })
                raise httpx.ReadTimeout("response lost", request=request)
            if request.url.path.endswith("by-idempotency-key/"):
                self.assertEqual(request.url.params["idempotency_key"], "mcp-resolve-recover-1")
                return json_response(request, {
                    "command_id": "00000000-0000-0000-0000-000000000003",
                    "kind": "resolve",
                    "status": "running", "result": None, "error_code": None,
                })
            return json_response(request, {"error": "not_found"}, status=404)

        api = SimulationApi("http://127.0.0.1:8123", "test_db",
                            transport=httpx.MockTransport(handler))
        try:
            result = await create_server(api).call_tool("resolve_run", {
                "run_id": 7, "idempotency_key": "mcp-resolve-recover-1",
                "expected_revision": 22, "expected_decision_state_version": 5,
            })
        finally:
            await api.close()

        self.assertEqual(structured_content(result)["status"], "running")
        self.assertTrue(structured_content(result)["reconciled"])
        self.assertFalse(structured_content(result)["complete"])
        self.assertEqual(len(seen_posts), 1)

    async def test_resolve_returns_typed_stale_snapshot_result(self):
        requests = []

        def handler(request):
            requests.append(request)
            return json_response(request, {
                "error": "stale_snapshot",
                "message": "Run decision state changed since get_run; refresh before resolving.",
            }, status=409)

        api = SimulationApi("http://127.0.0.1:8123", "test_db",
                            transport=httpx.MockTransport(handler))
        try:
            result = await create_server(api).call_tool("resolve_run", {
                "run_id": 7, "idempotency_key": "mcp-stale-1",
                "expected_revision": 23, "expected_decision_state_version": 9,
            })
        finally:
            await api.close()

        self.assertEqual(structured_content(result)["status"], "stale_snapshot")
        self.assertFalse(structured_content(result)["complete"])
        self.assertTrue(structured_content(result)["refresh_required"])
        self.assertEqual(json.loads(requests[0].content or b"{}"), {
            "expected_revision": 23, "expected_decision_state_version": 9,
        })
        self.assertEqual(len(requests), 1)

    async def test_resolve_rejects_partial_snapshot_token_before_api_request(self):
        api = SimulationApi("http://127.0.0.1:8123", "test_db",
                            transport=httpx.MockTransport(
                                lambda request: self.fail("partial token contacted API")))
        try:
            with self.assertRaisesRegex(ToolError, "both snapshot versions"):
                await create_server(api).call_tool("resolve_run", {
                    "run_id": 7, "idempotency_key": "mcp-partial-1",
                    "expected_revision": 23,
                })
        finally:
            await api.close()

    async def test_resolve_timeout_rejects_receipt_for_an_advance_with_the_same_key(self):
        def handler(request):
            if request.method == "POST":
                raise httpx.ReadTimeout("request outcome unknown", request=request)
            if request.url.path.endswith("by-idempotency-key/"):
                return json_response(request, {
                    "command_id": "00000000-0000-0000-0000-000000000004",
                    "kind": "advance", "status": "running", "result": None,
                    "error_code": None,
                })
            return json_response(request, {"error": "not_found"}, status=404)

        api = SimulationApi("http://127.0.0.1:8123", "test_db",
                            transport=httpx.MockTransport(handler))
        try:
            with self.assertRaisesRegex(McpApiError, "different Run command"):
                await api.resolve_run(7, "same-key-cross-kind")
        finally:
            await api.close()

    async def test_resolve_tool_rejects_invalid_ids_and_keys(self):
        api = SimulationApi("http://127.0.0.1:8123", "test_db",
                            transport=httpx.MockTransport(
                                lambda request: self.fail("invalid input contacted the API")))
        try:
            server = create_server(api)
            with self.assertRaisesRegex(ToolError, "run_id and idempotency_key"):
                await server.call_tool("resolve_run", {"run_id": 0, "idempotency_key": "key"})
            with self.assertRaisesRegex(ToolError, "leading or trailing spaces"):
                await server.call_tool("resolve_run", {"run_id": 7, "idempotency_key": " key"})
        finally:
            await api.close()

    async def test_advance_domain_conflict_is_not_reported_as_a_command_receipt(self):
        def handler(request):
            return json_response(request, {
                "error": "person_choice_due",
                "message": "Resolve the available v3 person choice before advancing",
            }, status=409)

        api = SimulationApi("http://127.0.0.1:8123", "test_db",
                            transport=httpx.MockTransport(handler))
        try:
            with self.assertRaisesRegex(ToolError, "person_choice_due"):
                await create_server(api).call_tool("advance_run", {
                    "run_id": 7, "idempotency_key": "mcp-conflict-1",
                })
        finally:
            await api.close()

    async def test_timeout_reconciles_by_the_same_key_without_a_second_post(self):
        seen_posts = []

        def handler(request):
            if request.method == "POST":
                seen_posts.append(request)
                raise httpx.ReadTimeout("response lost", request=request)
            if request.url.path.endswith("by-idempotency-key/"):
                self.assertEqual(request.url.params["idempotency_key"], "mcp-recover-1")
                return json_response(request, {
                    "command_id": "00000000-0000-0000-0000-000000000002",
                    "kind": "advance",
                    "status": "running", "result": None, "error_code": None,
                })
            return json_response(request, {"error": "not_found"}, status=404)

        api = SimulationApi("http://127.0.0.1:8123", "test_db",
                            transport=httpx.MockTransport(handler))
        try:
            result = await api.advance_run(7, "mcp-recover-1")
        finally:
            await api.close()

        self.assertEqual(result["status"], "running")
        self.assertTrue(result["reconciled"])
        self.assertEqual(len(seen_posts), 1)

    async def test_timeout_and_missing_receipt_report_unknown_without_reposting(self):
        post_count = 0

        def handler(request):
            nonlocal post_count
            if request.method == "POST":
                post_count += 1
                raise httpx.ReadTimeout("response lost", request=request)
            return json_response(request, {"error": "not_found"}, status=404)

        api = SimulationApi("http://127.0.0.1:8123", "test_db",
                            transport=httpx.MockTransport(handler))
        try:
            result = await api.advance_run(7, "mcp-recover-unknown")
        finally:
            await api.close()

        self.assertEqual(result, {
            "status": "unknown",
            "idempotency_key": "mcp-recover-unknown",
            "error": "submission_outcome_unknown",
        })
        self.assertEqual(post_count, 1)

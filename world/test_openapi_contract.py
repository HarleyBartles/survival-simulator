"""Behavior and route drift checks for the maintained OpenAPI contract."""

import json
import re

from django.db import connection
from django.test import RequestFactory, SimpleTestCase, TestCase, override_settings
from django.urls import URLPattern, URLResolver, resolve, reverse
from tools.openapi_contract import load_openapi_document, validate_response
from world.decision import DecisionError
from world.models import Run
from world.runs.tests.support import create_run


class OpenApiRouteInventoryTests(SimpleTestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.document = load_openapi_document()

    @staticmethod
    def _sample_path(route):
        route = re.sub(r"<int:([a-zA-Z_][a-zA-Z_0-9]*)>", "1", route)
        route = re.sub(
            r"<uuid:([a-zA-Z_][a-zA-Z_0-9]*)>",
            "00000000-0000-0000-0000-000000000001",
            route,
        )
        route = re.sub(r"<str:person_code>", "person-contract-test", route)
        route = re.sub(r"<str:stream>", "decisions", route)
        return f"/{route}"

    @classmethod
    def _api_patterns(cls, patterns, *, prefix="", namespaces=()):
        for pattern in patterns:
            route_component = getattr(pattern.pattern, "_route", None)
            if route_component is None:
                continue
            route = prefix + route_component
            if isinstance(pattern, URLResolver):
                if not route.startswith("api/"):
                    continue
                child_namespaces = namespaces
                if pattern.namespace:
                    child_namespaces = (*namespaces, pattern.namespace)
                yield from cls._api_patterns(
                    pattern.url_patterns, prefix=route, namespaces=child_namespaces,
                )
                continue
            if not isinstance(pattern, URLPattern) or not route.startswith("api/"):
                continue
            view_name = ":".join((*namespaces, pattern.name)) if namespaces else pattern.name
            yield route, view_name

    def test_urlconf_paths_and_allowed_methods_match_the_openapi_operations(self):
        from config.urls import urlpatterns

        api_patterns = list(self._api_patterns(urlpatterns))
        actual_operations = set()
        factory = RequestFactory()
        with override_settings(DEBUG=True):
            for route, view_name in api_patterns:
                path = self._sample_path(route)
                match = resolve(path)
                self.assertEqual(match.view_name, view_name)
                self.assertEqual(reverse(view_name, kwargs=match.kwargs), path)
                response = match.func(
                    factory.generic("PATCH", path, REMOTE_ADDR="127.0.0.1"),
                    *match.args,
                    **match.kwargs,
                )
                self.assertEqual(response.status_code, 405, f"{path} did not reject PATCH")
                self.assertTrue(response["Content-Type"].startswith("text/html"))
                error_response = self.document["components"]["responses"]["MethodNotAllowed"]
                self.assertTrue(response["Allow"])
                validate_response(
                    response["Allow"], error_response["headers"]["Allow"]["schema"], self.document
                )
                validate_response(
                    response.content.decode(response.charset),
                    error_response["content"]["text/html"]["schema"],
                    self.document,
                )
                allowed = {method.strip().lower() for method in response["Allow"].split(",")}
                normalized_path = re.sub(
                    r"<(?:(?:int|str|uuid):)?([a-zA-Z_][a-zA-Z_0-9]*)>",
                    r"{\1}", route,
                )
                actual_operations.update((f"/{normalized_path}", method) for method in allowed)

        declared_operations = {
            (path, method.lower())
            for path, path_item in self.document["paths"].items()
            for method in path_item
            if method.lower() in {"get", "post", "put", "patch", "delete", "options", "head"}
        }
        self.assertEqual(actual_operations, declared_operations,
                         f"URL/OpenAPI operation drift: actual={actual_operations ^ declared_operations}")


class OpenApiResponseContractTests(TestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.document = load_openapi_document()

    def assert_json_contract(self, response, path, method, status):
        self.assertEqual(response.status_code, status)
        body = json.loads(response.content)
        response = self.document["paths"][path][method]["responses"][str(status)]
        response = self.document["components"]["responses"][response["$ref"].rsplit("/", 1)[1]] \
            if "$ref" in response else response
        schema = response["content"]["application/json"]["schema"]
        validate_response(body, schema, self.document)
        return body

    def test_health_and_v3_setup_success_bodies_match_the_schema(self):
        with override_settings(DEBUG=False):
            response = self.client.get(reverse("health:status"))
            self.assert_json_contract(response, "/api/health/", "get", 200)

        codex = self.client.get(reverse("catalog:codex"))
        self.assert_json_contract(codex, "/api/codex/", "get", 200)

        response = self.client.get(reverse("runs:setup-v3"))
        body = self.assert_json_contract(response, "/api/runs/v3/setup/", "get", 200)
        self.assertEqual(body["guest_count_options"], [1, 4, 12])
        self.assertEqual(body["settings"]["room_cleaning_seconds"]["default"], 600)
        self.assertEqual(body["settings"]["meal_preparation_seconds"]["default"], 300)
        self.assertEqual(body["settings"]["meal_eating_seconds"]["default"], 600)
        self.assertEqual(body["settings"]["meal_slot_capacity"], {
            "default": 3,
            "options": [1, 2, 3, 4, 6],
        })

        identity = self.client.get(reverse("mcp-identity"))
        identity_body = self.assert_json_contract(identity, "/api/mcp/identity/", "get", 200)
        self.assertEqual(identity_body["database_name"], connection.settings_dict["NAME"])

    def test_invalid_roster_request_matches_the_json_error_contract(self):
        response = self.client.post(reverse("people-roster:validate"), data="{}",
                                    content_type="application/json")
        body = self.assert_json_contract(response, "/api/staff-roster/validate/", "post", 400)
        self.assertEqual(body["error"], "invalid_request")
        self.assertIsInstance(body["message"], str)

    def test_invalid_v3_run_creation_and_missing_run_errors_match_the_schema(self):
        invalid = self.client.post(reverse("runs:create-v3"), data=json.dumps({
            "provider": "invalid",
            "start": {"code": "first_hotel", "start_time": 64800,
                      "guest_count": 1, "cook_count": 4, "housekeeper_count": 1},
            "settings": {},
        }),
                                   content_type="application/json")
        body = self.assert_json_contract(invalid, "/api/runs/v3/", "post", 400)
        self.assertEqual(body["error"], "invalid_provider")
        self.assertIsInstance(body["message"], str)

        missing = self.client.get(reverse("runs:detail", args=[999999]))
        body = self.assert_json_contract(missing, "/api/runs/{run_id}/", "get", 404)
        self.assertEqual(body, {"error": "not_found"})

    def test_v3_run_create_list_detail_event_and_person_reads_match_the_schema(self):
        response = self.client.post(
            reverse("runs:create-v3"),
            data=json.dumps({"provider": "scripted", "start": {
                "code": "first_hotel", "start_time": 64800,
                "guest_count": 1, "cook_count": 4, "housekeeper_count": 1,
            }, "settings": {"seed": 81103, "room_cleaning_seconds": 300}}),
            content_type="application/json",
        )
        created = self.assert_json_contract(response, "/api/runs/v3/", "post", 201)
        self.assertEqual(created["execution_version"], "v3")
        self.assertEqual(created["configuration"]["effective_settings"]["room_cleaning_seconds"], 300)
        run_id = created["id"]

        listed = self.client.get(reverse("runs:list"))
        listed_body = self.assert_json_contract(listed, "/api/runs/", "get", 200)
        self.assertTrue(any(item["id"] == run_id for item in listed_body["runs"]))
        self.assertEqual(listed_body["limit"], 50)

        detail = self.client.get(reverse("runs:detail", args=[run_id]))
        detail_body = self.assert_json_contract(detail, "/api/runs/{run_id}/", "get", 200)
        self.assertEqual(detail_body["execution_version"], "v3")

        run_summary = self.client.get(reverse("runs:mcp-summary", args=[run_id]))
        self.assert_json_contract(run_summary, "/api/runs/{run_id}/mcp-summary/", "get", 200)

        event_page = self.client.get(reverse("history:run-event-history", args=[run_id]))
        self.assert_json_contract(event_page, "/api/runs/{run_id}/events/", "get", 200)
        person_code = "guest-001"
        person = self.client.get(reverse("people:detail", args=[run_id, person_code]) + "?history=bounded")
        self.assert_json_contract(person, "/api/runs/{run_id}/people/{person_code}/", "get", 200)
        person_summary = self.client.get(reverse("people:mcp-summary", args=[run_id, person_code]))
        self.assert_json_contract(
            person_summary, "/api/runs/{run_id}/people/{person_code}/mcp-summary/", "get", 200,
        )

    def test_idempotent_v3_creation_and_reconciliation_match_the_openapi_receipt(self):
        payload = json.dumps({"provider": "scripted", "start": {
            "code": "first_hotel", "start_time": 64800,
            "guest_count": 1, "cook_count": 4, "housekeeper_count": 1,
        }, "settings": {"seed": 81109}})
        created = self.client.post(
            reverse("runs:create-v3"), data=payload, content_type="application/json",
            HTTP_IDEMPOTENCY_KEY="openapi-v3-creation-receipt",
        )
        body = self.assert_json_contract(created, "/api/runs/v3/", "post", 201)
        replay = self.client.post(
            reverse("runs:create-v3"), data=payload, content_type="application/json",
            HTTP_IDEMPOTENCY_KEY="openapi-v3-creation-receipt",
        )
        replay_body = self.assert_json_contract(replay, "/api/runs/v3/", "post", 200)
        reconciled = self.client.post(
            reverse("runs:v3-by-idempotency-key"), data=payload,
            content_type="application/json", HTTP_IDEMPOTENCY_KEY="openapi-v3-creation-receipt",
        )
        reconciled_body = self.assert_json_contract(
            reconciled, "/api/runs/v3/by-idempotency-key/", "post", 200,
        )

        self.assertEqual(replay_body["id"], body["id"])
        self.assertTrue(replay_body["idempotent_replay"])
        self.assertEqual(reconciled_body["id"], body["id"])




    def test_history_query_error_and_as_of_result_match_the_schema(self):
        run = create_run(person_count=12, seed=81104, provider="scripted")
        invalid_history = self.client.get(
            reverse("history:person-history", args=[run.pk, "guest-001", "activities"])
            + "?before_id=2",
        )
        body = self.assert_json_contract(
            invalid_history,
            "/api/runs/{run_id}/people/{person_code}/history/{stream}/",
            "get",
            400,
        )
        self.assertEqual(body["error"], "invalid_request")

        at_time = run.history_coverage_through
        state = self.client.get(
            reverse("history:person-state-at", args=[run.pk, "guest-001"]) + f"?at={at_time}",
        )
        state_body = self.assert_json_contract(
            state,
            "/api/runs/{run_id}/people/{person_code}/state-at/",
            "get",
            200,
        )
        self.assertEqual(state_body["person"], "guest-001")

    def test_run_command_submission_and_status_bodies_match_documented_contracts(self):
        from world.v3.hotel import HotelSettings, HotelStart
        from world.v3.persistence import create_run

        run = create_run(
            HotelStart("openapi-command-run", 64800, 1, 4, 1),
            HotelSettings(seed=81105),
        )
        guest = run.people.get(role="guest")
        guest.hunger = 0.9
        guest.save(update_fields=["hunger"])
        response = self.client.post(
            reverse("runs:resolve", args=[run.pk]), data="{}",
            content_type="application/json", HTTP_IDEMPOTENCY_KEY="contract-resolve-1",
        )
        body = self.assert_json_contract(response, "/api/runs/{run_id}/resolve/", "post", 202)
        self.assertTrue(body["created"])
        self.assertEqual(body["status"], "queued")

        status = self.client.get(reverse(
            "runs:command-status", args=[run.pk, body["command_id"]],
        ))
        status_body = self.assert_json_contract(
            status, "/api/runs/{run_id}/commands/{command_id}/", "get", 200,
        )
        self.assertEqual(status_body["command_id"], body["command_id"])
        self.assertEqual(status_body["status"], "queued")
        self.assertIsNone(status_body["result"])
        self.assertIsNone(status_body["error_code"])

        for path in (
            "/api/runs/{run_id}/resolve/", "/api/runs/{run_id}/advance/",
            "/api/runs/{run_id}/pause/", "/api/runs/{run_id}/resume/",
        ):
            parameters = self.document["paths"][path]["post"]["parameters"]
            self.assertIn(
                {"$ref": "#/components/parameters/IdempotencyKey"}, parameters,
            )

    def test_v3_resolve_rejects_unknown_action_before_queuing_a_command(self):
        from world.models import RunCommand
        from world.v3.hotel import HotelSettings, HotelStart
        from world.v3.persistence import create_run

        run = create_run(
            HotelStart("unknown-resolve-action", 64800, 1, 4, 1),
            HotelSettings(seed=81106),
        )
        guest = run.people.get(role="guest")
        guest.hunger = 0.9
        guest.save(update_fields=["hunger"])
        response = self.client.post(
            reverse("runs:resolve", args=[run.pk]),
            data=json.dumps({"action": "typo"}),
            content_type="application/json",
            HTTP_IDEMPOTENCY_KEY="unknown-resolve-action-1",
        )

        body = self.assert_json_contract(response, "/api/runs/{run_id}/resolve/", "post", 400)
        self.assertEqual(body["error"], "invalid_request")
        self.assertFalse(RunCommand.objects.filter(run=run).exists())




class OpenApiOperationalResponseTests(SimpleTestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.document = load_openapi_document()

    def test_manager_dashboard_loopback_response_and_denial_match_contract(self):
        snapshot = {
            "generated_at": "2026-12-18T10:00:00Z",
            "roadmap": {"available": True, "stages": []},
            "work_slices": {"available": True},
            "sessions": {"available": True, "items": []},
            "manager_queue": {"available": True, "items": [], "completed": []},
            "design_questions": {"available": True, "items": []},
            "sources": {},
        }
        from unittest.mock import patch
        from django.test import RequestFactory
        from world.management.views import manager_dashboard

        factory = RequestFactory()
        with override_settings(DEBUG=True), self._dashboard_snapshot(snapshot):
            ok = manager_dashboard(factory.get("/api/manager-dashboard/", REMOTE_ADDR="127.0.0.1"))
        self.assertEqual(ok["Cache-Control"], "no-store")
        schema = self.document["paths"]["/api/manager-dashboard/"]["get"]["responses"]["200"][
            "content"]["application/json"]["schema"]
        validate_response(json.loads(ok.content), schema, self.document)

        with override_settings(DEBUG=True), patch(
                "world.management.views.build_dashboard_snapshot") as builder:
            denied = manager_dashboard(factory.get("/api/manager-dashboard/", REMOTE_ADDR="192.0.2.7"))
        builder.assert_not_called()
        body = json.loads(denied.content)
        error_schema = self.document["paths"]["/api/manager-dashboard/"]["get"]["responses"]["404"][
            "content"]["application/json"]["schema"]
        validate_response(body, error_schema, self.document)
        self.assertEqual(body, {"error": "not_found"})

        with override_settings(DEBUG=False), patch(
                "world.management.views.build_dashboard_snapshot") as builder:
            denied_by_debug = manager_dashboard(
                factory.get("/api/manager-dashboard/", REMOTE_ADDR="127.0.0.1"))
        builder.assert_not_called()
        self.assertEqual(denied_by_debug.status_code, 404)

    def test_manager_dashboard_completed_row_matches_compact_openapi_contract(self):
        completed = {
            "work_item": "Refresh the manager dashboard contract",
            "verified_at": "2026-12-17T13:00:00Z",
        }
        snapshot = {
            "generated_at": "2026-12-18T10:00:00Z",
            "roadmap": {"available": True, "stages": []},
            "work_slices": {"available": True},
            "sessions": {"available": True, "items": []},
            "manager_queue": {"available": True, "items": [], "completed": [completed]},
            "design_questions": {"available": True, "items": []},
            "sources": {},
        }
        from django.test import RequestFactory
        from world.management.views import manager_dashboard

        factory = RequestFactory()
        with override_settings(DEBUG=True), self._dashboard_snapshot(snapshot):
            response = manager_dashboard(
                factory.get("/api/manager-dashboard/", REMOTE_ADDR="127.0.0.1"))

        self.assertEqual(response.status_code, 200)
        schema = self.document["paths"]["/api/manager-dashboard/"]["get"]["responses"]["200"][
            "content"]["application/json"]["schema"]
        body = json.loads(response.content)
        validate_response(body, schema, self.document)
        self.assertEqual(body["manager_queue"]["completed"], [completed])

    @staticmethod
    def _dashboard_snapshot(snapshot):
        from unittest.mock import patch
        return patch("world.management.views.build_dashboard_snapshot", return_value=snapshot)

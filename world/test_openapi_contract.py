"""Behavior and route drift checks for the maintained OpenAPI contract."""

import json
import re

from django.test import RequestFactory, SimpleTestCase, TestCase, override_settings
from django.urls import URLPattern, URLResolver, resolve, reverse
from tools.openapi_contract import load_openapi_document, validate_response
from world.decision import DecisionError
from world.scenarios.tests.fixtures import capacity_study_roster
from world.models import Run
from world.scenario import create_storm_hotel_run
from world.services import freeze_decisions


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

    def test_health_and_scenario_configuration_success_bodies_match_the_schema(self):
        with override_settings(DEBUG=False):
            response = self.client.get(reverse("health:status"))
            self.assert_json_contract(response, "/api/health/", "get", 200)

        codex = self.client.get(reverse("catalog:codex"))
        self.assert_json_contract(codex, "/api/codex/", "get", 200)

        response = self.client.get(reverse("scenarios:configuration"))
        body = self.assert_json_contract(response, "/api/scenario-configuration/", "get", 200)
        self.assertEqual(body["default_reception_service_capacity"], 1)
        self.assertEqual(body["reception_service_capacity_values"], [1, 2])

        response = self.client.get(reverse("scenarios:configuration"), {"audience": "unknown"})
        error = self.assert_json_contract(response, "/api/scenario-configuration/", "get", 400)
        self.assertEqual(error["error"], "invalid_request")

    def test_invalid_roster_request_matches_the_json_error_contract(self):
        response = self.client.post(reverse("people-roster:validate"), data="{}",
                                    content_type="application/json")
        body = self.assert_json_contract(response, "/api/staff-roster/validate/", "post", 400)
        self.assertEqual(body["error"], "invalid_request")
        self.assertIsInstance(body["message"], str)

    def test_invalid_run_creation_and_missing_run_errors_match_the_schema(self):
        invalid = self.client.post(reverse("runs:list"), data=json.dumps({"provider": "invalid"}),
                                   content_type="application/json")
        body = self.assert_json_contract(invalid, "/api/runs/", "post", 400)
        self.assertEqual(body["error"], "invalid_provider")
        self.assertIsInstance(body["message"], str)

        missing = self.client.get(reverse("runs:detail", args=[999999]))
        body = self.assert_json_contract(missing, "/api/runs/{run_id}/", "get", 404)
        self.assertEqual(body, {"error": "not_found"})

    def test_created_run_list_detail_event_and_person_responses_match_the_schema(self):
        response = self.client.post(
            reverse("runs:list"),
            data=json.dumps({"provider": "scripted", "scenario": "storm_hotel",
                             "person_count": 12, "seed": 81103,
                             "guest_room_cleaning_seconds": 300}),
            content_type="application/json",
        )
        created = self.assert_json_contract(response, "/api/runs/", "post", 201)
        self.assertEqual(created["guest_room_cleaning_seconds"], 300)
        self.assertEqual(created["scenario_manifest"], {
            "schema_version": 1,
            "scenario_code": "storm_hotel",
            "definition_version": "1",
        })
        run_id = created["id"]
        run = Run.objects.get(pk=run_id)

        listed = self.client.get(reverse("runs:list"))
        listed_body = self.assert_json_contract(listed, "/api/runs/", "get", 200)
        listed_run = next(item for item in listed_body["runs"] if item["id"] == run_id)
        self.assertEqual(listed_run["guest_room_cleaning_seconds"], 300)

        detail = self.client.get(reverse("runs:detail", args=[run_id]))
        detail_body = self.assert_json_contract(detail, "/api/runs/{run_id}/", "get", 200)
        self.assertEqual(detail_body["scenario_manifest"], created["scenario_manifest"])
        released_preparation = dict(detail_body)
        released_preparation["meal_service"] = dict(detail_body["meal_service"])
        released_preparation["meal_service"]["active_preparations"] = [{
            "code": "prep-underway", "status": "preparing", "location": "Restaurant",
            "task_status": "available", "cook_name": None, "cook_person_id": None,
            "slot_number": None, "remaining_seconds": 240,
        }]
        detail_operation = self.document["paths"]["/api/runs/{run_id}/"]["get"]["responses"]["200"]
        if "$ref" in detail_operation:
            detail_operation = self.document["components"]["responses"][
                detail_operation["$ref"].rsplit("/", 1)[1]
            ]
        detail_schema = detail_operation["content"]["application/json"]["schema"]
        validate_response(released_preparation, detail_schema, self.document)

        event_page = self.client.get(reverse("history:run-event-history", args=[run_id]))
        self.assert_json_contract(event_page, "/api/runs/{run_id}/events/", "get", 200)

        person_code = run.people.order_by("id").first().code
        person = self.client.get(reverse("people:detail", args=[run_id, person_code]) + "?history=bounded")
        self.assert_json_contract(person, "/api/runs/{run_id}/people/{person_code}/", "get", 200)

    def test_reception_capacity_create_and_partial_update_responses_match_openapi(self):
        created = self.client.post(
            reverse("runs:list"),
            data=json.dumps({"provider": "scripted", "scenario": "storm_hotel",
                             "person_count": 12, "seed": 81112,
                             "reception_service_capacity": 2}),
            content_type="application/json",
        )
        created_body = self.assert_json_contract(created, "/api/runs/", "post", 201)
        self.assertEqual(created_body["reception_service"]["capacity"], 2)
        self.assertEqual(created_body["reception_service"]["requests"]["queued"], 0)

        updated = self.client.post(
            reverse("runs:sandbox-settings", args=[created_body["id"]]),
            data=json.dumps({"reception_service_capacity": 1}),
            content_type="application/json",
        )
        updated_body = self.assert_json_contract(
            updated, "/api/runs/{run_id}/sandbox-settings/", "post", 200,
        )
        self.assertEqual(updated_body["reception_service"]["capacity"], 1)
        self.assertEqual(updated_body["guest_room_cleaning_seconds"],
                         created_body["guest_room_cleaning_seconds"])

    def test_capacity_study_configuration_create_detail_and_invalid_error_match_openapi(self):
        configuration = self.client.get(reverse("scenarios:configuration"))
        body = self.assert_json_contract(
            configuration, "/api/scenario-configuration/", "get", 200,
        )
        study = body["profiler_scenarios"][0]
        self.assertEqual(study["code"], "capacity_study")
        self.assertEqual(study["guest_count_values"], [60, 80])

        request_body = {
            "provider": "scripted",
            "scenario": "capacity_study",
            "guest_count": 60,
            "staff_roster": capacity_study_roster(),
            "schedule": {},
            "seed": 81109,
        }
        created = self.client.post(
            reverse("runs:list"), data=json.dumps(request_body),
            content_type="application/json",
        )
        created_body = self.assert_json_contract(created, "/api/runs/", "post", 201)
        self.assertEqual(created_body["selected_guest_count"], 60)
        detail = self.client.get(reverse("runs:detail", args=[created_body["id"]]))
        detail_body = self.assert_json_contract(
            detail, "/api/runs/{run_id}/", "get", 200,
        )
        self.assertEqual(detail_body["guest_count"], 60)
        self.assertEqual(detail_body["staff_counts_by_job_schedule"],
                         created_body["staff_counts_by_job_schedule"])

        invalid_request = self.client.post(
            reverse("runs:list"), data=json.dumps({**request_body, "person_count": 69}),
            content_type="application/json",
        )
        invalid_body = self.assert_json_contract(
            invalid_request, "/api/runs/", "post", 400,
        )
        self.assertEqual(invalid_body["error"], "invalid_request")

    def test_sandbox_settings_post_updates_and_returns_the_run_contract(self):
        request_schema = self.document["components"]["schemas"]["RunSandboxSettingsRequest"]
        self.assertNotIn("required", request_schema)
        self.assertEqual(request_schema["minProperties"], 1)
        self.assertEqual(
            request_schema["properties"]["guest_room_cleaning_seconds"]["enum"],
            [300, 600, 900],
        )
        self.assertEqual(request_schema["properties"]["reception_service_capacity"]["enum"], [1, 2])

        created = self.client.post(
            reverse("runs:list"),
            data=json.dumps({"provider": "scripted", "scenario": "storm_hotel",
                             "person_count": 12, "seed": 81107,
                             "guest_room_cleaning_seconds": 300}),
            content_type="application/json",
        )
        created_payload = json.loads(created.content)
        self.assertEqual(created_payload.get("guest_room_cleaning_seconds"), 300)
        run_body = self.assert_json_contract(created, "/api/runs/", "post", 201)
        run_id = run_body["id"]
        self.assertEqual(run_body["guest_room_cleaning_seconds"], 300)

        response = self.client.post(
            reverse("runs:sandbox-settings", args=[run_id]),
            data=json.dumps({"guest_room_cleaning_seconds": 900}),
            content_type="application/json",
        )
        updated = self.assert_json_contract(
            response, "/api/runs/{run_id}/sandbox-settings/", "post", 200,
        )
        self.assertEqual(updated["id"], run_id)
        self.assertEqual(updated["guest_room_cleaning_seconds"], 900)
        self.assertEqual(
            Run.objects.get(pk=run_id).guest_room_cleaning_seconds,
            900,
        )

    def test_history_query_error_and_as_of_result_match_the_schema(self):
        run = create_storm_hotel_run(person_count=12, seed=81104, provider="scripted")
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
        run = create_storm_hotel_run(person_count=12, seed=81105, provider="scripted")
        boundary = freeze_decisions(run)
        self.assertTrue(boundary.decisions.exists())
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

        with self.mock_create_conflict():
            conflict = self.client.post(
                reverse("runs:list"),
                data=json.dumps({"provider": "scripted", "scenario": "storm_hotel",
                                 "person_count": 12, "seed": 81106}),
                content_type="application/json",
            )
        conflict_body = self.assert_json_contract(conflict, "/api/runs/", "post", 409)
        self.assertEqual(conflict_body["error"], "test_conflict")

    @staticmethod
    def mock_create_conflict():
        from unittest.mock import patch
        return patch(
            "world.runs.setup.views.create_run",
            side_effect=DecisionError("test_conflict", "conflict"),
        )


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

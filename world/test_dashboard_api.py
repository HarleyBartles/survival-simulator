import importlib
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import django
from django.apps import apps
from django.http import HttpResponse
from django.test import RequestFactory, SimpleTestCase, override_settings
from django.urls import Resolver404, resolve

if not apps.ready:
    django.setup()

from world import middleware


class ManagerDashboardApiTests(SimpleTestCase):
    def _view(self):
        try:
            module = importlib.import_module("world.dashboard_views")
        except ModuleNotFoundError:
            module = None
        view = getattr(module, "manager_dashboard", None) if module else None
        self.assertTrue(callable(view), "manager dashboard API view is missing")
        return view

    def test_dashboard_path_resolves_to_the_read_only_view(self):
        try:
            match = resolve("/api/manager-dashboard/")
        except Resolver404:
            match = None
        self.assertIsNotNone(match, "manager dashboard endpoint is not routed")
        self.assertEqual(match.func, self._view())

    def test_loopback_get_returns_the_snapshot_without_cache(self):
        view = self._view()
        request = RequestFactory().get("/api/manager-dashboard/", REMOTE_ADDR="127.0.0.1")
        expected = {"roadmap": {"available": True}, "warnings": [{"code": "fixture"}]}
        with override_settings(DEBUG=True), patch(
                "world.dashboard_views.build_dashboard_snapshot", return_value=expected) as builder:
            response = view(request)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(json.loads(response.content), expected)
        self.assertEqual(response["Cache-Control"], "no-store")
        builder.assert_called_once_with()

    def test_loopback_ipv6_is_allowed_without_trusting_forwarded_addresses(self):
        view = self._view()
        request = RequestFactory().get(
            "/api/manager-dashboard/", REMOTE_ADDR="::1",
            HTTP_X_FORWARDED_FOR="203.0.113.7")
        with override_settings(DEBUG=True), patch(
                "world.dashboard_views.build_dashboard_snapshot", return_value={"ok": True}):
            response = view(request)
        self.assertEqual(response.status_code, 200)

    def test_non_loopback_and_non_debug_requests_are_denied(self):
        view = self._view()
        factory = RequestFactory()
        with override_settings(DEBUG=True), patch("world.dashboard_views.build_dashboard_snapshot") as builder:
            response = view(factory.get(
                "/api/manager-dashboard/", REMOTE_ADDR="192.0.2.4",
                HTTP_X_FORWARDED_FOR="127.0.0.1"))
        self.assertEqual(response.status_code, 404)
        builder.assert_not_called()

        with override_settings(DEBUG=False), patch("world.dashboard_views.build_dashboard_snapshot") as builder:
            response = view(factory.get("/api/manager-dashboard/", REMOTE_ADDR="127.0.0.1"))
        self.assertEqual(response.status_code, 404)
        builder.assert_not_called()

    def test_non_get_method_is_rejected(self):
        view = self._view()
        request = RequestFactory().post("/api/manager-dashboard/", data={"path": "C:/private"},
                                        REMOTE_ADDR="127.0.0.1")
        with override_settings(DEBUG=True), patch("world.dashboard_views.build_dashboard_snapshot") as builder:
            response = view(request)
        self.assertEqual(response.status_code, 405)
        self.assertEqual(response["Allow"], "GET")
        builder.assert_not_called()

    def test_endpoint_json_keeps_builder_warnings_and_never_serializes_private_fixture_data(self):
        view = self._view()
        from tools import roadmap_dashboard

        roadmap = "## Current sequence\n| Stage | Purpose | Next outcome | Scope and dependencies | Status |\n| --- | --- | --- | --- | --- |\n| 1. First | Purpose. | none | Scope. | Active: evidence. |\n"
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "sessions").mkdir()
            (root / "current-sessions.txt").write_text("Session 1 | private.md\n", encoding="utf-8")
            (root / "sessions" / "private.md").write_text("PRIVATE_CARD_SENTINEL", encoding="utf-8")
            (root / "work-slices.md").write_text(
                "## Work slice register\n| Slice ID | Stage | Sub-slice | Slice status | Current goal | Goal status | Assigned session | Owner card | Evidence | Blocker / clears when | Verified at (UTC) |\n"
                "| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |\n"
                "| bad | 1 | RAW_INVALID_SENTINEL | nope | x | active | Session 1 | private.md | C:\\private\\path | x | x | extra |\n",
                encoding="utf-8")
            (root / "manager-queue.md").write_text("malformed queue RAW_QUEUE_SENTINEL", encoding="utf-8")
            (root / "design-questions.md").write_text("## Open questions\n", encoding="utf-8")
            (root / "resources.md").write_text("RESOURCE_LEDGER_SENTINEL", encoding="utf-8")
            with patch.object(roadmap_dashboard, "canonical_roadmap",
                              return_value=(roadmap, "Fetched origin/main at " + "a" * 40)):
                snapshot = roadmap_dashboard.build_dashboard_snapshot(root)

        request = RequestFactory().get("/api/manager-dashboard/", REMOTE_ADDR="127.0.0.1")
        with override_settings(DEBUG=True), patch(
                "world.dashboard_views.build_dashboard_snapshot", return_value=snapshot):
            response = view(request)

        serialized = response.content.decode("utf-8")
        from tools.openapi_contract import load_openapi_document, validate_response
        document = load_openapi_document()
        response_schema = document["paths"]["/api/manager-dashboard/"]["get"]["responses"]["200"][
            "content"]["application/json"]["schema"]
        validate_response(json.loads(serialized), response_schema, document)
        self.assertIn("invalid_row", serialized)
        for secret in ("PRIVATE_CARD_SENTINEL", "RAW_INVALID_SENTINEL", "RAW_QUEUE_SENTINEL",
                       "RESOURCE_LEDGER_SENTINEL", "C:\\private\\path", str(root), "private.md"):
            self.assertNotIn(secret, serialized)

    def test_schema_guard_bypasses_only_the_exact_dashboard_path(self):
        factory = RequestFactory()
        marker = HttpResponse("reached")
        middleware_instance = middleware.SchemaMigrationGuardMiddleware(lambda request: marker)
        with patch.object(middleware, "pending_migrations", side_effect=AssertionError("database check")) as pending:
            response = middleware_instance(factory.get("/api/manager-dashboard/"))
        self.assertIs(response, marker)
        pending.assert_not_called()

        with patch.object(middleware, "pending_migrations", return_value=["world.0001_test"]) as pending:
            response = middleware_instance(factory.get("/api/other/"))
        self.assertEqual(response.status_code, 503)
        pending.assert_called_once_with()

        with patch.object(middleware, "pending_migrations", return_value=["world.0001_test"]) as pending:
            response = middleware_instance(factory.get("/api/manager-dashboard/extra"))
        self.assertEqual(response.status_code, 503)
        pending.assert_called_once_with()


if __name__ == "__main__":
    unittest.main()

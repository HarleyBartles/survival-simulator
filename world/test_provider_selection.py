import json
from unittest.mock import patch

import httpx
from django.test import SimpleTestCase, TestCase, override_settings
from django.urls import reverse

from world.models import Run
from world.services import create_run, resolve_decisions
from world.test_runtime_fixtures import resolve_decisions_with_owner


class ProviderSelectionTests(TestCase):
    def test_new_run_defaults_to_system_one_and_persists_provider(self):
        response = self.client.post(
            reverse("run-list"), data=json.dumps({"person_count": 12, "seed": 4}),
            content_type="application/json",
        )

        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.json()["provider"], "system_one")
        self.assertEqual(Run.objects.get(pk=response.json()["id"]).provider, "system_one")

    def test_unknown_provider_is_rejected_from_typed_catalog(self):
        response = self.client.post(
            reverse("run-list"), data=json.dumps({"provider": "invented", "person_count": 12}),
            content_type="application/json",
        )

        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()["error"], "invalid_provider")

    def test_resolve_body_cannot_override_the_run_provider(self):
        run = create_run(person_count=12, seed=5, provider="scripted")
        with patch("world.services.provider_for") as provider_for:
            response = self.client.post(
                reverse("run-resolve", args=[run.pk]),
                data=json.dumps({"provider": "jev"}), content_type="application/json",
            )

        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()["error"], "provider_fixed_to_run")
        provider_for.assert_not_called()

    def test_resolution_uses_provider_persisted_on_run(self):
        run = create_run(person_count=12, seed=6, provider="scripted")
        from world.decision import ScriptedProvider

        with patch("world.services.provider_for", return_value=ScriptedProvider()) as provider_for:
            resolve_decisions_with_owner(run)

        provider_for.assert_called_once_with("scripted")

    def test_person_detail_projects_provider_attempts_only_for_the_request_owner(self):
        run = create_run(person_count=12, seed=7, provider="scripted")
        decision = run.boundaries.get(status="frozen").decisions.order_by("id").first()
        decision.provider_evidence = {
            "requested_provider": "system_one",
            "attempts": [
                {"provider": "system_one", "model": "d1:3b", "outcome": "unavailable", "elapsed_ms": 10},
                {"provider": "jev", "model": "jev-test", "outcome": "answered", "elapsed_ms": 20,
                 "usage": {"input_tokens": 12, "output_tokens": 0}},
            ],
            "winner": {"provider": "jev", "model": "jev-test", "probabilities": {}},
        }
        decision.save(update_fields=["provider_evidence"])

        owner_view = self.client.get(
            reverse("person-detail", args=[run.pk, decision.person.code]),
        ).json()
        other_person = run.people.exclude(pk=decision.person_id).order_by("id").first()
        other_view = self.client.get(reverse("person-detail", args=[run.pk, other_person.code])).json()

        own_decision = owner_view["decision_history"][-1]
        self.assertEqual(own_decision["provider_evidence"]["winner"]["provider"], "jev")
        self.assertEqual([item["provider"] for item in own_decision["provider_evidence"]["attempts"]],
                         ["system_one", "jev"])
        self.assertNotIn("jev-test", str(other_view))


class ProviderReadinessApiTests(TestCase):
    @patch("world.views.decision_provider_readiness")
    def test_provider_readiness_is_separate_from_database_health_and_has_no_secrets(self, probe):
        probe.return_value = {
            "status": "ready", "version": "0.40.21", "model": "d1:3b-v2-32768",
            "expected_context_tokens": 32768, "loaded_context_tokens": 32768,
            "fallback_ready": True, "action": "Ready for local decisions.",
        }

        response = self.client.get(reverse("decision-providers"))
        payload = response.json()

        self.assertEqual(response.status_code, 200)
        self.assertEqual(payload["default_provider"], "system_one")
        local = next(item for item in payload["providers"] if item["code"] == "system_one")
        self.assertEqual(local.get("status"), "ready", payload)
        self.assertTrue(local["fallback_ready"])
        self.assertNotIn("api_key", str(payload).casefold())
        self.assertNotIn("secret", str(payload).casefold())
        probe.assert_called_once()


class SystemOneReadinessProbeTests(SimpleTestCase):
    def _transport(self, *, version="0.40.21", model_present=True, loaded=True, context=32768,
                   request_urls=None):
        calls = []

        def respond(request):
            calls.append(request.url.path)
            if request_urls is not None:
                request_urls.append(str(request.url))
            if request.url.path == "/api/version":
                return httpx.Response(200, json={"version": version})
            if request.url.path == "/api/tags":
                models = [{"name": "d1:3b-v2-32768", "digest": "b914d2c69dc5c8ab442dc7ebbdd53c3d0abaa2fdc8a1b8a4c4248be33c250ffa"}] if model_present else []
                return httpx.Response(200, json={"models": models})
            if request.url.path == "/api/show":
                return httpx.Response(200, json={"model_info": {}, "serving_context_length": 32768})
            if request.url.path == "/api/ps":
                models = [{"name": "d1:3b-v2-32768", "context_length": context}] if loaded else []
                return httpx.Response(200, json={"models": models})
            return httpx.Response(404)

        return httpx.MockTransport(respond), calls

    @patch("world.systemone_context.verify_context_profile")
    def test_ready_requires_exact_profile_and_loaded_context(self, verify_profile):
        from world.provider_readiness import probe_system_one

        request_urls = []
        transport, calls = self._transport(request_urls=request_urls)
        with override_settings(
                SYSTEM_ONE_OLLAMA_BASE_URL="http://system-one.test",
                OLLAMA_BASE_URL="http://qwen.test",
        ):
            result = probe_system_one(transport=transport)

        self.assertEqual(result["status"], "ready")
        self.assertEqual(result["loaded_context_tokens"], 32768)
        self.assertEqual(calls, ["/api/version", "/api/tags", "/api/show", "/api/ps"])
        self.assertEqual(request_urls, [
            "http://system-one.test/api/version",
            "http://system-one.test/api/tags",
            "http://system-one.test/api/show",
            "http://system-one.test/api/ps",
        ])
        verify_profile.assert_called_once_with(
            model="d1:3b-v2-32768", model_digest="b914d2c69dc5c8ab442dc7ebbdd53c3d0abaa2fdc8a1b8a4c4248be33c250ffa",
            template=None, context_tokens=32768, version="0.40.21",
        )

    def test_newly_installed_model_reports_not_loaded_without_loading_it(self):
        from world.provider_readiness import probe_system_one

        transport, calls = self._transport(loaded=False)
        with patch("world.systemone_context.verify_context_profile"):
            result = probe_system_one(base_url="http://ollama.test", transport=transport)

        self.assertEqual(result["status"], "not_loaded")
        self.assertNotIn("loaded_context_tokens", result)
        self.assertNotIn("/v1/systemone", calls)

    def test_unsupported_server_is_reported_without_probing_or_loading_a_model(self):
        from world.provider_readiness import probe_system_one

        transport, calls = self._transport(version="0.40.22")
        result = probe_system_one(base_url="http://ollama.test", transport=transport)

        self.assertEqual(result["status"], "unsupported_version")
        self.assertEqual(result["version"], "0.40.22")
        self.assertEqual(calls, ["/api/version"])

    def test_absent_local_model_reports_model_missing(self):
        from world.provider_readiness import probe_system_one

        transport, calls = self._transport(model_present=False)
        result = probe_system_one(base_url="http://ollama.test", transport=transport)

        self.assertEqual(result["status"], "model_missing")
        self.assertEqual(calls, ["/api/version", "/api/tags"])

    def test_unexpected_loaded_context_is_not_ready(self):
        from world.provider_readiness import probe_system_one

        transport, _ = self._transport(context=8192)
        with patch("world.systemone_context.verify_context_profile"):
            result = probe_system_one(base_url="http://ollama.test", transport=transport)

        self.assertEqual(result["status"], "unsupported_version")
        self.assertEqual(result["loaded_context_tokens"], 8192)


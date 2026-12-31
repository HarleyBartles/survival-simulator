import json
from uuid import uuid4
from unittest.mock import patch

import httpx
from django.test import RequestFactory, SimpleTestCase, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from world.models import Boundary, DecisionRequest, ProviderInvocation, ProviderSubmission, Run
from world.providers.views import decision_provider_catalog
from world.provider_attempt_history import (
    ProviderAttemptHistoryError, ProviderAttemptRecorder, reconcile_run_provider_attempts,
)
from world.run_runtime_commands import acquire_run_lease
from world.runs.tests.support import create_run


class ProviderSelectionTests(TestCase):
    def test_new_run_defaults_to_system_one_and_persists_provider(self):
        response = self.client.post(
            reverse("runs:create-v3"), data=json.dumps({
                "start": {"code": "first_hotel", "start_time": 28800,
                          "guest_count": 1, "cook_count": 4, "housekeeper_count": 1},
                "settings": {"seed": 4},
            }),
            content_type="application/json",
        )

        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.json()["provider"], "system_one")
        self.assertEqual(Run.objects.get(pk=response.json()["id"]).provider, "system_one")

    def test_unknown_provider_is_rejected_from_typed_catalog(self):
        response = self.client.post(
            reverse("runs:create-v3"), data=json.dumps({
                "provider": "invented",
                "start": {"code": "first_hotel", "start_time": 28800,
                          "guest_count": 1, "cook_count": 4, "housekeeper_count": 1},
                "settings": {"seed": 5},
            }),
            content_type="application/json",
        )

        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()["error"], "invalid_provider")

    def test_person_detail_projects_provider_attempts_only_for_the_request_owner(self):
        run = create_run(person_count=12, seed=7, provider="scripted")
        owner = run.people.order_by("id").first()
        boundary = Boundary.objects.create(
            run=run, sequence=1, simulation_time=run.simulation_time,
            status=Boundary.Status.APPLIED, base_revision=run.revision,
        )
        decision = DecisionRequest.objects.create(
            boundary=boundary, person=owner, status=DecisionRequest.Status.APPLIED,
            packet={"person": {"id": owner.code}, "options": []},
        )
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
            reverse("people:detail", args=[run.pk, decision.person.code]),
        ).json()
        other_person = run.people.exclude(pk=decision.person_id).order_by("id").first()
        other_view = self.client.get(reverse("people:detail", args=[run.pk, other_person.code])).json()

        own_decision = owner_view["decision_history"][-1]
        self.assertEqual(own_decision["provider_evidence"]["winner"]["provider"], "jev")
        self.assertEqual([item["provider"] for item in own_decision["provider_evidence"]["attempts"]],
                         ["system_one", "jev"])
        self.assertNotIn("jev-test", str(other_view))


class HistoricalProviderAttemptTests(TestCase):
    def _legacy_claim(self):
        run = create_run(person_count=12, seed=702, provider="system_one")
        Run.objects.filter(pk=run.pk).update(execution_version=Run.ExecutionVersion.V2,
                                             provider_attempt_contract_version=1)
        run.execution_version = Run.ExecutionVersion.V2
        run.provider_attempt_contract_version = 1
        run.provider_attempt_contract_version = 1
        run.save(update_fields=["provider_attempt_contract_version"])
        person = run.people.order_by("id").first()
        boundary = Boundary.objects.create(
            run=run, sequence=1, simulation_time=run.simulation_time,
            status=Boundary.Status.FROZEN, base_revision=run.revision,
        )
        token = str(uuid4())
        decision = DecisionRequest.objects.create(
            boundary=boundary, person=person, status=DecisionRequest.Status.CLAIMED,
            packet={"person": {"id": person.code}, "options": []},
            attempt_count=1, claim_token=token, claimed_at=timezone.now(),
        )
        owner_id = uuid4()
        generation = acquire_run_lease(run.pk, owner_id)
        invocation = ProviderInvocation.objects.create(
            run=run, decision_request=decision, source_revision=run.revision,
            ordinal=1, owner_generation=generation, claim_token=token,
            requested_provider=run.provider,
        )
        return run, decision, owner_id, generation, invocation

    def test_retired_v2_writer_cannot_append_a_provider_submission(self):
        _run, _decision, owner_id, generation, invocation = self._legacy_claim()
        recorder = ProviderAttemptRecorder(invocation, owner_id, generation)

        with self.assertRaises(ProviderAttemptHistoryError):
            recorder.start_submission(
                task=ProviderSubmission.Task.PERSON_DECISION,
                provider=ProviderSubmission.Provider.SYSTEM_ONE,
                model_code="system_one_verified_v1",
            )

        self.assertFalse(ProviderSubmission.objects.filter(invocation=invocation).exists())

    def test_persisted_v2_provider_attempt_remains_readable(self):
        run, decision, _owner_id, generation, invocation = self._legacy_claim()
        decision.status = DecisionRequest.Status.APPLIED
        decision.answer = {"option_id": "continue"}
        decision.save(update_fields=["status", "answer"])
        submission = ProviderSubmission.objects.create(
            invocation=invocation, ordinal=1,
            task=ProviderSubmission.Task.PERSON_DECISION,
            provider=ProviderSubmission.Provider.SYSTEM_ONE,
            owner_generation=generation, model_code="system_one_verified_v1",
            status=ProviderSubmission.Status.ANSWERED,
        )
        submission.completed_at = timezone.now()
        submission.save(update_fields=["completed_at"])
        invocation.status = ProviderInvocation.Status.COMPLETED
        invocation.answer_persisted = True
        invocation.completed_at = timezone.now()
        invocation.save(update_fields=["status", "answer_persisted", "completed_at"])

        evidence = reconcile_run_provider_attempts(run.pk)

        self.assertEqual(evidence["coverage_status"], "verified")
        self.assertEqual(evidence["invocation_count"], 1)
        self.assertEqual(evidence["submission_count"], 1)
        self.assertEqual(evidence["submissions_by_provider"], {"system_one": 1})


class ProviderReadinessApiTests(SimpleTestCase):
    @patch("world.providers.views.decision_provider_readiness")
    def test_provider_catalog_reports_local_readiness(self, probe):
        probe.return_value = {
            "status": "ready", "version": "0.40.21", "model": "d1:3b-v2-32768",
            "expected_context_tokens": 32768, "loaded_context_tokens": 32768,
            "fallback_ready": True, "action": "Ready for local decisions.",
        }

        response = decision_provider_catalog(RequestFactory().get(reverse("providers:catalog")))
        payload = json.loads(response.content)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(payload["default_provider"], "system_one")
        local = next(item for item in payload["providers"] if item["code"] == "system_one")
        self.assertEqual(local.get("status"), "ready", payload)
        self.assertTrue(local["fallback_ready"])
        probe.assert_called_once()

    @patch("world.providers.views.decision_provider_readiness")
    def test_local_system_one_stays_ready_when_hosted_fallback_is_missing(self, probe):
        probe.return_value = {
            "status": "ready", "version": "0.40.21", "model": "d1:3b-v2-32768",
            "expected_context_tokens": 32768, "loaded_context_tokens": 32768,
            "fallback_ready": False, "action": "Local System One is ready for decisions.",
        }

        response = decision_provider_catalog(RequestFactory().get(reverse("providers:catalog")))
        payload = json.loads(response.content)
        local = next(item for item in payload["providers"] if item["code"] == "system_one")
        hosted = next(item for item in payload["providers"] if item["code"] == "jev")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(local["status"], "ready")
        self.assertFalse(local["fallback_ready"])
        self.assertEqual(hosted["status"], "unavailable")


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

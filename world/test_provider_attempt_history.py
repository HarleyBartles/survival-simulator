import asyncio
import json
from datetime import timedelta
from uuid import uuid4
from unittest.mock import AsyncMock, patch

import httpx
from django.core.management import call_command
from django.db.models.deletion import RestrictedError
from django.test import Client, TransactionTestCase
from django.urls import reverse
from django.utils import timezone

from world.communication import NoticeGenerationError, _generate_with_fallback
from world.decision import JevProvider, SystemOneProvider, SystemOneWithJevFallback
from world.models import (
    AdvanceProviderWork,
    DecisionRequest,
    ProviderInvocation,
    ProviderSubmission,
    Run,
    RunRuntimeLease,
)
from world.provider_attempt_history import (
    ProviderAttemptHistoryError,
    ProviderAttemptRecorder,
    bind_provider_attempt_recorder,
    reconcile_run_provider_attempts,
)
from world.run_runtime_commands import acquire_run_lease
from world.scenario import create_storm_hotel_run
from world.services import (
    _claim_advance_provider_work,
    _persist_advance_provider_work,
    _resolve_one,
    advance_run,
    continue_run,
    create_run,
    freeze_decisions,
    resolve_decisions,
)


class ProviderAttemptHistoryPersistenceTests(TransactionTestCase):
    reset_sequences = True

    def setUp(self):
        self.run = create_storm_hotel_run(person_count=12, seed=2026121801, provider="scripted")
        self.run.provider_attempt_contract_version = 1
        self.run.save(update_fields=["provider_attempt_contract_version"])
        self.owner_id = uuid4()
        self.generation = acquire_run_lease(self.run.pk, self.owner_id, lease_seconds=300)
        self.work = AdvanceProviderWork.objects.create(
            run=self.run, source_revision=self.run.revision,
            status=AdvanceProviderWork.Status.CLAIMED,
        )
        self.invocation = ProviderInvocation.objects.create(
            run=self.run, advance_provider_work=self.work,
            source_revision=self.work.source_revision, ordinal=1,
            owner_generation=self.generation, claim_token=str(uuid4()),
            requested_provider="language",
        )
        self.recorder = ProviderAttemptRecorder(
            self.invocation, self.owner_id, self.generation,
        )

    def _complete_notice_history(self):
        submission_id = self.recorder.start_submission(
            task=ProviderSubmission.Task.NOTICE_GENERATION,
            provider=ProviderSubmission.Provider.OLLAMA,
            model_code="notice_local_qwen3_v1",
        )
        self.recorder.finish_submission(
            submission_id, status=ProviderSubmission.Status.ANSWERED,
        )
        _persist_advance_provider_work(
            self.work, self.work.source_revision,
            owner_id=self.owner_id, fencing_generation=self.generation,
            result={"notice": "A bounded result."},
        )
        self.invocation.refresh_from_db()
        return ProviderSubmission.objects.get(pk=submission_id)

    def test_lost_local_notice_response_is_recorded_before_post_and_never_falls_back(self):
        requests = []

        def transport_handler(request):
            requests.append(request.url.host)
            started = list(ProviderSubmission.objects.filter(
                invocation=self.invocation, status=ProviderSubmission.Status.STARTED,
            ))
            self.assertEqual(len(started), 1, "write-ahead row must exist before transport starts")
            raise httpx.ReadTimeout("the response was lost after submission")

        with bind_provider_attempt_recorder(
                self.recorder, task=ProviderSubmission.Task.NOTICE_GENERATION):
            with self.assertRaises(NoticeGenerationError):
                _generate_with_fallback(
                    "A bounded notice prompt.", lambda _text: "", max_tokens=20,
                    local_url="http://local-qwen.test", local_model="qwen3.5:4b",
                    hosted_model="hosted-test", hosted_api_key="test-key",
                    transport=httpx.MockTransport(transport_handler),
                )

        _persist_advance_provider_work(
            self.work, self.work.source_revision,
            owner_id=self.owner_id, fencing_generation=self.generation,
            error_code="provider_work_failed",
        )

        self.assertEqual(requests, ["local-qwen.test"])
        submission = ProviderSubmission.objects.get(invocation=self.invocation)
        self.assertEqual(submission.status, ProviderSubmission.Status.AMBIGUOUS)
        self.assertEqual(submission.error_category, "ambiguous_provider_outcome")
        self.assertEqual(submission.provider, ProviderSubmission.Provider.OLLAMA)
        self.invocation.refresh_from_db()
        self.assertEqual(self.invocation.status, ProviderInvocation.Status.AMBIGUOUS)
        self.assertEqual(
            reconcile_run_provider_attempts(self.run.pk)["coverage_status"], "ambiguous",
        )

    def test_known_local_response_links_the_allowed_hosted_fallback(self):
        requests = []

        def transport_handler(request):
            requests.append(request.url.host)
            started = list(ProviderSubmission.objects.filter(
                invocation=self.invocation, status=ProviderSubmission.Status.STARTED,
            ))
            self.assertEqual(len(started), 1, "each inference POST needs a committed start row")
            if request.url.host == "local-qwen.test":
                return httpx.Response(503, json={"error": "temporarily unavailable"})
            return httpx.Response(200, json={"choices": [{"message": {
                "content": "Breakfast is unavailable and no reopening time is known."
            }}]})

        with bind_provider_attempt_recorder(
                self.recorder, task=ProviderSubmission.Task.NOTICE_GENERATION):
            generated = _generate_with_fallback(
                "A bounded notice prompt.", lambda _text: "", max_tokens=20,
                local_url="http://local-qwen.test", local_model="qwen3.5:4b",
                hosted_model="hosted-test", hosted_api_key="test-key",
                transport=httpx.MockTransport(transport_handler),
            )

        _persist_advance_provider_work(
            self.work, self.work.source_revision,
            owner_id=self.owner_id, fencing_generation=self.generation,
            result={"notice": generated.text},
        )

        local, hosted = list(ProviderSubmission.objects.filter(
            invocation=self.invocation,
        ).order_by("ordinal"))
        self.assertEqual(requests, ["local-qwen.test", "openrouter.ai"])
        self.assertEqual(local.status, ProviderSubmission.Status.PROVIDER_ERROR)
        self.assertEqual(hosted.status, ProviderSubmission.Status.ANSWERED)
        self.assertEqual(hosted.fallback_from_id, local.pk)
        self.assertEqual(
            reconcile_run_provider_attempts(self.run.pk)["coverage_status"], "verified",
        )

    def test_local_notice_connect_failure_proves_no_delivery_and_allows_hosted_fallback(self):
        transport_attempts = []
        delivered_responses = []

        def transport_handler(request):
            transport_attempts.append(request.url.host)
            if request.url.host == "local-qwen.test":
                raise httpx.ConnectError("connection refused before establishment", request=request)
            delivered_responses.append(request.url.host)
            return httpx.Response(200, json={"choices": [{"message": {
                "content": "Breakfast is unavailable and no reopening time is known."
            }}]})

        with bind_provider_attempt_recorder(
                self.recorder, task=ProviderSubmission.Task.NOTICE_GENERATION):
            generated = _generate_with_fallback(
                "A bounded notice prompt.", lambda _text: "", max_tokens=20,
                local_url="http://local-qwen.test", local_model="qwen3.5:4b",
                hosted_model="hosted-test", hosted_api_key="test-key",
                transport=httpx.MockTransport(transport_handler),
            )

        _persist_advance_provider_work(
            self.work, self.work.source_revision,
            owner_id=self.owner_id, fencing_generation=self.generation,
            result={"notice": generated.text},
        )

        local, hosted = list(self.invocation.submissions.order_by("ordinal"))
        self.assertEqual(transport_attempts, ["local-qwen.test", "openrouter.ai"])
        self.assertEqual(delivered_responses, ["openrouter.ai"])
        self.assertEqual(local.status, ProviderSubmission.Status.CANCELLED_BEFORE_SEND)
        self.assertEqual(local.error_category, "network")
        self.assertEqual(hosted.status, ProviderSubmission.Status.ANSWERED)
        self.assertEqual(hosted.fallback_from_id, local.pk)
        self.assertEqual(
            reconcile_run_provider_attempts(self.run.pk)["coverage_status"], "verified",
        )

    def test_failed_write_ahead_recording_prevents_the_notice_http_request(self):
        requests = []

        with patch.object(
                self.recorder, "start_submission",
                side_effect=ProviderAttemptHistoryError("write-ahead insert failed")):
            with bind_provider_attempt_recorder(
                    self.recorder, task=ProviderSubmission.Task.NOTICE_GENERATION):
                with self.assertRaises(ProviderAttemptHistoryError):
                    _generate_with_fallback(
                        "A bounded notice prompt.", lambda _text: "", max_tokens=20,
                        local_url="http://local-qwen.test", local_model="qwen3.5:4b",
                        hosted_model="hosted-test", hosted_api_key="test-key",
                        transport=httpx.MockTransport(
                            lambda request: requests.append(request.url.host)
                            or httpx.Response(200, json={"response": "ok"}),
                        ),
                    )

        self.assertEqual(requests, [])
        self.assertFalse(ProviderSubmission.objects.filter(invocation=self.invocation).exists())

    def test_reconciliation_fails_closed_when_a_provider_work_claim_has_no_invocation(self):
        self.invocation.delete()

        summary = reconcile_run_provider_attempts(self.run.pk)

        self.assertEqual(summary["coverage_status"], "incomplete")

    def test_reconciliation_rejects_unknown_submission_status(self):
        submission = self._complete_notice_history()
        self.assertEqual(reconcile_run_provider_attempts(self.run.pk)["coverage_status"], "verified")

        ProviderSubmission.objects.filter(pk=submission.pk).update(status="unknown_outcome")

        summary = reconcile_run_provider_attempts(self.run.pk)
        self.assertEqual(summary["coverage_status"], "incomplete")
        self.assertEqual(summary["submissions_by_outcome"], {"unknown": 1})

    def test_reconciliation_rejects_unknown_invocation_status(self):
        self._complete_notice_history()
        self.assertEqual(reconcile_run_provider_attempts(self.run.pk)["coverage_status"], "verified")

        ProviderInvocation.objects.filter(pk=self.invocation.pk).update(status="unknown_state")

        self.assertEqual(reconcile_run_provider_attempts(self.run.pk)["coverage_status"], "incomplete")

    def test_reconciliation_rejects_terminal_submission_without_completion_time(self):
        submission = self._complete_notice_history()

        ProviderSubmission.objects.filter(pk=submission.pk).update(completed_at=None)

        self.assertEqual(reconcile_run_provider_attempts(self.run.pk)["coverage_status"], "incomplete")

    def test_reconciliation_rejects_terminal_invocation_without_completion_time(self):
        self._complete_notice_history()

        ProviderInvocation.objects.filter(pk=self.invocation.pk).update(completed_at=None)

        self.assertEqual(reconcile_run_provider_attempts(self.run.pk)["coverage_status"], "incomplete")

    def test_reconciliation_rejects_submission_started_before_its_invocation(self):
        submission = self._complete_notice_history()
        started_at = self.invocation.started_at - timedelta(seconds=2)
        completed_at = self.invocation.started_at - timedelta(seconds=1)

        ProviderSubmission.objects.filter(pk=submission.pk).update(
            started_at=started_at, completed_at=completed_at,
        )

        self.assertEqual(reconcile_run_provider_attempts(self.run.pk)["coverage_status"], "incomplete")

    def test_reconciliation_rejects_submission_started_after_terminal_invocation(self):
        submission = self._complete_notice_history()
        started_at = self.invocation.completed_at + timedelta(seconds=1)
        completed_at = self.invocation.completed_at + timedelta(seconds=2)

        ProviderSubmission.objects.filter(pk=submission.pk).update(
            started_at=started_at, completed_at=completed_at,
        )

        self.assertEqual(reconcile_run_provider_attempts(self.run.pk)["coverage_status"], "incomplete")

    def test_reconciliation_rejects_submission_completed_after_terminal_invocation(self):
        submission = self._complete_notice_history()

        ProviderSubmission.objects.filter(pk=submission.pk).update(
            completed_at=self.invocation.completed_at + timedelta(seconds=1),
        )

        self.assertEqual(reconcile_run_provider_attempts(self.run.pk)["coverage_status"], "incomplete")

    def test_reconciliation_rejects_invocation_with_a_stale_source_revision(self):
        self._complete_notice_history()

        ProviderInvocation.objects.filter(pk=self.invocation.pk).update(
            source_revision=self.work.source_revision + 1,
        )

        self.assertEqual(reconcile_run_provider_attempts(self.run.pk)["coverage_status"], "incomplete")

    def test_reconciliation_rejects_submission_task_inconsistent_with_claim_source(self):
        submission = self._complete_notice_history()

        ProviderSubmission.objects.filter(pk=submission.pk).update(
            task=ProviderSubmission.Task.PERSON_DECISION,
        )

        self.assertEqual(reconcile_run_provider_attempts(self.run.pk)["coverage_status"], "incomplete")

    def test_stale_generation_cannot_start_a_submission(self):
        from world.run_runtime_commands import RunRuntimeOwnershipError

        lease = RunRuntimeLease.objects.get(run=self.run)
        lease.lease_expires_at = timezone.now() - timedelta(seconds=1)
        lease.save(update_fields=["lease_expires_at"])
        acquire_run_lease(self.run.pk, uuid4(), lease_seconds=300)

        with self.assertRaises(RunRuntimeOwnershipError):
            self.recorder.start_submission(
                task=ProviderSubmission.Task.NOTICE_GENERATION,
                provider=ProviderSubmission.Provider.OLLAMA,
                model_code="notice_local_qwen3_v1",
            )

        self.assertFalse(ProviderSubmission.objects.filter(invocation=self.invocation).exists())

    def test_stale_generation_cannot_terminalize_a_submission(self):
        from world.run_runtime_commands import RunRuntimeOwnershipError

        submission_id = self.recorder.start_submission(
            task=ProviderSubmission.Task.NOTICE_GENERATION,
            provider=ProviderSubmission.Provider.OLLAMA,
            model_code="notice_local_qwen3_v1",
        )
        lease = RunRuntimeLease.objects.get(run=self.run)
        lease.lease_expires_at = timezone.now() - timedelta(seconds=1)
        lease.save(update_fields=["lease_expires_at"])
        acquire_run_lease(self.run.pk, uuid4(), lease_seconds=300)

        with self.assertRaises(RunRuntimeOwnershipError):
            self.recorder.finish_submission(
                submission_id, status=ProviderSubmission.Status.ANSWERED,
            )

        submission = ProviderSubmission.objects.get(pk=submission_id)
        self.assertEqual(submission.status, ProviderSubmission.Status.STARTED)
        self.assertIsNone(submission.completed_at)

    def test_attempt_history_cannot_be_removed_independently_of_its_run(self):
        self.recorder.start_submission(
            task=ProviderSubmission.Task.NOTICE_GENERATION,
            provider=ProviderSubmission.Provider.OLLAMA,
            model_code="notice_local_qwen3_v1",
        )

        with self.assertRaises(RestrictedError):
            self.work.delete()
        with self.assertRaises(RestrictedError):
            self.invocation.delete()
        self.assertTrue(ProviderInvocation.objects.filter(pk=self.invocation.pk).exists())
        self.assertTrue(ProviderSubmission.objects.filter(invocation=self.invocation).exists())

    def test_service_created_runs_pin_new_history_while_legacy_rows_stay_unversioned(self):
        run = create_run(person_count=12, seed=2026121802, provider="scripted")
        self.assertEqual(run.provider_attempt_contract_version, 1)

        run.provider_attempt_contract_version = None
        run.save(update_fields=["provider_attempt_contract_version"])
        self.assertEqual(
            reconcile_run_provider_attempts(run.pk)["coverage_status"], "unversioned",
        )

    def test_versioned_direct_decision_resolution_fails_before_provider_work_without_owner(self):
        run = create_run(person_count=12, seed=2026121810, provider="scripted")
        decision = run.boundaries.get(status="frozen").decisions.order_by("id").first()
        owner_id = uuid4()
        acquire_run_lease(run.pk, owner_id, lease_seconds=300)

        with self.assertRaisesRegex(
                ProviderAttemptHistoryError,
                "Versioned Run decision resolution requires a fenced owner context"):
            resolve_decisions(run)

        with self.assertRaisesRegex(
                ProviderAttemptHistoryError,
                "Versioned Run decision freezing requires a fenced owner context"):
            freeze_decisions(run)
        with self.assertRaisesRegex(
                ProviderAttemptHistoryError,
                "Versioned Run advancement requires a fenced owner context"):
            advance_run(run)

        Run.objects.filter(pk=run.pk).update(status=Run.Status.PAUSED)
        with self.assertRaisesRegex(
                ProviderAttemptHistoryError,
                "Versioned Run continuation requires a fenced owner context"):
            continue_run(run)

        decision.refresh_from_db()
        self.assertEqual(decision.status, DecisionRequest.Status.PENDING)
        self.assertEqual(decision.attempt_count, 0)
        self.assertEqual(Run.objects.get(pk=run.pk).status, Run.Status.PAUSED)
        self.assertFalse(ProviderInvocation.objects.filter(run=run).exists())
        self.assertFalse(ProviderSubmission.objects.filter(invocation__run=run).exists())

    def test_operator_retry_keeps_ambiguous_history_and_links_new_revision(self):
        run = create_storm_hotel_run(person_count=12, seed=2026121803, provider="scripted")
        run.provider_attempt_contract_version = 1
        run.save(update_fields=["provider_attempt_contract_version"])
        first_owner = uuid4()
        first_generation = acquire_run_lease(run.pk, first_owner, lease_seconds=300)
        old_work = AdvanceProviderWork.objects.create(
            run=run, source_revision=run.revision, status=AdvanceProviderWork.Status.CLAIMED,
        )
        old_invocation = ProviderInvocation.objects.create(
            run=run, advance_provider_work=old_work, source_revision=run.revision,
            ordinal=1, owner_generation=first_generation, claim_token=str(uuid4()),
            requested_provider="language",
        )
        old_recorder = ProviderAttemptRecorder(old_invocation, first_owner, first_generation)
        old_recorder.start_submission(
            task=ProviderSubmission.Task.NOTICE_GENERATION,
            provider=ProviderSubmission.Provider.OLLAMA,
            model_code="notice_local_qwen3_v1",
        )

        call_command(
            "retry_advance_provider_work", run.pk, run.revision,
            operator="operator-1", reason="confirmed previous worker stopped",
            confirm_no_worker=True, verbosity=0,
        )

        old_work.refresh_from_db()
        old_invocation.refresh_from_db()
        prior_submission = ProviderSubmission.objects.get(invocation=old_invocation)
        self.assertEqual(old_work.status, AdvanceProviderWork.Status.FAILED)
        self.assertEqual(old_invocation.status, ProviderInvocation.Status.AMBIGUOUS)
        self.assertEqual(prior_submission.status, ProviderSubmission.Status.AMBIGUOUS)
        event = run.events.get(kind="provider_work_retry_authorized")
        self.assertEqual(event.payload["source_revision"], old_work.source_revision)
        self.assertEqual(event.payload["operator"], "operator-1")
        self.assertNotIn("provider_invocation_id", event.payload)

        run.refresh_from_db()
        retry_owner = uuid4()
        retry_generation = acquire_run_lease(run.pk, retry_owner, lease_seconds=300)
        retry_work, cached_result = _claim_advance_provider_work(
            run, run.revision, owner_id=retry_owner, fencing_generation=retry_generation,
        )
        self.assertIsNone(cached_result)
        retry_invocation = ProviderInvocation.objects.get(advance_provider_work=retry_work)
        self.assertEqual(retry_invocation.retry_of_id, old_invocation.pk)
        self.assertEqual(retry_invocation.retry_authorization_event_id, event.pk)

        retry_recorder = ProviderAttemptRecorder(
            retry_invocation, retry_owner, retry_generation,
        )
        retry_submission_id = retry_recorder.start_submission(
            task=ProviderSubmission.Task.NOTICE_GENERATION,
            provider=ProviderSubmission.Provider.OLLAMA,
            model_code="notice_local_qwen3_v1",
        )
        retry_recorder.finish_submission(
            retry_submission_id, status=ProviderSubmission.Status.ANSWERED,
        )
        _persist_advance_provider_work(
            retry_work, run.revision,
            owner_id=retry_owner, fencing_generation=retry_generation,
            result={"notice": "saved"},
        )

        summary = reconcile_run_provider_attempts(run.pk)
        self.assertEqual(summary["coverage_status"], "complete_with_deviation")
        self.assertEqual(summary["submission_count"], 2)
        self.assertEqual(summary["ambiguous_count"], 1)
        self.assertTrue(summary["operator_retry_used"])


class DecisionProviderAttemptPersistenceTests(TransactionTestCase):
    def test_stale_claim_without_a_submission_is_preserved_before_reclaim(self):
        from world.services import _claim_decision, DECISION_CLAIM_LEASE

        run = create_run(person_count=12, seed=2026121809, provider="jev")
        owner_id = uuid4()
        generation = acquire_run_lease(run.pk, owner_id, lease_seconds=300)
        decision = run.boundaries.get(status="frozen").decisions.order_by("id").first()
        first_token = _claim_decision(
            decision.pk, runtime_owner_id=owner_id, fencing_generation=generation,
        )
        first_invocation = ProviderInvocation.objects.get(
            decision_request=decision, claim_token=first_token,
        )
        decision.claimed_at = timezone.now() - DECISION_CLAIM_LEASE - timedelta(seconds=1)
        decision.save(update_fields=["claimed_at"])

        second_token = _claim_decision(
            decision.pk, runtime_owner_id=owner_id, fencing_generation=generation,
        )

        first_invocation.refresh_from_db()
        decision.refresh_from_db()
        second_invocation = ProviderInvocation.objects.get(
            decision_request=decision, claim_token=second_token,
        )
        self.assertNotEqual(first_token, second_token)
        self.assertEqual(first_invocation.status, ProviderInvocation.Status.FAILED)
        self.assertEqual(first_invocation.resolution_code, "stale_claim_before_submission")
        self.assertEqual(second_invocation.status, ProviderInvocation.Status.STARTED)
        self.assertEqual(decision.attempt_count, 2)

    def test_v3_api_create_pins_new_run_and_detail_keeps_attempt_rows_private(self):
        client = Client()
        created = client.post(
            reverse("runs:create-v3"),
            data=json.dumps({
                "provider": "scripted",
                "start": {"code": "provider-ledger-v3", "start_time": 28800,
                          "guest_count": 1, "cook_count": 4, "housekeeper_count": 1},
                "settings": {"seed": 2026121807},
            }),
            content_type="application/json",
        )
        self.assertEqual(created.status_code, 201, created.json())
        run = Run.objects.get(pk=created.json()["id"])
        self.assertEqual(run.provider_attempt_contract_version, 2)

        detail = client.get(reverse("runs:detail", args=[run.pk]))
        self.assertEqual(detail.status_code, 200, detail.json())
        self.assertNotIn("provider_attempt_contract_version", detail.json())
        self.assertNotIn("provider_attempts", detail.json())
        self.assertNotIn("provider_attempt_history", detail.json())

        legacy_run = create_storm_hotel_run(
            person_count=12, seed=2026121808, provider="scripted",
        )
        self.assertIsNone(legacy_run.provider_attempt_contract_version)
        legacy_detail = client.get(reverse("runs:detail", args=[legacy_run.pk]))
        self.assertEqual(legacy_detail.status_code, 200, legacy_detail.json())
        self.assertIsNone(Run.objects.get(pk=legacy_run.pk).provider_attempt_contract_version)
        self.assertNotIn("provider_attempt_history", legacy_detail.json())

    def test_answered_jev_submission_is_persisted_with_the_fenced_decision_claim(self):
        run = create_run(person_count=12, seed=2026121804, provider="jev")
        owner_id = uuid4()
        generation = acquire_run_lease(run.pk, owner_id, lease_seconds=300)
        decision = run.boundaries.get(status="frozen").decisions.order_by("id").first()
        posts = []

        def transport_handler(request):
            posts.append(request.url.path)
            body = json.loads(request.content)
            request_id = next(iter(body["questions"]))
            option_ids = sorted(body["questions"][request_id]["criteria"])
            selected = option_ids[0]
            return httpx.Response(200, json={
                "model": "jev-test-model",
                "usage": {"input_tokens": 100, "output_tokens": 2},
                "answers": {request_id: {
                    "type": "choice", "choice": selected,
                    "probabilities": {item: float(item == selected) for item in option_ids},
                }},
            })

        provider = JevProvider(
            route="typesafe", api_key="test-key",
            transport=httpx.MockTransport(transport_handler),
        )
        self.assertTrue(_resolve_one(
            decision.pk, provider, runtime_owner_id=owner_id,
            fencing_generation=generation,
        ))

        invocation = decision.provider_invocations.get()
        submission = invocation.submissions.get()
        decision.refresh_from_db()
        self.assertEqual(posts, ["/v1/systemone"])
        self.assertEqual(decision.status, "answered")
        self.assertEqual(invocation.status, ProviderInvocation.Status.COMPLETED)
        self.assertTrue(invocation.answer_persisted)
        self.assertEqual(submission.status, ProviderSubmission.Status.ANSWERED)
        self.assertEqual(submission.input_tokens, 100)
        self.assertEqual(submission.output_tokens, 2)
        summary = reconcile_run_provider_attempts(run.pk)
        self.assertEqual(summary["coverage_status"], "verified")
        self.assertEqual(summary["submission_count"], 1)

    def test_lost_system_one_response_stops_the_fenced_decision_chain(self):
        run = create_run(person_count=12, seed=2026121805, provider="system_one")
        owner_id = uuid4()
        generation = acquire_run_lease(run.pk, owner_id, lease_seconds=300)
        decision = run.boundaries.get(status="frozen").decisions.order_by("id").first()
        requests = []
        hosted_factory_calls = []

        def local_transport(request):
            requests.append(request.url.path)
            raise httpx.ReadTimeout("response lost after local inference POST")

        provider = SystemOneWithJevFallback(
            local_provider=SystemOneProvider(transport=httpx.MockTransport(local_transport)),
            hosted_factory=lambda: hosted_factory_calls.append(True), deadline_seconds=2,
        )
        with patch("world.systemone_context.count_prompt_tokens", return_value=1), \
                patch.object(SystemOneProvider, "_verify_profile", new=AsyncMock()), \
                patch("world.decision.schedule_provider_fallback_diagnostic"):
            from world.decision import DecisionError

            with self.assertRaises(DecisionError) as error:
                _resolve_one(
                    decision.pk, provider, runtime_owner_id=owner_id,
                    fencing_generation=generation,
                )

        decision.refresh_from_db()
        invocation = decision.provider_invocations.get()
        submission = invocation.submissions.get()
        self.assertEqual(error.exception.code, "ambiguous_provider_outcome")
        self.assertEqual(requests, ["/v1/systemone"])
        self.assertEqual(hosted_factory_calls, [])
        self.assertEqual(decision.status, "failed")
        self.assertEqual(invocation.status, ProviderInvocation.Status.AMBIGUOUS)
        self.assertEqual(submission.status, ProviderSubmission.Status.AMBIGUOUS)
        self.assertEqual(
            reconcile_run_provider_attempts(run.pk)["coverage_status"], "ambiguous",
        )

    def test_system_one_connect_failure_records_no_send_and_allows_one_jev_fallback(self):
        run = create_run(person_count=12, seed=2026121811, provider="system_one")
        owner_id = uuid4()
        generation = acquire_run_lease(run.pk, owner_id, lease_seconds=300)
        decision = run.boundaries.get(status="frozen").decisions.order_by("id").first()
        local_connect_attempts = []
        delivered_responses = []
        hosted_deliveries = []

        def local_transport(request):
            local_connect_attempts.append(request.url.path)
            raise httpx.ConnectError("connection refused before establishment", request=request)

        def hosted_transport(request):
            hosted_deliveries.append(request.url.path)
            delivered_responses.append(request.url.host)
            body = json.loads(request.content)
            request_id = next(iter(body["questions"]))
            option_ids = sorted(body["questions"][request_id]["criteria"])
            selected = option_ids[0]
            return httpx.Response(200, json={
                "model": "jev-test-model", "usage": {"input_tokens": 100, "output_tokens": 2},
                "answers": {request_id: {
                    "type": "choice", "choice": selected,
                    "probabilities": {item: float(item == selected) for item in option_ids},
                }},
            })

        provider = SystemOneWithJevFallback(
            local_provider=SystemOneProvider(
                base_url="http://local-systemone.test",
                transport=httpx.MockTransport(local_transport),
            ),
            hosted_provider=JevProvider(
                route="typesafe", api_key="test-key",
                transport=httpx.MockTransport(hosted_transport),
            ), deadline_seconds=2,
        )
        with patch("world.systemone_context.count_prompt_tokens", return_value=1), \
                patch.object(SystemOneProvider, "_verify_profile", new=AsyncMock()), \
                patch("world.decision.schedule_provider_fallback_diagnostic"):
            self.assertTrue(_resolve_one(
                decision.pk, provider, runtime_owner_id=owner_id,
                fencing_generation=generation,
            ))

        invocation = decision.provider_invocations.get()
        submissions = list(invocation.submissions.order_by("ordinal"))
        self.assertEqual(local_connect_attempts, ["/v1/systemone", "/v1/systemone"])
        self.assertEqual(delivered_responses, ["api.typesafe.ai"])
        self.assertEqual(hosted_deliveries, ["/v1/systemone"])
        self.assertEqual(
            [row.status for row in submissions],
            [ProviderSubmission.Status.CANCELLED_BEFORE_SEND,
             ProviderSubmission.Status.CANCELLED_BEFORE_SEND,
             ProviderSubmission.Status.ANSWERED],
        )
        self.assertEqual(submissions[-1].fallback_from_id, submissions[-2].pk)
        self.assertEqual(reconcile_run_provider_attempts(run.pk)["coverage_status"], "verified")

    def test_outer_decision_deadline_records_cancelled_system_one_submission_as_ambiguous(self):
        run = create_run(person_count=12, seed=2026121812, provider="system_one")
        owner_id = uuid4()
        generation = acquire_run_lease(run.pk, owner_id, lease_seconds=300)
        decision = run.boundaries.get(status="frozen").decisions.order_by("id").first()
        local_posts = []
        hosted_factory_calls = []

        class WaitingTransport(httpx.AsyncBaseTransport):
            async def handle_async_request(self, request):
                local_posts.append(request.url.path)
                await asyncio.Event().wait()

        provider = SystemOneWithJevFallback(
            local_provider=SystemOneProvider(
                base_url="http://local-systemone.test", transport=WaitingTransport(),
            ),
            hosted_factory=lambda: hosted_factory_calls.append(True), deadline_seconds=1.0,
        )
        with patch("world.systemone_context.count_prompt_tokens", return_value=1), \
                patch.object(SystemOneProvider, "_verify_profile", new=AsyncMock()), \
                patch("world.decision.schedule_provider_fallback_diagnostic"):
            from world.decision import DecisionError

            with self.assertRaises(DecisionError) as error:
                _resolve_one(
                    decision.pk, provider, runtime_owner_id=owner_id,
                    fencing_generation=generation,
                )

        decision.refresh_from_db()
        invocation = decision.provider_invocations.get()
        submission = invocation.submissions.get()
        self.assertEqual(error.exception.code, "provider_deadline_exceeded")
        self.assertEqual(local_posts, ["/v1/systemone"])
        self.assertEqual(hosted_factory_calls, [])
        self.assertEqual(submission.status, ProviderSubmission.Status.AMBIGUOUS)
        self.assertIsNotNone(submission.completed_at)
        self.assertEqual(invocation.status, ProviderInvocation.Status.AMBIGUOUS)
        self.assertIsNotNone(invocation.completed_at)
        self.assertEqual(reconcile_run_provider_attempts(run.pk)["coverage_status"], "ambiguous")

    def test_outer_decision_deadline_records_cancelled_jev_submission_as_ambiguous(self):
        from world.decision import DecisionError

        run = create_run(person_count=12, seed=2026121813, provider="system_one")
        owner_id = uuid4()
        generation = acquire_run_lease(run.pk, owner_id, lease_seconds=300)
        decision = run.boundaries.get(status="frozen").decisions.order_by("id").first()
        jev_posts = []

        class LocalContextFailure:
            name = "system_one"
            model = "d1-test"

            async def choose(self, _packet):
                raise DecisionError("local_context_limit", "The local provider rejected this context")

        class WaitingTransport(httpx.AsyncBaseTransport):
            async def handle_async_request(self, request):
                jev_posts.append(request.url.path)
                await asyncio.Event().wait()

        provider = SystemOneWithJevFallback(
            local_provider=LocalContextFailure(),
            hosted_provider=JevProvider(
                route="typesafe", api_key="test-key", transport=WaitingTransport(),
            ), deadline_seconds=1.0,
        )
        with patch("world.decision.schedule_provider_fallback_diagnostic"):
            with self.assertRaises(DecisionError) as error:
                _resolve_one(
                    decision.pk, provider, runtime_owner_id=owner_id,
                    fencing_generation=generation,
                )

        invocation = decision.provider_invocations.get()
        submission = invocation.submissions.get()
        self.assertEqual(error.exception.code, "provider_deadline_exceeded")
        self.assertEqual(jev_posts, ["/v1/systemone"])
        self.assertEqual(submission.provider, ProviderSubmission.Provider.JEV)
        self.assertEqual(submission.status, ProviderSubmission.Status.AMBIGUOUS)
        self.assertIsNotNone(submission.completed_at)
        self.assertEqual(invocation.status, ProviderInvocation.Status.AMBIGUOUS)
        self.assertEqual(reconcile_run_provider_attempts(run.pk)["coverage_status"], "ambiguous")

    def test_known_local_status_records_each_attempt_and_links_jev_fallback(self):
        run = create_run(person_count=12, seed=2026121806, provider="system_one")
        owner_id = uuid4()
        generation = acquire_run_lease(run.pk, owner_id, lease_seconds=300)
        decision = run.boundaries.get(status="frozen").decisions.order_by("id").first()
        local_posts = []

        def local_transport(request):
            local_posts.append(request.url.path)
            return httpx.Response(503, json={"error": "temporarily unavailable"})

        def hosted_transport(request):
            body = json.loads(request.content)
            request_id = next(iter(body["questions"]))
            option_ids = sorted(body["questions"][request_id]["criteria"])
            selected = option_ids[0]
            return httpx.Response(200, json={
                "model": "jev-test-model", "usage": {"input_tokens": 100, "output_tokens": 2},
                "answers": {request_id: {
                    "type": "choice", "choice": selected,
                    "probabilities": {item: float(item == selected) for item in option_ids},
                }},
            })

        provider = SystemOneWithJevFallback(
            local_provider=SystemOneProvider(transport=httpx.MockTransport(local_transport)),
            hosted_provider=JevProvider(
                route="typesafe", api_key="test-key",
                transport=httpx.MockTransport(hosted_transport),
            ), deadline_seconds=2,
        )
        with patch("world.systemone_context.count_prompt_tokens", return_value=1), \
                patch.object(SystemOneProvider, "_verify_profile", new=AsyncMock()), \
                patch("world.decision.schedule_provider_fallback_diagnostic"):
            self.assertTrue(_resolve_one(
                decision.pk, provider, runtime_owner_id=owner_id,
                fencing_generation=generation,
            ))

        invocation = decision.provider_invocations.get()
        submissions = list(invocation.submissions.order_by("ordinal"))
        self.assertEqual(local_posts, ["/v1/systemone", "/v1/systemone"])
        self.assertEqual(len(submissions), 3)
        self.assertEqual(
            [row.status for row in submissions],
            [ProviderSubmission.Status.PROVIDER_ERROR,
             ProviderSubmission.Status.PROVIDER_ERROR,
             ProviderSubmission.Status.ANSWERED],
        )
        self.assertEqual(submissions[2].provider, ProviderSubmission.Provider.JEV)
        self.assertEqual(submissions[2].fallback_from_id, submissions[1].pk)
        self.assertEqual(
            reconcile_run_provider_attempts(run.pk)["coverage_status"], "verified",
        )

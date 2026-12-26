"""Local MCP identity and bounded inspection API contracts."""

from django.db import connection
from django.test import TestCase
from django.urls import reverse

from world.codex import IntentionName
from world.models import (
    Run, RunCommand, V3ChoiceRequest, V3HousekeepingConsent,
    V3HousekeepingObligation, V3HousekeepingVisit, V3SleepEpisode, WorldEvent,
)
from world.v3.hotel import HotelSettings, HotelStart
from world.v3.persistence import create_run


class LocalMcpIdentityApiTests(TestCase):
    def test_identity_reports_the_bound_database_and_current_v3_schema(self):
        response = self.client.get(reverse("mcp-identity"))

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {
            "service": "survival-simulator",
            "database_name": connection.settings_dict["NAME"],
            "engine": "simpy",
            "schema": "current",
            "capabilities": {"v3_run_creation_idempotency": 1},
        })

    def test_identity_is_not_exposed_to_non_loopback_callers(self):
        response = self.client.get(reverse("mcp-identity"), REMOTE_ADDR="203.0.113.9")

        self.assertEqual(response.status_code, 404)


class BoundedRunListApiTests(TestCase):
    def setUp(self):
        self.first = create_run(
            HotelStart("mcp-list-one", 0, 1, 4, 1),
            HotelSettings(seed=88031),
        )
        self.second = create_run(
            HotelStart("mcp-list-two", 0, 1, 4, 1),
            HotelSettings(seed=88032),
        )

    def test_run_list_filters_versions_and_pages_by_stable_run_id(self):
        page = self.client.get(reverse("runs:list"), {
            "limit": 1,
            "execution_version": "v3",
            "status": Run.Status.READY,
        })

        self.assertEqual(page.status_code, 200)
        body = page.json()
        self.assertEqual([item["id"] for item in body["runs"]], [self.second.pk])
        self.assertTrue(body["has_older"])
        self.assertEqual(body["next_before_id"], self.second.pk)
        self.assertEqual(body["runs"][0]["execution_version"], "v3")
        self.assertEqual(body["runs"][0]["revision"], self.second.revision)

        older = self.client.get(reverse("runs:list"), {
            "limit": 1,
            "execution_version": "v3",
            "status": Run.Status.READY,
            "before_id": body["next_before_id"],
        }).json()
        self.assertEqual([item["id"] for item in older["runs"]], [self.first.pk])
        self.assertFalse(older["has_older"])
        self.assertIsNone(older["next_before_id"])

    def test_run_list_rejects_oversized_and_unrecognized_filters(self):
        oversized = self.client.get(reverse("runs:list"), {"limit": 51})
        unknown = self.client.get(reverse("runs:list"), {"owner": "v3"})

        self.assertEqual(oversized.status_code, 400)
        self.assertEqual(oversized.json()["error"], "invalid_request")
        self.assertEqual(unknown.status_code, 400)
        self.assertEqual(unknown.json()["error"], "invalid_request")

    def test_run_summary_is_bounded_and_omits_full_map_and_event_payloads(self):
        response = self.client.get(reverse("runs:mcp-summary", args=[self.second.pk]))

        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body["id"], self.second.pk)
        self.assertEqual(body["execution_version"], "v3")
        self.assertEqual(body["counts"]["people"], 8)
        self.assertLessEqual(len(body["people_preview"]), 20)
        self.assertLessEqual(len(body["recent_events"]), 5)
        self.assertNotIn("locations", body)
        self.assertNotIn("events", body)

    def test_run_summary_omits_private_housekeeping_permission_responses(self):
        guest = self.second.people.get(role="guest")
        guest.intention = IntentionName.HANDLE_ROOM_VISIT.value
        guest.save(update_fields=["intention"])
        public_event_count = self.second.events.count()
        latest_sequence = self.second.events.order_by("-sequence").values_list(
            "sequence", flat=True,
        ).first() or 0
        WorldEvent.objects.create(
            run=self.second, person=guest, sequence=latest_sequence + 1,
            simulation_time=self.second.simulation_time,
            kind="v3.housekeeping.entry_permission_responded", actors=[guest.code],
            payload={"response": "ask_to_leave"},
        )
        WorldEvent.objects.create(
            run=self.second, person=guest, sequence=latest_sequence + 2,
            simulation_time=self.second.simulation_time, kind="v3.intention.selected",
            actors=[guest.code], payload={"intention_code": "handle_room_visit",
                                         "feasible_action_ids": ["housekeeping-allow:1"]},
        )
        WorldEvent.objects.create(
            run=self.second, person=guest, sequence=latest_sequence + 3,
            simulation_time=self.second.simulation_time, kind="v3.intention.completed",
            actors=[guest.code], payload={"intention_code": "handle_room_visit",
                                         "reason": "room_visit_handled"},
        )
        WorldEvent.objects.create(
            run=self.second, sequence=latest_sequence + 4,
            simulation_time=self.second.simulation_time,
            kind="v3.housekeeping.dnd_exit_requested",
            payload={"visit_id": 1, "exit_due_at": self.second.simulation_time + 10},
        )

        response = self.client.get(reverse("runs:mcp-summary", args=[self.second.pk]))

        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertNotIn(guest.code, str(body["recent_events"]))
        self.assertNotIn("entry_permission_responded", str(body["recent_events"]))
        self.assertNotIn("dnd_exit", str(body["recent_events"]))
        self.assertIn("v3.housekeeping.exit_requested", str(body["recent_events"]))
        self.assertNotIn("handle_room_visit", str(body["recent_events"]))
        self.assertIsNone(next(person for person in body["people_preview"]
                               if person["code"] == guest.code)["intention"])
        self.assertEqual(body["counts"]["events"], public_event_count + 1)

    def test_run_summary_is_local_only(self):
        response = self.client.get(
            reverse("runs:mcp-summary", args=[self.second.pk]),
            REMOTE_ADDR="203.0.113.9",
        )

        self.assertEqual(response.status_code, 404)

    def test_person_projection_lists_only_its_frozen_current_decision_options(self):
        person = self.second.people.get(code="guest-001")
        V3ChoiceRequest.objects.create(
            run=self.second,
            person=person,
            source_revision=self.second.revision,
            packet={"options": [
                {"id": "meal:standard", "kind": "restaurant_meal_choice",
                 "label": "Go to the restaurant", "reason": "Hunger is due."},
            ]},
        )

        response = self.client.get(reverse("people:detail", args=[self.second.pk, person.code]))

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["available_decisions"], [{
            "id": "meal:standard",
            "kind": "restaurant_meal_choice",
            "label": "Go to the restaurant",
            "reason": "Hunger is due.",
        }])
        summary = self.client.get(reverse("people:mcp-summary", args=[self.second.pk, person.code]))
        self.assertEqual(summary.status_code, 200)
        self.assertEqual(summary.json()["available_decisions"][0]["id"], "meal:standard")
        self.assertEqual(summary.json()["run_id"], self.second.pk)
        self.assertEqual(summary.json()["revision"], self.second.revision)
        self.assertTrue(summary.json()["run_choice_boundary_available"])
        self.assertLessEqual(len(summary.json()["activities"]), 10)
        self.assertNotIn("known_evidence", summary.json())

    def test_person_summary_projects_active_sleep_episode(self):
        person = self.second.people.get(code="guest-001")
        choice = V3ChoiceRequest.objects.create(
            run=self.second, person=person, source_revision=self.second.revision,
            packet={"options": []},
        )
        episode = V3SleepEpisode.objects.create(
            run=self.second, person=person, active_person=person, choice=choice,
            kind=V3SleepEpisode.Kind.NATURAL, status=V3SleepEpisode.Status.SLEEPING,
            selected_at=100, sleep_started_at=100, wake_due_at=20_000,
            initial_fatigue="0.8", recovery_seconds=19_900,
        )

        response = self.client.get(reverse("people:mcp-summary", args=[self.second.pk, person.code]))

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["active_sleep"], {
            "kind": episode.kind, "status": episode.status, "selected_at": 100,
            "wake_due_at": 20_000, "wake_at": None, "wake_reason": "",
        })

    def test_person_summary_exposes_only_the_persons_pending_room_visit(self):
        guest = self.second.people.get(code="guest-001")
        housekeeper = self.second.people.get(role="staff", job_code="housekeeper")
        obligation = V3HousekeepingObligation.objects.create(
            run=self.second, room=guest.location, due_at=200,
            status=V3HousekeepingObligation.Status.CLAIMED, owner=housekeeper,
            claimed_at=100,
        )
        visit = V3HousekeepingVisit.objects.create(
            run=self.second, obligation=obligation, housekeeper=housekeeper,
            route=[], started_at=100, arrived_at=120, access_deadline_at=180,
            status=V3HousekeepingVisit.Status.ACCESS_PENDING,
        )
        V3HousekeepingConsent.objects.create(visit=visit, occupant=guest)

        response = self.client.get(reverse("people:mcp-summary", args=[self.second.pk, guest.code]))

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["room_visit"], {
            "id": str(visit.pk),
            "visit_id": visit.pk,
            "person_id": guest.pk,
            "role": "occupant",
            "room_id": guest.location.code,
            "room": guest.location.name,
            "status": V3HousekeepingVisit.Status.ACCESS_PENDING,
            "response": V3HousekeepingConsent.Status.PENDING,
            "requested_at": 120,
            "deadline_at": 180,
            "requester_name": housekeeper.name,
        })

        other_person = self.second.people.exclude(pk=guest.pk).first()
        other_summary = self.client.get(
            reverse("people:mcp-summary", args=[self.second.pk, other_person.code]),
        )
        self.assertIsNone(other_summary.json().get("room_visit"))

        consent = V3HousekeepingConsent.objects.get(visit=visit, occupant=guest)
        consent.status = V3HousekeepingConsent.Status.IGNORED
        consent.save(update_fields=["status"])
        ignored_summary = self.client.get(
            reverse("people:mcp-summary", args=[self.second.pk, guest.code]),
        )
        self.assertEqual(ignored_summary.json()["room_visit"]["response"], "ignored")

    def test_person_summary_is_local_only(self):
        response = self.client.get(
            reverse("people:mcp-summary", args=[self.second.pk, "guest-001"]),
            REMOTE_ADDR="203.0.113.9",
        )

        self.assertEqual(response.status_code, 404)


class RunCommandLookupByKeyTests(TestCase):
    def test_v3_creation_reconciliation_checks_payload_and_is_loopback_only(self):
        payload = {
            "start": {"code": "first_hotel", "start_time": 64_800,
                      "guest_count": 1, "cook_count": 4, "housekeeper_count": 1},
            "settings": {"seed": 88032},
        }
        created = self.client.post(
            reverse("runs:create-v3"), data=payload, content_type="application/json",
            HTTP_IDEMPOTENCY_KEY="mcp-create-lookup",
        )

        reconciled = self.client.post(
            reverse("runs:v3-by-idempotency-key"), data=payload,
            content_type="application/json", HTTP_IDEMPOTENCY_KEY="mcp-create-lookup",
        )
        changed_payload = {
            **payload, "settings": {**payload["settings"], "seed": 88033},
        }
        conflict = self.client.post(
            reverse("runs:v3-by-idempotency-key"), data=changed_payload,
            content_type="application/json", HTTP_IDEMPOTENCY_KEY="mcp-create-lookup",
        )
        hidden_reconcile = self.client.post(
            reverse("runs:v3-by-idempotency-key"), data=payload,
            content_type="application/json", HTTP_IDEMPOTENCY_KEY="mcp-create-lookup",
            REMOTE_ADDR="203.0.113.9",
        )

        self.assertEqual(created.status_code, 201, created.json())
        self.assertEqual(reconciled.status_code, 200, reconciled.json())
        self.assertTrue(reconciled.json()["idempotent_replay"])
        self.assertEqual(reconciled.json()["id"], created.json()["id"])
        self.assertEqual(conflict.status_code, 409, conflict.json())
        self.assertEqual(conflict.json()["error"], "idempotency_key_conflict")
        self.assertEqual(hidden_reconcile.status_code, 404)

    def test_command_status_can_be_reconciled_by_idempotency_key(self):
        run = create_run(
            HotelStart("mcp-command-lookup", 0, 1, 4, 1),
            HotelSettings(seed=88033),
        )
        command = RunCommand.objects.create(
            run=run,
            sequence=1,
            idempotency_key="mcp-ambiguous-submit",
            kind=RunCommand.Kind.ADVANCE,
            payload={},
            payload_hash="0" * 64,
            status=RunCommand.Status.QUEUED,
        )

        response = self.client.get(
            reverse("runs:command-by-key", args=[run.pk]),
            {"idempotency_key": "mcp-ambiguous-submit"},
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {
            "command_id": str(command.command_id),
            "kind": RunCommand.Kind.ADVANCE,
            "status": "queued",
            "result": None,
            "error_code": None,
        })

    def test_command_lookup_by_idempotency_key_is_local_only(self):
        run = create_run(
            HotelStart("mcp-command-local-only", 0, 1, 4, 1),
            HotelSettings(seed=88034),
        )
        RunCommand.objects.create(
            run=run,
            sequence=1,
            idempotency_key="local-only-key",
            kind=RunCommand.Kind.ADVANCE,
            payload={},
            payload_hash="1" * 64,
        )
        response = self.client.get(
            reverse("runs:command-by-key", args=[run.pk]),
            {"idempotency_key": "local-only-key"},
            REMOTE_ADDR="203.0.113.9",
        )

        self.assertEqual(response.status_code, 404)

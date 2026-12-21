from django.apps import apps
from django.db.models import Max
from django.test import TestCase
from unittest.mock import patch

from world.codex import (ActivityKindName, ActivityName, ActivityStageName,
                         NoticeEventName, NOTICE_BOARD_ID)
from world.engine import advance_to_next_boundary
from world.knowledge import EvidencePredicate
from world.models import Activity, DecisionRequest, Evidence, Person, Run, WorldEvent
from world.scenario import create_storm_hotel_run
from world.services import advance_run, _record_notice_exposure_candidates


class NoticeExposureCandidateBoundaryTests(TestCase):
    def _arrival_fixture(self, seed):
        run = create_storm_hotel_run(person_count=20, seed=seed, provider="scripted")
        guest = run.people.filter(role=Person.Role.GUEST).order_by("code").first()
        reception = run.locations.get(code="reception")
        reception.activities = [ActivityName.READ.value]
        reception.capacities = {ActivityName.READ.value: 4}
        reception.save(update_fields=["activities", "capacities"])
        lobby = run.locations.get(code="lobby")
        guest.location = lobby
        guest.hunger = 0.95
        guest.save(update_fields=["location", "hunger"])
        run.status = Run.Status.RUNNING
        run.save(update_fields=["status"])
        activity = Activity.objects.create(
            run=run, person=guest, kind=ActivityKindName.PERSONAL_ACTIVITY.value,
            activity_code=ActivityName.READ.value, status=Activity.Status.RUNNING,
            origin=lobby, target=reception,
            route=[{"from": lobby.code, "to": reception.code, "seconds": 1}],
            route_index=0, stage=ActivityStageName.TRAVEL.value,
            created_sequence=999, started_at=run.simulation_time,
            due_at=run.simulation_time + 1, duration_seconds=1, remaining_seconds=1,
            open_token=f"notice-candidate-arrival-{seed}",
        )
        return run, guest, reception, activity

    def test_later_reception_arrival_records_one_candidate_for_preexisting_notice(self):
        run, guest, reception, activity = self._arrival_fixture(2026121403)
        older_notice = WorldEvent.objects.create(
            run=run,
            sequence=run.events.aggregate(value=Max("sequence"))["value"] + 1,
            simulation_time=run.simulation_time,
            kind=NoticeEventName.POSTED.value,
            actors=[],
            location=reception,
            payload={"board_id": NOTICE_BOARD_ID, "audience": "guests", "text": "An older board notice."},
        )
        posted_notice = WorldEvent.objects.create(
            run=run,
            sequence=older_notice.sequence + 1,
            simulation_time=run.simulation_time,
            kind=NoticeEventName.POSTED.value,
            actors=[],
            location=reception,
            payload={"board_id": NOTICE_BOARD_ID, "audience": "guests", "text": "The latest board notice."},
        )
        WorldEvent.objects.create(
            run=run,
            sequence=posted_notice.sequence + 1,
            simulation_time=run.simulation_time,
            kind=NoticeEventName.POSTED.value,
            actors=[],
            location=reception,
            payload={"board_id": NOTICE_BOARD_ID, "audience": "staff", "text": "A newer staff notice."},
        )
        advance_run(run)

        arrival = run.events.get(kind="person_arrived", payload__activity_id=activity.pk,
                                 location=reception, sequence__gt=posted_notice.sequence)
        self.assertIn(guest.code, arrival.actors)
        candidate_model = apps.get_model("world", "NoticeExposureCandidate")
        candidates = candidate_model.objects.filter(run=run, recipient=guest)
        self.assertEqual(candidates.count(), 1)
        candidate = candidates.get()
        self.assertEqual(candidate.board_id, NOTICE_BOARD_ID)
        self.assertEqual(candidate.posted_notice_event_id, posted_notice.pk)
        self.assertEqual(candidate.arrival_event_id, arrival.pk)
        self.assertEqual(candidate.candidate_at, arrival.simulation_time)
        self.assertFalse(Evidence.objects.filter(run=run, event=arrival, owner=guest).exists())
        self.assertFalse(DecisionRequest.objects.filter(boundary__run=run, person=guest).exists())
        self.assertFalse(candidate_model.objects.filter(run=run, recipient__role=Person.Role.STAFF).exists())
        _record_notice_exposure_candidates(
            run, posted_notice.sequence, {NOTICE_BOARD_ID: posted_notice}, [arrival],
            {guest.code: guest}, {NOTICE_BOARD_ID: reception},
        )
        self.assertEqual(candidates.count(), 1)

    def test_post_persisted_during_same_advance_is_not_a_candidate_source(self):
        run, guest, reception, activity = self._arrival_fixture(2026121404)
        original_advance = advance_to_next_boundary

        def advance_then_post(snapshot, **kwargs):
            result = original_advance(snapshot, **kwargs)
            WorldEvent.objects.create(
                run=run,
                sequence=run.events.aggregate(value=Max("sequence"))["value"] + 1,
                simulation_time=result["simulation_time"],
                kind=NoticeEventName.POSTED.value,
                actors=[], location=reception,
                payload={"board_id": NOTICE_BOARD_ID, "audience": "guests",
                         "text": "Posted during this advance."},
            )
            return result

        with patch("world.services.advance_to_next_boundary", side_effect=advance_then_post):
            advance_run(run)

        arrival = run.events.get(kind="person_arrived", payload__activity_id=activity.pk,
                                 location=reception)
        self.assertIn(guest.code, arrival.actors)
        candidate_model = apps.get_model("world", "NoticeExposureCandidate")
        self.assertFalse(candidate_model.objects.filter(run=run, recipient=guest).exists())

    def test_candidate_only_arrival_does_not_wake_an_unrelated_guest(self):
        run = create_storm_hotel_run(person_count=20, seed=2026121408, provider="scripted")
        guest, other = list(run.people.filter(role=Person.Role.GUEST).order_by("code")[:2])
        reception = run.locations.get(code="reception")
        lobby = run.locations.get(code="lobby")
        guest.location = lobby
        guest.hunger = 0.95
        guest.save(update_fields=["location", "hunger"])
        other.location = lobby
        other.save(update_fields=["location"])
        run.status = Run.Status.RUNNING
        run.save(update_fields=["status"])
        WorldEvent.objects.create(
            run=run, sequence=run.events.aggregate(value=Max("sequence"))["value"] + 1,
            simulation_time=run.simulation_time, kind=NoticeEventName.POSTED.value,
            actors=[], location=reception,
            payload={"board_id": NOTICE_BOARD_ID, "audience": "guests", "text": "Existing notice."},
        )
        Activity.objects.create(
            run=run, person=other, kind=ActivityKindName.PERSONAL_ACTIVITY.value,
            activity_code=ActivityName.READ.value, status=Activity.Status.RUNNING,
            origin=lobby, target=lobby, route=[], route_index=0,
            stage=ActivityStageName.SERVICE.value, created_sequence=1000,
            started_at=run.simulation_time, due_at=run.simulation_time + 1,
            duration_seconds=1, remaining_seconds=1, open_token="other-guest-progress",
        )
        original_advance = advance_to_next_boundary

        def advance_with_arrival(snapshot, **kwargs):
            result = original_advance(snapshot, **kwargs)
            next(person for person in result["people"] if person["id"] == guest.code)["location_id"] = reception.code
            result["events"].append({
                "kind": "person_arrived", "time": result["simulation_time"],
                "person_id": guest.code, "location_id": reception.code,
            })
            result.setdefault("_physical_exposure_recipients_by_event_index", []).append({
                "event_index": len(result["events"]) - 1,
                "recipient_codes": [],
            })
            return result

        with patch("world.services.advance_to_next_boundary", side_effect=advance_with_arrival):
            advance_run(run)

        arrival = run.events.filter(kind="person_arrived", location=reception).order_by("-sequence").first()
        self.assertIn(guest.code, arrival.actors)
        candidate_model = apps.get_model("world", "NoticeExposureCandidate")
        self.assertTrue(candidate_model.objects.filter(run=run, recipient=guest).exists())
        self.assertFalse(DecisionRequest.objects.filter(boundary__run=run, person=guest).exists())
        self.assertFalse(candidate_model.objects.filter(run=run, recipient=other).exists())
        self.assertFalse(Evidence.objects.filter(
            run=run, owner=other, predicate=EvidencePredicate.NOTICE_OBSERVATION.value,
        ).exists())
        other_decisions = DecisionRequest.objects.filter(boundary__run=run, person=other)
        self.assertFalse(any(
            option.get("kind") == "notice_read"
            for decision in other_decisions
            for option in decision.packet.get("options", [])
        ))

    def test_staff_arrival_and_wrong_board_or_audience_do_not_create_candidates(self):
        run, guest, reception, _activity = self._arrival_fixture(2026121405)
        staff = run.people.filter(role=Person.Role.STAFF).order_by("code").first()
        base_sequence = run.events.aggregate(value=Max("sequence"))["value"]
        valid_notice = WorldEvent.objects.create(
            run=run, sequence=base_sequence + 1, simulation_time=run.simulation_time,
            kind=NoticeEventName.POSTED.value, actors=[], location=reception,
            payload={"board_id": NOTICE_BOARD_ID, "audience": "guests", "text": "Guest notice."},
        )
        guest_arrival = WorldEvent.objects.create(
            run=run, sequence=base_sequence + 2, simulation_time=run.simulation_time + 1,
            kind="person_arrived", actors=[guest.code], location=reception, payload={},
        )
        staff_arrival = WorldEvent.objects.create(
            run=run, sequence=base_sequence + 3, simulation_time=run.simulation_time + 1,
            kind="person_arrived", actors=[staff.code], location=reception, payload={},
        )
        wrong_board = WorldEvent.objects.create(
            run=run, sequence=base_sequence + 4, simulation_time=run.simulation_time,
            kind=NoticeEventName.POSTED.value, actors=[], location=reception,
            payload={"board_id": "other-board", "audience": "guests", "text": "Wrong board."},
        )
        wrong_audience = WorldEvent.objects.create(
            run=run, sequence=base_sequence + 5, simulation_time=run.simulation_time,
            kind=NoticeEventName.POSTED.value, actors=[], location=reception,
            payload={"board_id": NOTICE_BOARD_ID, "audience": "staff", "text": "Staff only."},
        )

        _record_notice_exposure_candidates(
            run, base_sequence + 5, {NOTICE_BOARD_ID: valid_notice},
            [guest_arrival, staff_arrival], {guest.code: guest, staff.code: staff},
            {NOTICE_BOARD_ID: reception},
        )
        candidate_model = apps.get_model("world", "NoticeExposureCandidate")
        self.assertEqual(candidate_model.objects.filter(run=run, recipient=guest).count(), 1)
        self.assertFalse(candidate_model.objects.filter(run=run, recipient=staff).exists())

        _record_notice_exposure_candidates(
            run, base_sequence + 5, {NOTICE_BOARD_ID: wrong_board},
            [guest_arrival], {guest.code: guest}, {NOTICE_BOARD_ID: reception},
        )
        _record_notice_exposure_candidates(
            run, base_sequence + 5, {NOTICE_BOARD_ID: wrong_audience},
            [guest_arrival], {guest.code: guest}, {NOTICE_BOARD_ID: reception},
        )
        self.assertEqual(candidate_model.objects.filter(run=run, recipient=guest).count(), 1)

    def test_cross_run_notice_and_notice_after_arrival_are_rejected(self):
        run, guest, reception, _activity = self._arrival_fixture(2026121406)
        other_run = create_storm_hotel_run(person_count=20, seed=2026121407, provider="scripted")
        other_reception = other_run.locations.get(code="reception")
        foreign_notice = WorldEvent.objects.create(
            run=other_run,
            sequence=other_run.events.aggregate(value=Max("sequence"))["value"] + 1,
            simulation_time=other_run.simulation_time,
            kind=NoticeEventName.POSTED.value, actors=[], location=other_reception,
            payload={"board_id": NOTICE_BOARD_ID, "audience": "guests", "text": "Foreign."},
        )
        arrival = WorldEvent.objects.create(
            run=run, sequence=run.events.aggregate(value=Max("sequence"))["value"] + 1,
            simulation_time=run.simulation_time + 1, kind="person_arrived",
            actors=[guest.code], location=reception, payload={},
        )
        later_notice = WorldEvent.objects.create(
            run=run, sequence=arrival.sequence + 1, simulation_time=run.simulation_time,
            kind=NoticeEventName.POSTED.value, actors=[], location=reception,
            payload={"board_id": NOTICE_BOARD_ID, "audience": "guests", "text": "Too late."},
        )
        board_locations = {NOTICE_BOARD_ID: reception}
        people = {guest.code: guest}

        _record_notice_exposure_candidates(
            run, arrival.sequence, {NOTICE_BOARD_ID: foreign_notice}, [arrival], people, board_locations,
        )
        _record_notice_exposure_candidates(
            run, later_notice.sequence, {NOTICE_BOARD_ID: later_notice}, [arrival], people, board_locations,
        )

        candidate_model = apps.get_model("world", "NoticeExposureCandidate")
        self.assertFalse(candidate_model.objects.filter(run=run, recipient=guest).exists())

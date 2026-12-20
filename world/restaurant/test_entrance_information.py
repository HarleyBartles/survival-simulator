from django.db.models import Max
from django.test import TestCase
from unittest.mock import patch

from world.codex import (
    ActivityName, ChoiceAnswer, DecisionEventName, IntentionName, NoticeEventName,
    ScenarioEventName,
)
from world.decision import DecisionError
from world.knowledge import EvidencePredicate
from world.models import (
    Activity, Boundary, Connection, DecisionRequest, Evidence, Person, Run, WorldEvent,
)
from world.scenario import (
    INJECTED_LOCKED_RESTAURANT_ENTRANCE_SCENARIO, create_storm_hotel_run,
)
from world.scenario_contract import INJECTED_RESTAURANT_ENTRANCE_SECURED_AT
from world.services import OPEN_ACTIVITY_STATUSES, _apply_boundary, freeze_decisions, resolve_decisions


class RestaurantEntranceInformationTests(TestCase):
    def test_explicit_sign_read_is_owner_scoped_and_does_not_start_the_trip(self):
        run = create_storm_hotel_run(
            person_count=12, seed=20261217, provider="scripted",
            scenario=INJECTED_LOCKED_RESTAURANT_ENTRANCE_SCENARIO,
        )
        owner = run.people.filter(role=Person.Role.GUEST).order_by("code").first()
        approach = run.locations.get(code="corridor-f0")
        restaurant = run.locations.get(code="restaurant")
        run.simulation_time = INJECTED_RESTAURANT_ENTRANCE_SECURED_AT + 1
        run.status = Run.Status.RUNNING
        run.save(update_fields=["simulation_time", "status"])
        owner.location = approach
        owner.hunger = 0.8
        owner.intention = IntentionName.HANDLE_NOTICE.value
        owner.known_location_codes = sorted(set(owner.known_location_codes) | {approach.code,
                                                                                restaurant.code})
        owner.save(update_fields=["location", "hunger", "intention", "known_location_codes"])
        for edge in (run.connections.get(origin=approach, destination=restaurant),
                     run.connections.get(origin=restaurant, destination=approach)):
            edge.is_locked = True
            edge.save(update_fields=["is_locked"])
        source_sequence = (run.events.aggregate(value=Max("sequence"))["value"] or 0) + 1
        source = WorldEvent.objects.create(
            run=run, sequence=source_sequence,
            simulation_time=INJECTED_RESTAURANT_ENTRANCE_SECURED_AT,
            kind=ScenarioEventName.RESTAURANT_ENTRANCE_SECURED.value,
            location=restaurant, payload={
                "source": "scenario_injection",
                "event_key": "scenario:restaurant-entrance:secured:test",
                "door_id": "restaurant-entrance:corridor-f0:restaurant",
            },
        )
        sign = WorldEvent.objects.create(
            run=run, sequence=source_sequence + 1,
            simulation_time=INJECTED_RESTAURANT_ENTRANCE_SECURED_AT,
            kind=NoticeEventName.RESTAURANT_ENTRANCE_SIGN_POSTED.value,
            location=approach, causal_event_sequence=source.sequence,
            payload={"board_id": "restaurant-public-entrance-board", "audience": "public",
                     "sign_id": "restaurant-entrance-sign", "sign_version": 1,
                     "door_state": "closed", "text": "Restaurant entrance closed"},
        )
        boundary = freeze_decisions(run, person_codes=[owner.code])
        self.assertIsNotNone(boundary)
        packet = boundary.decisions.get(person=owner).packet
        sign_read = next(option for option in packet["options"]
                         if option["kind"] == "restaurant_entrance_sign_read")
        self.assertFalse(any(option.get("activity_code") == ActivityName.EAT.value
                             and option.get("target_location_id") == restaurant.code
                             for option in packet["options"]))

        class ReadingProvider:
            name = "scripted"

            def choose(self, frozen_packet):
                option = next(option for option in frozen_packet.options
                              if option.kind == "restaurant_entrance_sign_read")
                return ChoiceAnswer(request_id=frozen_packet.request_id, option_id=option.id,
                                    provider=self.name), {"selected_option": option.id}

        with patch("world.services.provider_for", return_value=ReadingProvider()):
            outcome = resolve_decisions(run)

        self.assertTrue(outcome["applied"])
        read = run.events.get(
            kind=NoticeEventName.RESTAURANT_ENTRANCE_SIGN_READ.value,
            person=owner,
            causal_event_sequence=sign.sequence,
        )
        evidence = Evidence.objects.get(
            run=run, owner=owner, event=read,
            predicate=EvidencePredicate.RESTAURANT_ENTRANCE_SIGN_READ.value,
        )
        next_boundary = Boundary.objects.filter(run=run).order_by("-sequence").first()
        next_packet = next_boundary.decisions.get(person=owner).packet
        owner.refresh_from_db()
        self.assertEqual(sign_read["sign_event_sequence"], sign.sequence)
        self.assertEqual(read.payload["door_state"], "closed")
        self.assertEqual(read.payload["text"], "Restaurant entrance closed")
        self.assertEqual(evidence.value["sign_event_sequence"], sign.sequence)
        self.assertEqual(owner.location, approach)
        self.assertEqual(owner.intention, "")
        self.assertFalse(owner.activities.filter(status__in=OPEN_ACTIVITY_STATUSES).exists())
        self.assertFalse(run.events.filter(
            kind=DecisionEventName.INTENTION_ABANDONED.value,
            payload__intention_code=IntentionName.HANDLE_NOTICE.value,
        ).exists())
        self.assertFalse(any(option["kind"] == "restaurant_entrance_sign_read"
                             for option in next_packet["options"]))
        self.assertTrue(any(option["kind"] == "intention"
                            and option["intention_code"] == IntentionName.OBTAIN_FOOD.value
                            for option in next_packet["options"]))
        self.assertFalse(any(option["kind"] == "intention"
                             and option["intention_code"] == IntentionName.HANDLE_NOTICE.value
                             for option in next_packet["options"]))
        self.assertFalse(any(option.get("activity_code") == ActivityName.EAT.value
                             and option.get("target_location_id") == restaurant.code
                             for option in next_packet["options"]))
        self.assertEqual(run.events.filter(
            kind=NoticeEventName.RESTAURANT_ENTRANCE_SIGN_READ.value,
        ).count(), 1)


    def test_frozen_read_is_rejected_after_the_public_sign_changes(self):
        run = create_storm_hotel_run(
            person_count=12, seed=20261218, provider="scripted",
            scenario=INJECTED_LOCKED_RESTAURANT_ENTRANCE_SCENARIO,
        )
        owner = run.people.filter(role=Person.Role.GUEST).order_by("code").first()
        approach = run.locations.get(code="corridor-f0")
        restaurant = run.locations.get(code="restaurant")
        run.simulation_time = INJECTED_RESTAURANT_ENTRANCE_SECURED_AT + 1
        run.status = run.Status.RUNNING
        run.save(update_fields=["simulation_time", "status"])
        owner.location = approach
        owner.hunger = 0.8
        owner.intention = IntentionName.HANDLE_NOTICE.value
        owner.known_location_codes = sorted(set(owner.known_location_codes) | {
            approach.code, restaurant.code,
        })
        owner.save(update_fields=["location", "hunger", "intention", "known_location_codes"])
        for edge in (
            run.connections.get(origin=approach, destination=restaurant),
            run.connections.get(origin=restaurant, destination=approach),
        ):
            edge.is_locked = True
            edge.save(update_fields=["is_locked"])

        sequence = (run.events.aggregate(value=Max("sequence"))["value"] or 0) + 1
        source = WorldEvent.objects.create(
            run=run, sequence=sequence,
            simulation_time=run.simulation_time,
            kind=ScenarioEventName.RESTAURANT_ENTRANCE_SECURED.value,
            location=restaurant,
            payload={
                "source": "test",
                "event_key": "test:restaurant-entrance:secured",
                "door_id": "restaurant-entrance:corridor-f0:restaurant",
            },
        )
        sign = WorldEvent.objects.create(
            run=run, sequence=sequence + 1,
            simulation_time=run.simulation_time,
            kind=NoticeEventName.RESTAURANT_ENTRANCE_SIGN_POSTED.value,
            location=approach, causal_event_sequence=source.sequence,
            payload={
                "board_id": "restaurant-public-entrance-board",
                "audience": "public",
                "sign_id": "restaurant-entrance-sign",
                "sign_version": 1,
                "door_state": "closed",
                "text": "Restaurant entrance closed",
            },
        )
        boundary = freeze_decisions(run, person_codes=[owner.code])
        decision = boundary.decisions.get(person=owner)
        selected = next(
            option for option in decision.packet["options"]
            if option["kind"] == "restaurant_entrance_sign_read"
        )
        decision.answer = {"option_id": selected["id"], "provider": "scripted"}
        decision.status = DecisionRequest.Status.ANSWERED
        decision.save(update_fields=["answer", "status"])

        reopened = WorldEvent.objects.create(
            run=run, sequence=sequence + 2,
            simulation_time=run.simulation_time,
            kind=ScenarioEventName.RESTAURANT_ENTRANCE_REOPENED.value,
            location=restaurant,
            payload={
                "source": "test",
                "event_key": "test:restaurant-entrance:reopened",
                "door_id": "restaurant-entrance:corridor-f0:restaurant",
            },
        )
        WorldEvent.objects.create(
            run=run, sequence=sequence + 3,
            simulation_time=run.simulation_time,
            kind=NoticeEventName.RESTAURANT_ENTRANCE_SIGN_UPDATED.value,
            location=approach, causal_event_sequence=reopened.sequence,
            payload={
                "board_id": "restaurant-public-entrance-board",
                "audience": "public",
                "sign_id": "restaurant-entrance-sign",
                "sign_version": 2,
                "door_state": "open",
                "text": "Restaurant entrance open",
            },
        )
        event_count = run.events.count()
        revision = run.revision

        with self.assertRaises(DecisionError) as raised:
            _apply_boundary(boundary.pk)

        self.assertEqual(raised.exception.code, "stale_restaurant_sign_read")
        run.refresh_from_db()
        owner.refresh_from_db()
        boundary.refresh_from_db()
        self.assertEqual(run.events.count(), event_count)
        self.assertEqual(run.revision, revision)
        self.assertEqual(boundary.status, Boundary.Status.FROZEN)
        self.assertEqual(owner.intention, IntentionName.HANDLE_NOTICE.value)
        self.assertFalse(run.events.filter(
            kind=NoticeEventName.RESTAURANT_ENTRANCE_SIGN_READ.value,
            person=owner,
        ).exists())
        self.assertFalse(Evidence.objects.filter(
            run=run, owner=owner,
            predicate=EvidencePredicate.RESTAURANT_ENTRANCE_SIGN_READ.value,
        ).exists())

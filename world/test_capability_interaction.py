import copy
from decimal import Decimal
from unittest.mock import patch

from django.test import TestCase

from world.codex import (ActivityEventName, ActivityKindName, ActivityName,
                         ActivityStageName, DecisionEventName, DecisionOption, IntentionChoiceOption,
                         DecisionPacket, IntentionName)
from world.decision import DecisionError
from world.models import Activity, Boundary, DecisionRequest, Evidence, Person, WorldEvent
from world.rules import DOMAIN_CATALOG
from world.services import (_adjacency, _apply_boundary, advance_run, create_run,
                            freeze_decisions, resolve_decisions, route_between)
from world.test_runtime_fixtures import (advance_run_with_owner,
                                         apply_boundary_with_owner,
                                         freeze_decisions_with_owner,
                                         resolve_decisions_with_owner)


class RegisteredLocalCapabilityInteractionTests(TestCase):
    def _freeze_local_drink(self, *, seed, remote_capability=False, open_activity=False,
                            initial_intention=IntentionName.GET_WATER.value,
                            pressure_deferrals=None):
        run = create_run(person_count=12, seed=seed, provider="scripted")
        previous = run.boundaries.order_by("-sequence").first()
        self.assertIsNotNone(previous)
        previous.status = Boundary.Status.STALE
        previous.save(update_fields=["status"])

        guest = run.people.filter(role=Person.Role.GUEST).order_by("code").first()
        lounge = run.locations.get(code="lounge")
        self.assertIn(ActivityName.DRINK_WATER.value, lounge.activities)
        guest.location = lounge
        guest.hunger = guest.fatigue = guest.recreation = guest.perceived_danger = 0
        guest.thirst = 0.8
        guest.intention = initial_intention
        guest.pressure_deferrals = pressure_deferrals or {}
        if remote_capability:
            remote = run.locations.get(code="restaurant")
            self.assertIsNotNone(route_between(_adjacency(run), lounge.code, remote.code))
            remote.activities = sorted(set(remote.activities) | {ActivityName.DRINK_WATER.value})
            remote.save(update_fields=["activities"])
            guest.known_location_codes = sorted(set(guest.known_location_codes) | {remote.code})
            Evidence.objects.filter(
                run=run, owner=guest, predicate="activity_outcome",
                value__target_location_code=remote.code,
            ).delete()
        guest.save(update_fields=["location", "hunger", "thirst", "fatigue", "recreation",
                                 "perceived_danger", "intention", "pressure_deferrals",
                                 "known_location_codes"])
        previous_activity = None
        if open_activity:
            previous_activity = Activity.objects.create(
                run=run, person=guest, kind=ActivityKindName.PERSONAL_ACTIVITY.value,
                activity_code=ActivityName.WATCH_TV.value, status=Activity.Status.RUNNING,
                origin=lounge, target=lounge, route=[], route_index=0,
                stage=ActivityStageName.SERVICE.value, created_sequence=500,
                started_at=run.simulation_time, due_at=run.simulation_time + 600,
                duration_seconds=600, remaining_seconds=137, open_token=guest.code,
            )
        run.revision += 1
        run.save(update_fields=["revision"])

        catalog = copy.deepcopy(DOMAIN_CATALOG)
        registered_provider = catalog.handlers["registered_drink_water_options"]
        provider_payloads = []

        def capture_provider(context, offerings):
            options = tuple(registered_provider(context, offerings))
            provider_payloads.extend(options)
            return options

        catalog.handlers["registered_drink_water_options"] = capture_provider
        compatibility_builder = __import__("world.services", fromlist=["build_options"]).build_options

        def without_legacy_drink(*args, **kwargs):
            return [option for option in compatibility_builder(*args, **kwargs)
                    if not isinstance(option, DecisionOption)
                    or option.activity_code != ActivityName.DRINK_WATER.value]

        with patch("world.services.build_options", side_effect=without_legacy_drink):
            boundary = freeze_decisions_with_owner(
                run, person_codes=[guest.code], domain_catalog=catalog,
                allow_open_activity_person_codes=([guest.code] if open_activity else ()),
            )

        self.assertIsNotNone(boundary)
        request = boundary.decisions.get(person=guest)
        packet = DecisionPacket.model_validate(request.packet)
        if initial_intention:
            options = [option for option in packet.options
                       if isinstance(option, DecisionOption)
                       and option.activity_code == ActivityName.DRINK_WATER.value]
            self.assertEqual(len(options), 1)
            self.assertEqual(options[0].id, "drink_water:lounge")
            self.assertEqual(packet.decision_envelope.active_intention,
                             IntentionName.GET_WATER.value)
        else:
            options = [option for option in packet.options
                       if isinstance(option, IntentionChoiceOption)
                       and option.intention_code == IntentionName.GET_WATER]
            self.assertEqual(len(options), 1)
            self.assertIn("drink_water:lounge", options[0].feasible_action_ids)
            self.assertIsNone(packet.decision_envelope.active_intention)
        self.assertEqual([option.id for option in provider_payloads], ["drink_water:lounge"])
        return run, guest, boundary, request, options[0], catalog, previous_activity

    def test_reachable_remote_capability_without_owner_evidence_stays_local_only(self):
        _run, guest, _boundary, request, _option, _catalog, _previous = self._freeze_local_drink(
            seed=202612163, remote_capability=True,
        )
        packet = DecisionPacket.model_validate(request.packet)

        local_drinks = [option for option in packet.options
                        if isinstance(option, DecisionOption)
                        and option.activity_code == ActivityName.DRINK_WATER.value]
        remote_travel = [option for option in packet.options
                         if isinstance(option, DecisionOption)
                         and option.kind == "travel_to_water"]
        self.assertEqual([option.id for option in local_drinks], ["drink_water:lounge"])
        self.assertEqual(remote_travel, [])
        self.assertFalse(Evidence.objects.filter(
            owner=guest, predicate="activity_outcome",
            value__target_location_code="restaurant",
        ).exists())

    def test_registered_provider_freezes_applies_and_completes_local_drink_once(self):
        run, guest, boundary, request, option, catalog, _previous = self._freeze_local_drink(
            seed=202612161,
        )

        result = resolve_decisions_with_owner(run, domain_catalog=catalog)

        self.assertTrue(result["applied"])
        request.refresh_from_db()
        boundary.refresh_from_db()
        self.assertEqual(boundary.status, Boundary.Status.APPLIED)
        self.assertEqual(request.answer["option_id"], option.id)
        activity = Activity.objects.get(person=guest, causal_decision=request)
        self.assertEqual(activity.activity_code, ActivityName.DRINK_WATER.value)
        self.assertEqual(activity.status, Activity.Status.RUNNING)
        guest.refresh_from_db()
        self.assertEqual(guest.thirst, Decimal("0.8"))
        self.assertEqual(WorldEvent.objects.filter(
            run=run, causal_decision=request, kind=DecisionEventName.APPLIED.value,
        ).count(), 1)

        with self.assertRaisesRegex(DecisionError, "already applied"):
            apply_boundary_with_owner(boundary.pk, domain_catalog=catalog)
        self.assertEqual(Activity.objects.filter(person=guest, causal_decision=request).count(), 1)
        self.assertEqual(WorldEvent.objects.filter(
            run=run, causal_decision=request, kind=DecisionEventName.APPLIED.value,
        ).count(), 1)

        advance_run_with_owner(run, domain_catalog=catalog)

        activity.refresh_from_db()
        guest.refresh_from_db()
        self.assertEqual(activity.status, Activity.Status.COMPLETE)
        self.assertLess(guest.thirst, 0.8)
        self.assertEqual(WorldEvent.objects.filter(
            run=run, causal_decision=request, kind=ActivityEventName.COMPLETED.value,
        ).count(), 1)

    def test_due_pressure_deferral_without_active_intention_reaches_registered_provider(self):
        run, guest, _boundary, request, option, _catalog, _previous = self._freeze_local_drink(
            seed=202612169,
            initial_intention="",
            pressure_deferrals={"thirst": {"review_at": None, "repeat_count": 1}},
        )

        self.assertEqual(option.intention_code, IntentionName.GET_WATER)
        self.assertIn("drink_water:lounge", option.feasible_action_ids)
        self.assertIsNone(request.packet["decision_envelope"]["active_intention"])
        guest.refresh_from_db()
        self.assertEqual(guest.intention, "")

    def test_changed_run_revision_rejects_frozen_local_action_without_side_effects(self):
        run, guest, boundary, request, _option, catalog, _previous = self._freeze_local_drink(
            seed=202612162,
        )
        frozen_revision = boundary.base_revision
        run.revision = frozen_revision + 1
        run.save(update_fields=["revision"])
        request.answer = {"option_id": "drink_water:lounge", "provider": "scripted"}
        request.status = DecisionRequest.Status.ANSWERED
        request.save(update_fields=["answer", "status"])

        self.assertEqual(
            apply_boundary_with_owner(boundary.pk, domain_catalog=catalog), -2,
        )

        boundary.refresh_from_db()
        guest.refresh_from_db()
        self.assertEqual(boundary.status, Boundary.Status.STALE)
        self.assertFalse(Activity.objects.filter(person=guest,
                                                  activity_code=ActivityName.DRINK_WATER.value).exists())
        self.assertFalse(WorldEvent.objects.filter(
            run=run, causal_decision=request, kind=DecisionEventName.APPLIED.value,
        ).exists())
        self.assertEqual(guest.thirst, Decimal("0.8"))

    def test_registered_local_drink_interrupts_only_owners_interruptible_activity(self):
        run, guest, _boundary, request, option, catalog, previous = self._freeze_local_drink(
            seed=202612164, open_activity=True,
        )
        self.assertIsNotNone(option.interrupts_activity)
        self.assertEqual(option.interrupts_activity.activity_id, str(previous.pk))

        result = resolve_decisions_with_owner(run, domain_catalog=catalog)

        self.assertTrue(result["applied"])
        previous.refresh_from_db()
        replacement = Activity.objects.get(person=guest, causal_decision=request)
        self.assertEqual(previous.status, Activity.Status.INTERRUPTED)
        self.assertEqual(previous.remaining_seconds, 137)
        self.assertEqual(replacement.activity_code, ActivityName.DRINK_WATER.value)
        self.assertEqual(replacement.person_id, guest.pk)

"""API contract for the profiler-only Stage 6 capacity-study setup."""

import json
from types import SimpleNamespace
from unittest.mock import patch

from django.test import TestCase
from django.db.models import Q
from django.test import SimpleTestCase
from django.urls import reverse

from world import scenario as scenario_module
from world.bootstrap import EVENT as BOOTSTRAP_EVENT
from world.codex import (ActivityName, MealServiceEventName, StaffDutyStateName, StaffJobName,
                         StaffScheduleName, staff_duty_context)
from world.decision import DecisionError
from world.models import Connection, Evidence, Location, Person, Run
from world.scenario_contract import (BOOTSTRAP_RULESET_ID,
                                     CAPACITY_STUDY_BOOTSTRAP_RULESET_ID, LIVE_START)
from world.services import _require_current_ruleset


def capacity_study_roster(*, cook_treatment=False, reception_treatment=False,
                          housekeeping_treatment=False):
    manager = "staff-manager"
    head_chef = "staff-head-chef"
    roster = [
        {"code": manager, "job_code": StaffJobName.HOTEL_MANAGER.value,
         "schedule_code": StaffScheduleName.DAY_MANAGER.value, "supervisor_code": None},
        {"code": "staff-reception-day", "job_code": StaffJobName.RECEPTIONIST.value,
         "schedule_code": StaffScheduleName.DAY_RECEPTIONIST.value, "supervisor_code": manager},
        {"code": "staff-reception-night", "job_code": StaffJobName.RECEPTIONIST.value,
         "schedule_code": StaffScheduleName.OVERNIGHT_RECEPTIONIST.value, "supervisor_code": manager},
        {"code": "staff-security-day", "job_code": StaffJobName.SECURITY_OFFICER.value,
         "schedule_code": StaffScheduleName.DAY_SECURITY.value, "supervisor_code": manager},
        {"code": "staff-security-night", "job_code": StaffJobName.SECURITY_OFFICER.value,
         "schedule_code": StaffScheduleName.OVERNIGHT_SECURITY.value, "supervisor_code": manager},
        {"code": "staff-housekeeper-day", "job_code": StaffJobName.HOUSEKEEPER.value,
         "schedule_code": StaffScheduleName.DAY_HOUSEKEEPER.value, "supervisor_code": manager},
        {"code": head_chef, "job_code": StaffJobName.HEAD_CHEF.value,
         "schedule_code": StaffScheduleName.DAY_HEAD_CHEF.value, "supervisor_code": manager},
        {"code": "staff-cook-day-early", "job_code": StaffJobName.COOK.value,
         "schedule_code": StaffScheduleName.DAY_COOK_EARLY.value, "supervisor_code": head_chef},
        {"code": "staff-cook-night-early", "job_code": StaffJobName.COOK.value,
         "schedule_code": StaffScheduleName.OVERNIGHT_COOK_EARLY.value,
         "supervisor_code": head_chef},
    ]
    if cook_treatment:
        roster.extend([
            {"code": "staff-cook-day-late", "job_code": StaffJobName.COOK.value,
             "schedule_code": StaffScheduleName.DAY_COOK_LATE.value,
             "supervisor_code": head_chef},
            {"code": "staff-cook-night-late", "job_code": StaffJobName.COOK.value,
             "schedule_code": StaffScheduleName.OVERNIGHT_COOK_LATE.value,
             "supervisor_code": head_chef},
        ])
    if reception_treatment:
        for code, schedule_code in (
            ("staff-reception-day-2", StaffScheduleName.DAY_RECEPTIONIST),
            ("staff-reception-night-2", StaffScheduleName.OVERNIGHT_RECEPTIONIST),
        ):
            roster.append({"code": code, "job_code": StaffJobName.RECEPTIONIST.value,
                           "schedule_code": schedule_code.value, "supervisor_code": manager})
    if housekeeping_treatment:
        roster.append({"code": "staff-housekeeper-day-2",
                       "job_code": StaffJobName.HOUSEKEEPER.value,
                       "schedule_code": StaffScheduleName.DAY_HOUSEKEEPER.value,
                       "supervisor_code": manager})
    return roster


class CapacityStudyRunApiTests(TestCase):
    def create_payload(self, guest_count, **overrides):
        payload = {
            "provider": "scripted",
            "scenario": "capacity_study",
            "guest_count": guest_count,
            "staff_roster": capacity_study_roster(),
            "schedule": {},
            "seed": 812340,
        }
        payload.update(overrides)
        return payload

    def test_independent_guest_points_and_typed_roster_persist_through_create_and_detail(self):
        for guest_count in (60, 80):
            with self.subTest(guest_count=guest_count):
                response = self.client.post(
                    reverse("runs:list"),
                    data=json.dumps(self.create_payload(guest_count)),
                    content_type="application/json",
                )
                self.assertEqual(response.status_code, 201, response.json())
                created = response.json()
                run = Run.objects.get(pk=created["id"])
                persisted_staff = list(run.people.filter(role=Person.Role.STAFF).values_list(
                    "code", "job_code", "staff_schedule_code", "supervisor__code",
                ))
                self.assertEqual(run.scenario, "capacity_study")
                self.assertEqual(run.guest_count, guest_count)
                self.assertEqual(run.people.filter(role=Person.Role.GUEST).count(), guest_count)
                self.assertEqual(run.people.count(), guest_count + len(capacity_study_roster()))
                self.assertEqual(
                    set(persisted_staff),
                    {(entry["code"], entry["job_code"], entry["schedule_code"],
                      entry["supervisor_code"])
                     for entry in capacity_study_roster()},
                )
                expected_counts = [
                    {"job_code": job_code, "schedule_code": schedule_code, "count": count}
                    for (job_code, schedule_code), count in sorted({
                        (entry["job_code"], entry["schedule_code"]): sum(
                            item["job_code"] == entry["job_code"]
                            and item["schedule_code"] == entry["schedule_code"]
                            for item in capacity_study_roster()
                        )
                        for entry in capacity_study_roster()
                    }.items())
                ]
                for body in (created, self.client.get(
                        reverse("runs:detail", args=[run.pk])).json()):
                    self.assertEqual(body["selected_guest_count"], guest_count)
                    self.assertEqual(body["guest_count"], guest_count)
                    self.assertEqual(body["total_count"], guest_count + len(capacity_study_roster()))
                    self.assertEqual(body["staff_count"], len(capacity_study_roster()))
                    self.assertEqual(body["staff_counts_by_job_schedule"], expected_counts)

    @staticmethod
    def _stable_json(value):
        return json.dumps(value, sort_keys=True, separators=(",", ":"))

    @classmethod
    def _without_run_local_event_references(cls, value):
        if isinstance(value, dict):
            return {
                key: cls._without_run_local_event_references(item)
                for key, item in value.items()
                if not key.endswith("_sequence")
                and not key.endswith("_sequences")
            }
        if isinstance(value, list):
            return [cls._without_run_local_event_references(item) for item in value]
        return value

    def _create_matched_seed_run(self, guest_count, *, seed, cook_treatment):
        roster = capacity_study_roster(cook_treatment=cook_treatment)
        response = self.client.post(
            reverse("runs:list"),
            data=json.dumps(self.create_payload(
                guest_count, seed=seed, staff_roster=roster, staff_room_count=0,
            )),
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 201, response.json())
        run = Run.objects.get(pk=response.json()["id"])
        self.assertEqual(run.people.filter(role=Person.Role.GUEST).count(), guest_count)
        self.assertEqual(run.people.count(), guest_count + len(roster))
        self.assertEqual(run.bootstrap_ruleset, CAPACITY_STUDY_BOOTSTRAP_RULESET_ID)
        return run, roster

    def _create_matched_seed_run_with_sequence_map(self, guest_count, *, seed, cook_treatment):
        captured = []
        original_order = scenario_module._ordered_event_specs
        original_bootstrap = scenario_module.simulate_bootstrap_day

        def bootstrap_with_synthetic_meal_evidence(profiles, *args, **kwargs):
            result = original_bootstrap(profiles, *args, **kwargs)
            if profiles and all(profile["role"] == Person.Role.GUEST for profile in profiles):
                guest_code = profiles[0]["code"]
                location = profiles[0]["room_code"]
                time_at = result["simulation_time"] - 30
                result["events"].extend((
                    {"key": "test-meal-request", "time": time_at - 3,
                     "kind": BOOTSTRAP_EVENT["MEAL_REQUESTED"], "actors": [guest_code],
                     "location": location, "payload": {}},
                    {"key": "test-meal-preparation", "time": time_at - 2,
                     "kind": MealServiceEventName.ORDER_READY.value, "actors": [guest_code],
                     "location": location, "payload": {}},
                    {"key": "test-meal-completion", "time": time_at,
                     "kind": BOOTSTRAP_EVENT["ACTIVITY_COMPLETED"], "actors": [guest_code],
                     "location": location,
                     "payload": {"request_id": "test-meal-request",
                                 "meal_request_key": "test-meal-request",
                                 "preparation_completion_key": "test-meal-preparation",
                                 "preparation_request_keys": ["test-meal-request"]}},
                ))
            return result

        def capture_order(event_specs):
            ordered = original_order(event_specs)
            keys = [item["key"] for item in ordered]
            captured.append((keys, {key: sequence for sequence, key in enumerate(keys, start=1)}))
            return ordered

        with (patch("world.scenario.simulate_bootstrap_day",
                    side_effect=bootstrap_with_synthetic_meal_evidence),
              patch("world.scenario._ordered_event_specs", side_effect=capture_order)):
            run, roster = self._create_matched_seed_run(
                guest_count, seed=seed, cook_treatment=cook_treatment,
            )
        self.assertEqual(len(captured), 1)
        keys, sequence_by_key = captured[0]
        self.assertEqual(len(keys), len(sequence_by_key), "Merged event keys must be unique")
        return run, roster, sequence_by_key

    @classmethod
    def _event_key_references(cls, value):
        reference_fields = {
            "presence_cause_key", "request_id", "activity_started_key", "meal_request_key",
            "preparation_completion_key", "meal_request_keys", "preparation_request_keys",
            "last_meal_reference", "last_water_reference",
        }
        references = []

        def visit(item):
            if isinstance(item, dict):
                for key, nested in item.items():
                    if key in reference_fields:
                        values = nested if isinstance(nested, list) else [nested]
                        references.extend((key, ref) for ref in values if isinstance(ref, str))
                    else:
                        visit(nested)
            elif isinstance(item, list):
                for nested in item:
                    visit(nested)

        visit(value)
        return references

    def _assert_merged_bootstrap_references(self, run, sequence_by_key):
        events = list(run.events.select_related("person").order_by("sequence"))
        event_by_sequence = {event.sequence: event for event in events}
        self.assertEqual(set(sequence_by_key.values()), set(event_by_sequence))
        people_by_code = {person.code: person for person in run.people.all()}
        guest_codes = {code for code, person in people_by_code.items()
                       if person.role == Person.Role.GUEST}
        staff_codes = set(people_by_code) - guest_codes

        sequence_reference_fields = {
            "presence_cause_event_sequence", "request_event_sequence",
            "activity_started_event_sequence", "meal_request_event_sequence",
            "preparation_completion_event_sequence", "meal_request_event_sequences",
            "preparation_request_event_sequences",
        }
        lane_prefixes = {
            Person.Role.GUEST: "capacity-study:guest:",
            Person.Role.STAFF: "capacity-study:staff:",
        }
        reference_actions = {
            "last_meal_reference": ("meal", ActivityName.EAT.value),
            "last_water_reference": ("water", ActivityName.DRINK_WATER.value),
        }
        event_reference_counts = dict.fromkeys(reference_actions, 0)
        evidence_reference_counts = dict.fromkeys(reference_actions, 0)

        def assert_last_reference(reference, field, owner_code, prefix):
            action, activity_code = reference_actions[field]
            self.assertIsInstance(reference, str)
            self.assertTrue(reference in sequence_by_key,
                            f"Unmapped {field}: {reference}")
            self.assertTrue(reference.startswith(prefix))
            target = event_by_sequence[sequence_by_key[reference]]
            self.assertEqual(target.actors, [owner_code])
            if target.kind == BOOTSTRAP_EVENT["PRIOR_ROUTINE"]:
                self.assertEqual(target.payload.get("activity"), action)
            else:
                self.assertEqual(target.kind, BOOTSTRAP_EVENT["ACTIVITY_COMPLETED"])
                self.assertEqual(target.payload.get("activity_code"), activity_code)

        for event in events:
            self.assertEqual(event.run_id, run.pk)
            if event.person_id is not None:
                self.assertEqual(event.person.run_id, run.pk)
            self.assertTrue(set(event.actors) <= set(people_by_code))
            if event.causal_event_sequence is not None:
                self.assertIn(event.causal_event_sequence, event_by_sequence)
            for field in sequence_reference_fields.intersection(event.payload):
                refs = event.payload[field]
                refs = refs if isinstance(refs, list) else [refs]
                for sequence in refs:
                    self.assertIn(sequence, event_by_sequence)
            if event.actors:
                role = people_by_code[event.actors[0]].role
                lane_prefix = lane_prefixes[role]
                for field in reference_actions:
                    reference = event.payload.get(field)
                    if reference is None:
                        continue
                    assert_last_reference(reference, field, event.actors[0], lane_prefix)
                    event_reference_counts[field] += 1

        lane_keys = {role: {key for key in sequence_by_key if key.startswith(prefix)}
                     for role, prefix in lane_prefixes.items()}
        self.assertTrue(lane_keys[Person.Role.GUEST])
        self.assertTrue(lane_keys[Person.Role.STAFF])
        for role, codes in ((Person.Role.GUEST, guest_codes), (Person.Role.STAFF, staff_codes)):
            other_codes = staff_codes if role == Person.Role.GUEST else guest_codes
            for key in lane_keys[role]:
                event = event_by_sequence[sequence_by_key[key]]
                self.assertFalse(set(event.actors) & other_codes,
                                 f"Cross-population actor in {role} lane event {key}")
                if event.causal_event_sequence is not None:
                    cause = event_by_sequence[event.causal_event_sequence]
                    self.assertFalse(set(cause.actors) & other_codes,
                                     f"Cross-population cause in {role} lane event {key}")
                    if cause.kind != BOOTSTRAP_EVENT["STORM_STARTED"]:
                        self.assertTrue(set(cause.actors) <= codes)

        event_evidence = list(
            Evidence.objects.filter(run=run, subject_kind="event")
            .select_related("owner", "event")
        )
        self.assertTrue(event_evidence)
        weather_evidence = []
        meal_evidence = []
        evidence_by_role = {role: [] for role in lane_prefixes}
        for evidence in event_evidence:
            role = evidence.owner.role
            self.assertIn(role, lane_prefixes)
            prefix = lane_prefixes[role]
            evidence_by_role[role].append(evidence)
            self.assertIn(evidence.subject_code, sequence_by_key)
            self.assertTrue(evidence.subject_code.startswith(prefix))
            expected_event = event_by_sequence[sequence_by_key[evidence.subject_code]]
            self.assertEqual(evidence.event_id, expected_event.id)
            self.assertEqual(evidence.event.run_id, run.pk)
            self.assertEqual(evidence.event.kind, evidence.predicate)
            self.assertIn(evidence.owner.code, evidence.event.actors)
            for field, ref in self._event_key_references(evidence.value):
                self.assertIn(ref, sequence_by_key, f"Unmapped Evidence.{field}: {ref}")
                referenced_event = event_by_sequence[sequence_by_key[ref]]
                self.assertEqual(referenced_event.run_id, run.pk)
                if field == "presence_cause_key":
                    self.assertTrue(ref.startswith(prefix),
                                    f"Cross-lane Evidence.{field} reference: {ref}")
                    self.assertEqual(
                        evidence.event.payload["presence_cause_event_sequence"],
                        sequence_by_key[ref],
                        "Weather Evidence and its persisted event must point to the same "
                        "lane-local outside-presence cause",
                    )
                    weather_evidence.append(evidence)
                else:
                    self.assertTrue(ref.startswith(prefix),
                                    f"Cross-lane Evidence.{field} reference: {ref}")
                if field in reference_actions:
                    assert_last_reference(ref, field, evidence.owner.code, prefix)
                    evidence_reference_counts[field] += 1
                if field in {"meal_request_key", "preparation_completion_key",
                             "meal_request_keys", "preparation_request_keys", "request_id"}:
                    meal_evidence.append(evidence)

        for role, rows in evidence_by_role.items():
            self.assertTrue(rows, f"{role} lane must persist event Evidence")
        self.assertTrue(weather_evidence, "Expected persisted storm-weather Evidence")
        for evidence in weather_evidence:
            self.assertEqual(evidence.event.kind, BOOTSTRAP_EVENT["WEATHER_EXPOSURE"])
            self.assertEqual(
                evidence.event.causal_event_sequence,
                sequence_by_key[scenario_module.STORM_START_EVENT_KEY],
                "Weather exposure causal event must remain the shared storm-start root",
            )
            cause_sequence = evidence.event.payload["presence_cause_event_sequence"]
            cause = event_by_sequence[cause_sequence]
            lane_codes = guest_codes if evidence.owner.role == Person.Role.GUEST else staff_codes
            self.assertIn(evidence.owner.code, cause.actors)
            self.assertTrue(
                set(cause.actors) <= lane_codes,
                "Weather presence cause must stay within its source population lane",
            )
            self.assertNotEqual(cause.kind, BOOTSTRAP_EVENT["STORM_STARTED"])
        self.assertTrue(meal_evidence, "Expected persisted meal/preparation Evidence")
        self.assertTrue(all(event_reference_counts.values()),
                        "Expected mapped meal and water references in persisted events")
        self.assertTrue(all(evidence_reference_counts.values()),
                        "Expected mapped meal and water references in persisted Evidence")
        for evidence in meal_evidence:
            value = evidence.value
            request_key = value["request_id"]
            self.assertEqual(value["meal_request_key"], request_key)
            self.assertEqual(value["preparation_request_keys"], [request_key])
            request_event = event_by_sequence[sequence_by_key[request_key]]
            completion_event = event_by_sequence[
                sequence_by_key[value["preparation_completion_key"]]
            ]
            self.assertEqual(request_event.kind, BOOTSTRAP_EVENT["MEAL_REQUESTED"])
            self.assertEqual(completion_event.kind, MealServiceEventName.ORDER_READY.value)

    def _assert_treatment_cooks_have_staff_history(self, run, treatment_roster, sequence_by_key):
        treatment_cook_codes = {
            item["code"] for item in treatment_roster
            if item["job_code"] == StaffJobName.COOK.value
            and item["code"].endswith("-late")
        }
        people = {
            person.code: person
            for person in run.people.filter(code__in=treatment_cook_codes)
        }
        self.assertEqual(set(people), treatment_cook_codes)
        staff_lane_sequences = {
            sequence for key, sequence in sequence_by_key.items()
            if key.startswith("capacity-study:staff:")
        }
        staff_lane_events = list(
            run.events.filter(sequence__in=staff_lane_sequences).order_by("simulation_time", "sequence")
        )
        guest_codes = set(run.people.filter(role=Person.Role.GUEST).values_list("code", flat=True))
        events_by_sequence = {event.sequence: event for event in run.events.all()}
        for code, person in people.items():
            self.assertIsNotNone(person.location_id)
            self.assertTrue(Evidence.objects.filter(run=run, owner=person).exists())
            events = [event for event in staff_lane_events if code in event.actors]
            self.assertTrue(events, f"Treatment Cook {code} must have persisted staff history")
            for event in events:
                self.assertFalse(set(event.actors) & guest_codes)
                if event.causal_event_sequence is not None:
                    cause = events_by_sequence[event.causal_event_sequence]
                    self.assertFalse(set(cause.actors) & guest_codes)

            _, duty_state, _ = staff_duty_context(person.staff_schedule_code, LIVE_START)
            expected_kind = (BOOTSTRAP_EVENT["STAFF_SHIFT_STARTED"]
                             if duty_state in {StaffDutyStateName.ON_SHIFT,
                                               StaffDutyStateName.BREAK_AVAILABLE}
                             else BOOTSTRAP_EVENT["STAFF_SHIFT_ENDED"])
            transition = [event for event in events
                          if event.simulation_time == LIVE_START and event.kind == expected_kind]
            self.assertEqual(len(transition), 1)
            self.assertEqual(transition[0].payload["schedule_code"], person.staff_schedule_code)
            if duty_state in {StaffDutyStateName.ON_SHIFT, StaffDutyStateName.BREAK_AVAILABLE}:
                self.assertEqual(transition[0].payload["shift_start"], LIVE_START)
            else:
                self.assertEqual(transition[0].payload["shift_end"], LIVE_START)

    def _guest_initialization(self, run, guest_count):
        guests = list(
            run.people.filter(role=Person.Role.GUEST)
            .select_related("location")
            .order_by("code")
        )
        expected_codes = {f"guest-{number:03}" for number in range(1, guest_count + 1)}
        self.assertEqual({person.code for person in guests}, expected_codes)
        guest_facts = {}
        for person in guests:
            guest_facts[person.code] = (
                person.party_code, person.name, person.age, person.gender,
                self._stable_json(person.conditions), str(person.hunger), str(person.thirst),
                str(person.fatigue), str(person.recreation), str(person.perceived_danger),
                self._stable_json(person.traits), person.location.code,
                self._stable_json(person.known_location_codes), person.intention,
            )
        party_codes = {person.party_code for person in guests}
        rooms = list(
            Location.objects.filter(run=run, party_code__in=party_codes)
            .order_by("party_code")
            .values_list(
                "code", "name", "floor", "x", "y", "party_code", "setting",
                "map_geometry", "occupant_capacity", "sleeping_capacity",
            )
        )
        room_codes = {room[0] for room in rooms}
        routes = list(
            Connection.objects.filter(run=run).filter(
                Q(origin__code__in=room_codes) | Q(destination__code__in=room_codes)
            )
            .select_related("origin", "destination")
            .order_by("origin__code", "destination__code")
        )
        route_facts = [
            (route.origin.code, route.destination.code, route.travel_seconds,
             self._stable_json(route.door), route.is_locked)
            for route in routes
        ]
        self.assertEqual({room[5] for room in rooms}, party_codes)
        self.assertTrue(route_facts, "Guest rooms must have persisted route facts")
        self.assertTrue(room_codes <= {route[0] for route in route_facts},
                        "Every guest room must have an outgoing route")
        self.assertTrue(room_codes <= {route[1] for route in route_facts},
                        "Every guest room must have an incoming route")

        guest_codes = set(guest_facts)
        histories = {code: [] for code in guest_codes}
        for evidence in (
                Evidence.objects.filter(run=run, owner__role=Person.Role.GUEST)
                .select_related("owner", "event", "event__location")
                .order_by("owner__code", "learned_at", "predicate", "subject_code", "id")):
            histories[evidence.owner.code].append((
                evidence.subject_kind,
                "" if evidence.subject_kind == "event" else evidence.subject_code,
                evidence.predicate,
                self._stable_json(self._without_run_local_event_references(evidence.value)),
                evidence.kind, evidence.source,
                evidence.learned_at, evidence.effective_at,
                evidence.event.kind if evidence.event else "",
                evidence.event.simulation_time if evidence.event else -1,
                evidence.event.location.code if evidence.event and evidence.event.location else "",
            ))
        histories = {code: sorted(items) for code, items in histories.items()}
        self.assertTrue(all(histories.values()), "Every guest must have persisted bootstrap evidence")

        event_history = {code: [] for code in guest_codes}
        for event in (
                run.events.select_related("location")
                .order_by("simulation_time", "sequence")):
            actors = sorted(guest_codes.intersection(event.actors))
            if not actors:
                continue
            guest_actors = tuple(actors)
            event_fact = (
                event.simulation_time, event.kind, guest_actors,
                event.location.code if event.location else None,
                self._stable_json(self._without_run_local_event_references(event.payload)),
            )
            for code in actors:
                event_history[code].append(event_fact)
        self.assertTrue(all(event_history.values()), "Every guest must have persisted bootstrap events")
        event_history = {code: sorted(items) for code, items in event_history.items()}
        return {"guests": guest_facts, "rooms": rooms, "routes": route_facts,
                "evidence": histories, "events": event_history}

    @staticmethod
    def _run_setup(run):
        return (
            run.scenario, run.scenario_manifest, run.seed,
            run.guest_count, run.schedule, run.provider, run.staff_room_count,
            run.staff_room_time_sharing_enabled, run.staff_room_offer_response_seconds,
            run.meal_slot_capacity, run.meal_preparation_seconds,
            run.guest_room_cleaning_seconds, run.reception_service_capacity,
            run.reception_service_seconds, run.reception_wait_min_seconds,
            run.reception_wait_max_seconds,
        )

    def test_matched_seed_persists_common_guest_initialization_across_cook_pairs(self):
        baseline_60 = None
        for guest_count in (60, 80):
            with self.subTest(guest_count=guest_count):
                baseline, baseline_roster, baseline_key_sequences = (
                    self._create_matched_seed_run_with_sequence_map(
                        guest_count, seed=812340, cook_treatment=False,
                    )
                )
                treatment, treatment_roster, treatment_key_sequences = (
                    self._create_matched_seed_run_with_sequence_map(
                        guest_count, seed=812340, cook_treatment=True,
                    )
                )
                self.assertEqual(self._run_setup(baseline), self._run_setup(treatment))
                for run in (baseline, treatment):
                    self.assertEqual(run.bootstrap_ruleset, CAPACITY_STUDY_BOOTSTRAP_RULESET_ID)
                    self.assertEqual(
                        run.events.get(kind="simulation_started").payload["bootstrap_ruleset"],
                        CAPACITY_STUDY_BOOTSTRAP_RULESET_ID,
                    )
                self._assert_merged_bootstrap_references(baseline, baseline_key_sequences)
                self._assert_merged_bootstrap_references(treatment, treatment_key_sequences)
                self._assert_treatment_cooks_have_staff_history(
                    treatment, treatment_roster, treatment_key_sequences,
                )

                baseline_staff = set(baseline.people.filter(role=Person.Role.STAFF).values_list(
                    "code", "job_code", "staff_schedule_code", "supervisor__code",
                ))
                treatment_staff = set(treatment.people.filter(role=Person.Role.STAFF).values_list(
                    "code", "job_code", "staff_schedule_code", "supervisor__code",
                ))
                expected_baseline = {
                    (entry["code"], entry["job_code"], entry["schedule_code"],
                     entry["supervisor_code"])
                    for entry in baseline_roster
                }
                expected_treatment = {
                    (entry["code"], entry["job_code"], entry["schedule_code"],
                     entry["supervisor_code"])
                    for entry in treatment_roster
                }
                self.assertEqual(baseline_staff, expected_baseline)
                self.assertEqual(treatment_staff, expected_treatment)
                self.assertEqual(treatment_staff - baseline_staff, {
                    ("staff-cook-day-late", "cook", "day_cook_late", "staff-head-chef"),
                    ("staff-cook-night-late", "cook", "overnight_cook_late", "staff-head-chef"),
                })
                self.assertEqual(len(treatment_staff), len(baseline_staff) + 2)

                baseline_facts = self._guest_initialization(baseline, guest_count)
                treatment_facts = self._guest_initialization(treatment, guest_count)
                if guest_count == 60:
                    baseline_60 = baseline_facts
                    different_seed, _ = self._create_matched_seed_run(
                        60, seed=812341, cook_treatment=False,
                    )
                    different_seed_facts = self._guest_initialization(different_seed, 60)
                    self.assertNotEqual(
                        baseline_60["guests"], different_seed_facts["guests"],
                        "Changing the seed must change a persisted generated guest fact",
                    )
                differences = {}
                for category in ("guests", "rooms", "routes", "evidence", "events"):
                    left = baseline_facts[category]
                    right = treatment_facts[category]
                    if left == right:
                        continue
                    if category == "guests":
                        field_names = (
                            "party_code", "name", "age", "gender", "conditions", "hunger",
                            "thirst", "fatigue", "recreation", "perceived_danger", "traits",
                            "location", "known_locations", "intention",
                        )
                        differences[category] = {
                            "guest_count": sum(left[code] != right[code] for code in left),
                            "changed_fields": {
                                name: sum(left[code][index] != right[code][index] for code in left)
                                for index, name in enumerate(field_names)
                                if any(left[code][index] != right[code][index] for code in left)
                            },
                        }
                    elif isinstance(left, dict):
                        changed = [code for code in left if left[code] != right[code]]
                        differences[category] = {
                            "changed_guest_count": len(changed),
                            "sample": [(code, len(left[code]), len(right[code]),
                                        next((
                                            (a[0], a[1], a[2], b[0], b[1], b[2])
                                            for a, b in zip(left[code], right[code]) if a != b
                                        ), None))
                                       for code in changed[:3]],
                        }
                    else:
                        differences[category] = {
                            "baseline_count": len(left), "treatment_count": len(right),
                            "different_rows": sum(a != b for a, b in zip(left, right))
                            + abs(len(left) - len(right)),
                        }
                self.assertFalse(
                    differences,
                    f"guest_count={guest_count}: matched initialization differs: {differences}",
                )

    def test_profiler_catalog_is_separate_from_the_ordinary_ui_scenario_list(self):
        response = self.client.get(reverse("scenario-configuration"))
        self.assertEqual(response.status_code, 200)
        configuration = response.json()
        ui_scenario_codes = {item["code"] for item in configuration["scenarios"]}
        self.assertNotIn("capacity_study", ui_scenario_codes)
        self.assertEqual(ui_scenario_codes, {"storm_hotel"})
        tooling = self.client.get(reverse("scenario-configuration"), {"audience": "tooling"}).json()
        tooling_scenario_codes = {item["code"] for item in tooling["scenarios"]}
        self.assertIn("ratio_staffed_hotel", tooling_scenario_codes)
        self.assertEqual(len(configuration["profiler_scenarios"]), 1)
        study = configuration["profiler_scenarios"][0]
        self.assertEqual(study["code"], "capacity_study")
        self.assertEqual(study["guest_count_values"], [60, 80])
        self.assertTrue(study["typed_staff_roster_required"])
        self.assertFalse(study["guest_count_derived_from_staff"])
        self.assertEqual(study["population_formula"], "guest_count + staff_count")
        self.assertEqual(
            {(item["job_code"], item["schedule_code"], item["count"])
             for item in study["required_staff_by_schedule"]},
            {("hotel_manager", "day_manager", 1),
             ("security_officer", "day_security", 1),
             ("security_officer", "overnight_security", 1),
             ("head_chef", "day_head_chef", 1)},
        )
        self.assertEqual(
            {(item["job_code"], item["schedule_code"], item["baseline_count"],
              tuple(item["count_values"])) for item in study["variable_staff_by_schedule"]},
            {("receptionist", "day_receptionist", 1, (1, 2)),
             ("receptionist", "overnight_receptionist", 1, (1, 2)),
             ("housekeeper", "day_housekeeper", 1, (1, 2))},
        )
        self.assertEqual(
            {item["code"] for item in study["cook_roster_shapes"]},
            {"one_cook_per_shift", "two_cooks_per_shift"},
        )

    def test_invalid_capacity_inputs_are_rejected_before_create_run(self):
        missing_guest_count = self.create_payload(60)
        missing_guest_count.pop("guest_count")
        missing_seed = self.create_payload(60)
        missing_seed.pop("seed")
        missing_staff_roster = self.create_payload(60)
        missing_staff_roster.pop("staff_roster")
        invalid_payloads = [
            missing_guest_count,
            missing_seed,
            self.create_payload(60, seed=None),
            self.create_payload(None),
            self.create_payload(100),
            self.create_payload("60"),
            self.create_payload(60, person_count=69),
            missing_staff_roster,
            self.create_payload(60, staff_roster=None),
            self.create_payload(60, schedule=None),
            self.create_payload(60, staff_roster=[
                *capacity_study_roster(),
                {**capacity_study_roster()[1], "code": "staff-reception-day-2"},
                {**capacity_study_roster()[1], "code": "staff-reception-day-3"},
            ]),
            self.create_payload(60, staff_roster=[
                *capacity_study_roster()[:2],
                {**capacity_study_roster()[2], "code": "staff-reception-day"},
                *capacity_study_roster()[3:],
            ]),
            self.create_payload(60, staff_roster=[
                {**entry, "job_code": "unlisted_job"}
                if entry["code"] == "staff-security-day" else entry
                for entry in capacity_study_roster()
            ]),
            self.create_payload(60, staff_roster=[
                {**entry, "schedule_code": "unlisted_schedule"}
                if entry["code"] == "staff-security-day" else entry
                for entry in capacity_study_roster()
            ]),
            self.create_payload(60, staff_roster=[
                {**entry, "schedule_code": StaffScheduleName.DAY_COOK_LATE.value}
                if entry["code"] == "staff-cook-day-early" else entry
                for entry in capacity_study_roster()
            ]),
            self.create_payload(60, staff_roster=[
                {**entry, "supervisor_code": "missing-manager"}
                if entry["code"] == "staff-security-day" else entry
                for entry in capacity_study_roster()
            ]),
            self.create_payload(60, staff_roster=[
                {**entry, "schedule_code": StaffScheduleName.DAY_COOK_EARLY.value}
                if entry["code"] == "staff-reception-day" else entry
                for entry in capacity_study_roster()
            ]),
            self.create_payload(60, staff_roster=capacity_study_roster()[:-1]),
            self.create_payload(60, staff_roster=[
                {**entry, "code": "guest-060"}
                if entry["code"] == "staff-security-day" else entry
                for entry in capacity_study_roster()
            ]),
            self.create_payload(60, staff_roster=[
                *capacity_study_roster(),
                {"code": "staff-extra", "job_code": StaffJobName.SECURITY_OFFICER.value,
                 "schedule_code": StaffScheduleName.DAY_SECURITY.value,
                 "supervisor_code": "staff-manager"},
            ]),
        ]
        for case, payload in enumerate(invalid_payloads):
            with self.subTest(case=case):
                before = Run.objects.count()
                with patch("world.runs.views.create_run") as create_run:
                    response = self.client.post(
                        reverse("runs:list"), data=json.dumps(payload),
                        content_type="application/json",
                    )
                self.assertEqual(response.status_code, 400, response.json())
                self.assertEqual(Run.objects.count(), before)
                create_run.assert_not_called()

    def test_ratio_scenario_rejects_independent_guest_count_before_persistence(self):
        from world.test_staff_roster_coverage import roster_fixture

        payload = {
            "provider": "scripted",
            "scenario": "ratio_staffed_hotel",
            "guest_count": 60,
            "staff_roster": [member.model_dump(mode="json") for member in roster_fixture()],
        }
        before = Run.objects.count()
        response = self.client.post(
            reverse("runs:list"), data=json.dumps(payload),
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 400)
        self.assertEqual(Run.objects.count(), before)


class CapacityStudyBootstrapReferenceRemappingTests(SimpleTestCase):
    def test_guest_comparison_keeps_payload_ids_and_ignores_only_sequence_values(self):
        baseline = {
            "id": "meal-output-a",
            "activity_pk": "semantic-activity-id",
            "presence_cause_event_sequence": 41,
        }
        cook = {
            "id": "meal-output-b",
            "activity_pk": "semantic-activity-id",
            "presence_cause_event_sequence": 92,
        }

        baseline_projection = CapacityStudyRunApiTests._without_run_local_event_references(
            baseline,
        )
        cook_projection = CapacityStudyRunApiTests._without_run_local_event_references(cook)

        self.assertEqual(baseline_projection, {
            "id": "meal-output-a",
            "activity_pk": "semantic-activity-id",
        })
        self.assertNotEqual(baseline_projection, cook_projection)

    def test_evidence_values_remap_weather_and_meal_event_references(self):
        guest_key_map = {
            "storm-start": "storm-start",
            "outing-start": "capacity-study:guest:outing-start",
            "meal-request": "capacity-study:guest:meal-request",
            "meal-preparation": "capacity-study:guest:meal-preparation",
        }
        weather_value = {
            "presence_cause_key": "outing-start",
            "unrelated_person_code": "guest-001",
        }
        meal_value = {
            "request_id": "meal-request",
            "nested": {
                "meal_request_key": "meal-request",
                "preparation_completion_key": "meal-preparation",
                "preparation_request_keys": ["meal-request"],
            },
        }

        mapped_weather = scenario_module._remap_bootstrap_event_references(
            weather_value, guest_key_map,
        )
        mapped_meal = scenario_module._remap_bootstrap_event_references(
            meal_value, guest_key_map,
        )

        self.assertEqual(mapped_weather, {
            "presence_cause_key": "capacity-study:guest:outing-start",
            "unrelated_person_code": "guest-001",
        })
        self.assertEqual(mapped_meal, {
            "request_id": "capacity-study:guest:meal-request",
            "nested": {
                "meal_request_key": "capacity-study:guest:meal-request",
                "preparation_completion_key": "capacity-study:guest:meal-preparation",
                "preparation_request_keys": ["capacity-study:guest:meal-request"],
            },
        })


class CapacityStudyRosterValidationTests(SimpleTestCase):
    def test_supported_role_comparison_rosters_are_accepted(self):
        from world.capacity_study import validate_capacity_study_roster
        from world.roster_validation import StaffRosterValidationRequest
        from world.run_schedule import resolve_run_schedule

        for case, roster in enumerate((
            capacity_study_roster(cook_treatment=True),
            capacity_study_roster(reception_treatment=True),
            capacity_study_roster(housekeeping_treatment=True),
        )):
            with self.subTest(case=case):
                typed = StaffRosterValidationRequest.model_validate({
                    "staff_roster": roster,
                    "schedule": {},
                })
                result = validate_capacity_study_roster(
                    typed.staff_roster, guest_count=60,
                    schedule=resolve_run_schedule(typed.schedule), population_limit=112,
                )
                self.assertEqual(
                    [member.code for member in result],
                    [member["code"] for member in roster],
                )


class CapacityStudyBootstrapRulesetCompatibilityTests(SimpleTestCase):
    def test_capacity_bootstrap_ruleset_is_accepted_only_for_capacity_study(self):
        self.assertIsNone(_require_current_ruleset(SimpleNamespace(
            scenario="capacity_study",
            bootstrap_ruleset=CAPACITY_STUDY_BOOTSTRAP_RULESET_ID,
        )))
        self.assertIsNone(_require_current_ruleset(SimpleNamespace(
            scenario="storm_hotel", bootstrap_ruleset=BOOTSTRAP_RULESET_ID,
        )))
        self.assertIsNone(_require_current_ruleset(SimpleNamespace(
            scenario="capacity_study", bootstrap_ruleset=BOOTSTRAP_RULESET_ID,
        )))
        with self.assertRaises(DecisionError):
            _require_current_ruleset(SimpleNamespace(
                scenario="storm_hotel",
                bootstrap_ruleset=CAPACITY_STUDY_BOOTSTRAP_RULESET_ID,
            ))
        with self.assertRaises(DecisionError):
            _require_current_ruleset(SimpleNamespace(
                scenario="capacity_study", bootstrap_ruleset="historical-bootstrap-v0",
            ))

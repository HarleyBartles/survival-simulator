"""Pure comparison and compatibility contracts for historical capacity studies."""

from types import SimpleNamespace

from django.test import SimpleTestCase

from world import scenario as scenario_module
from world.decision import DecisionError
from world.scenario_contract import (
    BOOTSTRAP_RULESET_ID, CAPACITY_STUDY_BOOTSTRAP_RULESET_ID,
)
from world.scenarios.tests.fixtures import capacity_study_roster
from world.services import _require_current_ruleset


def without_run_local_event_references(value):
    if isinstance(value, dict):
        return {
            key: without_run_local_event_references(item)
            for key, item in value.items()
            if not key.endswith("_sequence") and not key.endswith("_sequences")
        }
    if isinstance(value, list):
        return [without_run_local_event_references(item) for item in value]
    return value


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

        baseline_projection = without_run_local_event_references(
            baseline,
        )
        cook_projection = without_run_local_event_references(cook)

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
        from world.people.roster_validation import StaffRosterValidationRequest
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

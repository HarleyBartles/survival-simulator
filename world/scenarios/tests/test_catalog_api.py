import json

from django.test import TestCase
from django.urls import reverse

from world.models import Run
from world.scenario_catalog import SCENARIO_CATALOG, resolve_scenario
from world.scenario_contract import ScenarioName


class ScenarioConfigurationAudienceTests(TestCase):
    def test_catalog_resolves_each_existing_code_and_rejects_aliases(self):
        self.assertEqual({preset.code for preset in SCENARIO_CATALOG}, set(ScenarioName))
        self.assertEqual(len({preset.code for preset in SCENARIO_CATALOG}), len(SCENARIO_CATALOG))
        self.assertTrue(all(preset.version for preset in SCENARIO_CATALOG))
        self.assertEqual({preset.code.value: preset.purpose for preset in SCENARIO_CATALOG}, {
            "storm_hotel": "product",
            "management_coverage_control": "study",
            "management_coverage_experimental": "study",
            "ratio_staffed_hotel": "study",
            "injected_locked_restaurant_entrance": "fixture",
            "injected_locked_reception_door": "fixture",
            "injected_breakfast_report": "fixture",
            "injected_reception_inquiry": "fixture",
            "capacity_study": "profiler",
        })
        self.assertEqual(resolve_scenario("storm_hotel").code, ScenarioName.STORM_HOTEL)
        self.assertIsNone(resolve_scenario("storm-hotel"))
        self.assertIsNone(resolve_scenario(None))

    def test_default_setup_audience_only_advertises_the_product_preset(self):
        response = self.client.get(reverse("scenarios:configuration"))

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["scenarios"], [{
            "code": "storm_hotel",
            "label": "Storm hotel",
            "default": True,
            "person_count": None,
            "guest_count": None,
            "staff_count": 11,
            "experimental": False,
        }])

    def test_setup_catalog_choice_creates_a_run_through_the_public_routes(self):
        configuration = self.client.get(reverse("scenarios:configuration"))
        self.assertEqual(configuration.status_code, 200)
        default_scenarios = [item for item in configuration.json()["scenarios"] if item["default"]]
        self.assertEqual(len(default_scenarios), 1)
        selected_code = default_scenarios[0]["code"]

        created = self.client.post(
            reverse("runs:list"),
            data=json.dumps({
                "provider": "scripted",
                "person_count": 12,
                "scenario": selected_code,
                "seed": 8731,
            }),
            content_type="application/json",
        )

        self.assertEqual(created.status_code, 201, created.content)
        response_payload = created.json()
        run = Run.objects.get(pk=response_payload["id"])
        self.assertEqual(run.scenario, selected_code)
        self.assertEqual(run.scenario_manifest["scenario_code"], selected_code)
        self.assertEqual(response_payload["scenario_manifest"]["scenario_code"], selected_code)

    def test_tooling_audience_preserves_existing_scenario_metadata(self):
        response = self.client.get(reverse("scenarios:configuration"), {"audience": "tooling"})

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["scenarios"], [
            {
                "code": "storm_hotel",
                "label": "Storm hotel",
                "default": True,
                "person_count": None,
                "guest_count": None,
                "staff_count": 11,
                "experimental": False,
            },
            {
                "code": "management_coverage_control",
                "label": "Management coverage - control",
                "default": False,
                "person_count": 112,
                "guest_count": 100,
                "staff_count": 12,
                "staff_room_count_options": [0, 6],
                "staff_room_time_sharing_supported": True,
                "default_staff_room_time_sharing_enabled": False,
                "experimental": False,
                "schedule": "Manager 06:00-18:00; deputy 18:00-06:00",
            },
            {
                "code": "management_coverage_experimental",
                "label": "Management coverage - experimental shifts",
                "default": False,
                "person_count": 112,
                "guest_count": 100,
                "staff_count": 12,
                "staff_room_count_options": [0, 6],
                "staff_room_time_sharing_supported": True,
                "default_staff_room_time_sharing_enabled": False,
                "experimental": True,
                "schedule": "Manager 08:00-20:00; deputy 20:00-08:00",
            },
            {
                "code": "ratio_staffed_hotel",
                "label": "Ratio-scaled roster",
                "default": False,
                "person_count": None,
                "guest_count": None,
                "staff_count": None,
                "staff_room_count_default": "ceil(staff_count/3)",
                "staff_room_count_override_supported": True,
                "staff_room_time_sharing_supported": False,
                "experimental": True,
            },
            {
                "code": "injected_locked_restaurant_entrance",
                "label": "Restaurant entrance secured and reopened",
                "default": False,
                "person_count": None,
                "guest_count": None,
                "staff_count": 11,
                "experimental": True,
            },
            {
                "code": "injected_locked_reception_door",
                "label": "Reception corridor secured and reopened",
                "default": False,
                "person_count": None,
                "guest_count": None,
                "staff_count": 11,
                "experimental": True,
            },
        ])

        configuration = response.json()
        self.assertEqual(configuration["profiler_scenarios"][0]["code"], "capacity_study")
        self.assertEqual(configuration["profiler_scenarios"][0]["guest_count_values"], [60, 80])

    def test_unknown_audience_is_rejected_using_the_existing_request_error_shape(self):
        response = self.client.get(reverse("scenarios:configuration"), {"audience": "private"})

        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()["error"], "invalid_request")
        self.assertIn("audience", response.json()["message"])

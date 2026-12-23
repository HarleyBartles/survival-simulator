from django.test import Client, TestCase
from django.urls import reverse

from world.models import Run
from world.v3.hotel import HotelSettings, HotelStart
from world.v3.persistence import create_run


class ScenarioManifestApiTests(TestCase):
    def setUp(self):
        self.client = Client()

    def test_legacy_null_manifest_is_returned_as_unversioned(self):
        run = Run.objects.create(scenario="injected_breakfast_report", scenario_manifest=None,
                                 provider_attempt_contract_version=None)

        detail = self.client.get(reverse("runs:detail", args=[run.pk]))

        self.assertEqual(detail.status_code, 200)
        self.assertIsNone(detail.json()["scenario_manifest"])

    def test_existing_v3_run_without_manifest_remains_unversioned(self):
        run = create_run(
            HotelStart("first-hotel-legacy-42", 64_800, 1, 4, 1),
            HotelSettings(seed=42),
        )
        run.refresh_from_db()
        self.assertEqual(run.scenario, "first-hotel-legacy-42")
        self.assertIsNone(run.scenario_manifest)

        detail = self.client.get(reverse("runs:detail", args=[run.pk]))

        self.assertEqual(detail.status_code, 200, detail.json())
        self.assertEqual(detail.json()["scenario"], "first-hotel-legacy-42")
        self.assertIsNone(detail.json()["scenario_manifest"])

    def test_pinned_definition_version_is_not_reinferred_from_current_catalog(self):
        run = Run.objects.create(scenario="storm_hotel", provider_attempt_contract_version=None)
        pinned = {
            "schema_version": 1,
            "scenario_code": "storm_hotel",
            "definition_version": "2",
        }
        Run.objects.filter(pk=run.pk).update(scenario_manifest=pinned)

        detail = self.client.get(reverse("runs:detail", args=[run.pk]))

        self.assertEqual(detail.status_code, 200)
        self.assertEqual(detail.json()["scenario_manifest"], pinned)

    def test_mismatched_manifest_fails_readback_instead_of_being_reinferred(self):
        run = Run.objects.create(scenario="injected_breakfast_report", provider_attempt_contract_version=None)
        Run.objects.filter(pk=run.pk).update(scenario_manifest={
            "schema_version": 1,
            "scenario_code": "storm_hotel",
            "definition_version": "1",
        })

        with self.assertRaisesRegex(ValueError, "must match Run.scenario"):
            self.client.get(reverse("runs:detail", args=[run.pk]))

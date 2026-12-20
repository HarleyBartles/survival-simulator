import json

from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import Client, TestCase, TransactionTestCase
from django.urls import reverse

from world.models import Run


class ScenarioManifestApiTests(TestCase):
    def setUp(self):
        self.client = Client()

    def create_run(self, **options):
        response = self.client.post(
            reverse("runs:list"),
            data=json.dumps({"provider": "scripted", "person_count": 12,
                             "seed": 88123, **options}),
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 201, response.content)
        return response.json()

    def test_create_and_detail_pin_the_selected_non_default_preset(self):
        created = self.create_run(scenario="injected_breakfast_report")
        expected = {
            "schema_version": 1,
            "scenario_code": "injected_breakfast_report",
            "definition_version": "1",
        }

        run = Run.objects.get(pk=created["id"])
        self.assertEqual(run.scenario, "injected_breakfast_report")
        self.assertEqual(run.scenario_manifest, expected)
        self.assertEqual(created["scenario_manifest"], expected)

        detail = self.client.get(reverse("runs:detail", args=[run.pk]))
        self.assertEqual(detail.status_code, 200)
        self.assertEqual(detail.json()["scenario_manifest"], expected)

    def test_default_creation_pins_the_default_preset(self):
        created = self.create_run()
        self.assertEqual(created["scenario"], "storm_hotel")
        self.assertEqual(created["scenario_manifest"], {
            "schema_version": 1,
            "scenario_code": "storm_hotel",
            "definition_version": "1",
        })

    def test_legacy_null_manifest_is_returned_as_unversioned(self):
        created = self.create_run(scenario="injected_breakfast_report")
        Run.objects.filter(pk=created["id"]).update(scenario_manifest=None)

        detail = self.client.get(reverse("runs:detail", args=[created["id"]]))

        self.assertEqual(detail.status_code, 200)
        self.assertIsNone(detail.json()["scenario_manifest"])

    def test_pinned_definition_version_is_not_reinferred_from_current_catalog(self):
        created = self.create_run(scenario="storm_hotel")
        pinned = {
            "schema_version": 1,
            "scenario_code": "storm_hotel",
            "definition_version": "2",
        }
        Run.objects.filter(pk=created["id"]).update(scenario_manifest=pinned)

        detail = self.client.get(reverse("runs:detail", args=[created["id"]]))

        self.assertEqual(detail.status_code, 200)
        self.assertEqual(detail.json()["scenario_manifest"], pinned)

    def test_mismatched_manifest_fails_readback_instead_of_being_reinferred(self):
        created = self.create_run(scenario="injected_breakfast_report")
        Run.objects.filter(pk=created["id"]).update(scenario_manifest={
            "schema_version": 1,
            "scenario_code": "storm_hotel",
            "definition_version": "1",
        })

        with self.assertRaisesRegex(ValueError, "must match Run.scenario"):
            self.client.get(reverse("runs:detail", args=[created["id"]]))

    def test_unsupported_scenario_is_rejected_without_persisting_a_run(self):
        before = Run.objects.count()
        response = self.client.post(
            reverse("runs:list"),
            data=json.dumps({"provider": "scripted", "scenario": "not_a_preset",
                             "person_count": 12, "seed": 88124}),
            content_type="application/json",
        )

        self.assertEqual(response.status_code, 400)
        self.assertEqual(Run.objects.count(), before)


class ScenarioManifestMigrationTests(TransactionTestCase):
    migrate_from = ("world", "0066_runruntime_commands")
    migrate_to = ("world", "0067_run_scenario_manifest")
    reset_sequences = True

    def setUp(self):
        executor = MigrationExecutor(connection)
        executor.migrate([self.migrate_from])
        old_apps = executor.loader.project_state([self.migrate_from]).apps
        OldRun = old_apps.get_model("world", "Run")
        run = OldRun.objects.create(
            scenario="management_coverage_control",
            bootstrap_ruleset="recorded-historical-bootstrap",
        )
        self.run_id = run.pk

        executor = MigrationExecutor(connection)
        executor.migrate([self.migrate_to])
        self.apps = executor.loader.project_state([self.migrate_to]).apps

    def tearDown(self):
        executor = MigrationExecutor(connection)
        executor.migrate(executor.loader.graph.leaf_nodes())
        super().tearDown()

    def test_existing_run_keeps_scenario_and_ruleset_without_inferred_manifest(self):
        RunAtNewState = self.apps.get_model("world", "Run")
        run = RunAtNewState.objects.get(pk=self.run_id)

        self.assertEqual(run.scenario, "management_coverage_control")
        self.assertEqual(run.bootstrap_ruleset, "recorded-historical-bootstrap")
        self.assertIsNone(run.scenario_manifest)

import hashlib
import io
import json
from contextlib import contextmanager
from pathlib import Path
import tempfile
from types import SimpleNamespace
from unittest import mock

from django.conf import settings
from django.core.management.base import CommandError
from django.test import SimpleTestCase

from world.capacity_study import CAPACITY_STUDY_SCENARIO, capacity_study_configuration
from world.codex import STAFF_SCHEDULE_DEFINITIONS
from world.engine import EngineRuntime
from world.management.commands.profile_longitudinal_run import (
    Command, _applied_migration_provenance_receipt, _engine_measurement,
    _semantic_output_json, _source_provenance_receipt, _write_envelope_record,
)
from world.models import Run
from world.run_schedule import resolve_run_schedule
from world.scenario import (MANAGEMENT_COVERAGE_CONTROL_SCENARIO,
                            MANAGEMENT_COVERAGE_EXPERIMENTAL_SCENARIO,
                            MAX_SUPPORTED_PERSON_COUNT, STORM_HOTEL_SCENARIO,
                            staff_roster_for_scenario)


class ProfileLongitudinalRunCommandTests(SimpleTestCase):
    @contextmanager
    def clean_capacity_provenance(self):
        source = {"data": {"commit": "fixture", "tree": "fixture-tree",
                           "worktree_clean": True, "profiler_sha256": "a" * 64},
                 "sha256": "b" * 64}
        migrations = {"data": {"database_alias": "default", "database_vendor": "mysql",
                               "history_consistent": True, "applied_migrations": [],
                               "pending_migrations": []}, "sha256": "c" * 64}
        with mock.patch(
                "world.management.commands.profile_longitudinal_run._source_provenance_receipt",
                return_value=source), \
                mock.patch(
                    "world.management.commands.profile_longitudinal_run._applied_migration_provenance_receipt",
                    return_value=migrations):
            yield

    def test_engine_profiler_reaches_the_retained_runtime_advance(self):
        runtime = EngineRuntime({
            "simulation_time": 0, "people": [], "locations": [],
            "connections": [], "activities": [], "observation_end_seconds": 1,
        })
        timings = []

        with _engine_measurement(timings):
            result = runtime.advance_one_boundary()

        self.assertTrue(result["observation_window_ended"])
        self.assertEqual(len(timings), 1)
        self.assertGreaterEqual(timings[0], 0)

    def test_semantic_output_artifact_preserves_ordered_events_and_decision_evidence(self):
        document = {
            "events": [
                {"sequence": 12, "kind": "person_arrived", "payload": {"location": "lounge"}},
                {"sequence": 13, "kind": "activity_completed", "payload": {"reason": "done"}},
            ],
            "boundaries": [{"sequence": 4, "decisions": [{
                "person": "guest-01", "packet": {"option_ids": ["rest", "eat"]},
                "answer": {"option_id": "rest"},
            }]}],
        }
        with tempfile.TemporaryDirectory() as directory:
            artifact = Path(directory) / "semantic-output-71.json"
            Command._write_exclusive(artifact, _semantic_output_json(document))

            self.assertEqual(json.loads(artifact.read_text(encoding="utf-8")), document)
            with self.assertRaisesMessage(CommandError, "refusing to overwrite existing output"):
                Command._write_exclusive(artifact, _semantic_output_json({"events": []}))
            self.assertEqual(json.loads(artifact.read_text(encoding="utf-8")), document)

    def parse(self, *args):
        return vars(Command().create_parser("manage.py", "profile_longitudinal_run")
                    .parse_args(args))

    @staticmethod
    def response(status_code, payload):
        return SimpleNamespace(status_code=status_code, json=lambda: payload)

    @staticmethod
    def scenario_configuration():
        return {
            "scenarios": [
                {"code": STORM_HOTEL_SCENARIO, "label": "Storm hotel", "default": True,
                 "person_count": None, "guest_count": None, "staff_count": 11},
                {"code": MANAGEMENT_COVERAGE_CONTROL_SCENARIO,
                 "label": "Management coverage - control", "default": False,
                 "person_count": 112, "guest_count": 100, "staff_count": 12,
                 "schedule": "Manager 06:00-18:00; deputy 18:00-06:00"},
                {"code": MANAGEMENT_COVERAGE_EXPERIMENTAL_SCENARIO,
                 "label": "Management coverage - experimental shifts", "default": False,
                 "person_count": 112, "guest_count": 100, "staff_count": 12,
                 "schedule": "Manager 08:00-20:00; deputy 20:00-08:00"},
            ],
            "profiler_scenarios": [capacity_study_configuration(MAX_SUPPORTED_PERSON_COUNT)],
            "meal_slot_capacity_values": [1, 2, 3, 4, 6],
            "meal_preparation_duration_seconds": [600, 900, 1200],
            "guest_room_cleaning_duration_seconds": [300, 600, 900],
            "reception_service_capacity_values": [1, 2],
        }

    @staticmethod
    def capacity_study_config():
        manager = "staff-manager"
        chef = "staff-head-chef"
        return {
            "guest_count": 60,
            "staff_roster": [
                {"code": manager, "job_code": "hotel_manager", "schedule_code": "day_manager",
                 "supervisor_code": None},
                {"code": "staff-security-day", "job_code": "security_officer",
                 "schedule_code": "day_security", "supervisor_code": manager},
                {"code": "staff-security-night", "job_code": "security_officer",
                 "schedule_code": "overnight_security", "supervisor_code": manager},
                {"code": chef, "job_code": "head_chef", "schedule_code": "day_head_chef",
                 "supervisor_code": manager},
                {"code": "staff-reception-day", "job_code": "receptionist",
                 "schedule_code": "day_receptionist", "supervisor_code": manager},
                {"code": "staff-reception-night", "job_code": "receptionist",
                 "schedule_code": "overnight_receptionist", "supervisor_code": manager},
                {"code": "staff-housekeeper", "job_code": "housekeeper",
                 "schedule_code": "day_housekeeper", "supervisor_code": manager},
                {"code": "staff-cook-day", "job_code": "cook", "schedule_code": "day_cook_early",
                 "supervisor_code": chef},
                {"code": "staff-cook-night", "job_code": "cook",
                 "schedule_code": "overnight_cook_early", "supervisor_code": chef},
            ],
            "schedule": {},
            "meal_slot_capacity": 4,
            "meal_preparation_seconds": 900,
            "guest_room_cleaning_seconds": 600,
            "reception_service_capacity": 1,
            "staff_room_offer_response_seconds": 900,
            "staff_room_count": 0,
            "staff_room_time_sharing_enabled": False,
            "restaurant_table_capacities": [2, 4],
        }

    @classmethod
    def capacity_people(cls, config):
        supervisor_jobs = {member["code"]: member["job_code"] for member in config["staff_roster"]}
        staff = []
        for member in config["staff_roster"]:
            supervisor_code = member["supervisor_code"]
            staff.append({
                "id": member["code"],
                "role": "staff",
                "staff_profile": {
                    "job_code": member["job_code"],
                    "reports_to": ({"id": supervisor_code,
                                    "job_code": supervisor_jobs[supervisor_code]}
                                   if supervisor_code else None),
                },
                "staff_schedule": {"shift_code": member["schedule_code"]},
            })
        guests = [{"id": f"guest-{number:03d}", "role": "guest"}
                  for number in range(1, config["guest_count"] + 1)]
        return [*staff, *guests]

    @classmethod
    def capacity_payload(cls, config, *, run_id=82, status="paused"):
        staff_counts = {}
        for member in config["staff_roster"]:
            key = (member["job_code"], member["schedule_code"])
            staff_counts[key] = staff_counts.get(key, 0) + 1
        schedule = resolve_run_schedule(config["schedule"]).model_dump(mode="json")
        return {
            "id": run_id,
            "scenario": CAPACITY_STUDY_SCENARIO,
            "selected_guest_count": config["guest_count"],
            "guest_count": config["guest_count"],
            "staff_count": len(config["staff_roster"]),
            "total_count": config["guest_count"] + len(config["staff_roster"]),
            "staff_counts_by_job_schedule": [
                {"job_code": job, "schedule_code": schedule_code, "count": count}
                for (job, schedule_code), count in sorted(staff_counts.items())
            ],
            "seed": 7,
            "provider": "scripted",
            "schedule": schedule,
            "simulation_time": 64_800,
            "clock": "18:00",
            "status": status,
            "latest_boundary": None,
            "pending_decisions": [],
            "bootstrap_ruleset": "test-ruleset",
            "people": cls.capacity_people(config),
            "meal_slot_capacity": config["meal_slot_capacity"],
            "meal_preparation_seconds": config["meal_preparation_seconds"],
            "guest_room_cleaning_seconds": config["guest_room_cleaning_seconds"],
            "staff_room_offer_response_seconds": config["staff_room_offer_response_seconds"],
            "staff_room_count": config["staff_room_count"],
            "staff_room_time_sharing_enabled": config["staff_room_time_sharing_enabled"],
            "restaurant_tables": [
                {"code": f"table-{number:03d}", "seat_capacity": capacity}
                for number, capacity in enumerate(sorted(config["restaurant_table_capacities"]), start=1)
            ],
            "reception_service": {"capacity": config["reception_service_capacity"]},
        }

    @staticmethod
    def people_for(scenario, person_count):
        staff = []
        for member in staff_roster_for_scenario(scenario):
            shift_code = STAFF_SCHEDULE_DEFINITIONS[member.schedule_code].shift.value
            staff.append({
                "role": "staff",
                "staff_profile": {"job_code": member.job_code.value},
                "staff_schedule": {"shift_code": shift_code},
            })
        return staff + [{"role": "guest"} for _ in range(person_count - len(staff))]

    def run_payload(self, scenario, *, run_id=71, person_count=112, status="paused",
                    simulation_time=64_800, observation_end_seconds=None):
        return {
            "id": run_id,
            "scenario": scenario,
            "people": self.people_for(scenario, person_count),
            "simulation_time": simulation_time,
            "clock": "18:00",
            "status": status,
            "latest_boundary": None,
            "pending_decisions": [],
            "bootstrap_ruleset": "test-ruleset",
            "observation_end_seconds": observation_end_seconds,
        }

    def profile_options(self, output_dir, *, scenario=None, person_count=112, fixed_endpoint=False,
                        include_semantic_output=False):
        args = ["--person-count", str(person_count), "--provider", "scripted", "--seed", "7",
                "--max-simulation-seconds", "300", "--wall-seconds", "60",
                "--output-dir", str(output_dir)]
        if scenario is not None:
            args.extend(["--scenario", scenario])
        if fixed_endpoint:
            args.append("--fixed-endpoint")
        if include_semantic_output:
            args.append("--include-semantic-output")
        return self.parse(*args)

    @staticmethod
    def metrics(path):
        return {"method": "GET", "path": path, "status_code": 200,
                "wall_seconds": 0.001, "response_bytes": 10}

    def test_validate_only_parses_without_profile_arguments_and_uses_only_catalog_get(self):
        options = self.parse("--validate-only", "--scenario",
                             MANAGEMENT_COVERAGE_CONTROL_SCENARIO,
                             "--person-count", "112")
        self.assertIsNone(options["provider"])
        self.assertIsNone(options["seed"])
        self.assertIsNone(options["max_simulation_seconds"])
        self.assertIsNone(options["wall_seconds"])
        self.assertIsNone(options["output_dir"])

        calls = []

        def request(_client, method, path, **kwargs):
            calls.append((method, path, kwargs.get("data")))
            self.assertEqual((method, path), ("get", "/api/scenario-configuration/?audience=tooling"))
            return (self.response(200, self.scenario_configuration()),
                    self.metrics(path))

        output = io.StringIO()
        command = Command(stdout=output)
        with mock.patch.object(Command, "_request", side_effect=request), \
                mock.patch.object(Path, "mkdir") as mkdir:
            command.handle(**options)
        mkdir.assert_not_called()

        selection = json.loads(output.getvalue())
        self.assertEqual(selection["scenario"], MANAGEMENT_COVERAGE_CONTROL_SCENARIO)
        self.assertEqual(selection["person_count"], 112)
        self.assertEqual(selection["guest_count"], 100)
        self.assertEqual(selection["staff_count"], 12)
        self.assertNotIn("run_id", selection)
        self.assertEqual(selection["advertised"]["staff_schedule"],
                         "Manager 06:00-18:00; deputy 18:00-06:00")
        self.assertEqual(len(calls), 1)

    def test_validate_only_requires_an_explicit_scenario(self):
        options = self.parse("--validate-only", "--person-count", "112")
        with mock.patch.object(Command, "_request") as request:
            with self.assertRaisesMessage(CommandError, "requires an explicit --scenario"):
                Command().handle(**options)
        request.assert_not_called()

    def test_capacity_study_validate_only_checks_catalog_with_one_get_and_no_output(self):
        with tempfile.TemporaryDirectory() as directory:
            config_path = Path(directory) / "capacity.json"
            config = self.capacity_study_config()
            config_path.write_text(json.dumps(config), encoding="utf-8")
            options = self.parse("--validate-only", "--scenario", CAPACITY_STUDY_SCENARIO,
                                 "--capacity-study-config", str(config_path))
            calls = []

            def request(_client, method, path, **kwargs):
                calls.append((method, path, kwargs.get("data")))
                return (self.response(200, self.scenario_configuration()),
                        self.metrics(path))

            output = io.StringIO()
            with mock.patch.object(Command, "_request", side_effect=request), \
                    mock.patch.object(Path, "mkdir") as mkdir:
                Command(stdout=output).handle(**options)
            selection = json.loads(output.getvalue())

        self.assertEqual(calls, [("get", "/api/scenario-configuration/", None)])
        self.assertEqual(selection["scenario"], CAPACITY_STUDY_SCENARIO)
        self.assertEqual(selection["guest_count"], 60)
        self.assertNotIn("person_count", selection["create_data"])
        self.assertEqual(selection["capacity_study"]["resolved_schedule"],
                         resolve_run_schedule({}).model_dump(mode="json"))
        mkdir.assert_not_called()

    def test_dirty_source_receipt_blocks_capacity_run_before_post(self):
        with tempfile.TemporaryDirectory() as directory:
            config = self.capacity_study_config()
            config_path = Path(directory) / "capacity.json"
            config_path.write_text(json.dumps(config), encoding="utf-8")
            output_dir = Path(directory) / "profile"
            options = self.parse(
                "--scenario", CAPACITY_STUDY_SCENARIO,
                "--capacity-study-config", str(config_path),
                "--provider", "scripted", "--seed", "7",
                "--max-simulation-seconds", "300", "--wall-seconds", "60",
                "--output-dir", str(output_dir),
            )
            calls = []

            def request(_client, method, path, **_kwargs):
                calls.append((method, path))
                self.assertEqual((method, path), ("get", "/api/scenario-configuration/"))
                return self.response(200, self.scenario_configuration()), self.metrics(path)

            def git(*args, **kwargs):
                command = args[0]
                if command[:2] == ["git", "rev-parse"] and "--verify" not in command:
                    return SimpleNamespace(stdout="commit\n")
                if command[:2] == ["git", "status"] and "--untracked-files=all" not in command:
                    return SimpleNamespace(stdout="")
                if command[:3] == ["git", "rev-parse", "--verify"]:
                    return SimpleNamespace(stdout=("tree-id\n" if command[-1].endswith("^{tree}")
                                                   else "commit-id\n"))
                if command[:2] == ["git", "status"]:
                    return SimpleNamespace(stdout=" M world/models.py\n")
                self.fail(f"unexpected source receipt command: {command}")

            with mock.patch.object(Command, "_request", side_effect=request), \
                    mock.patch("world.management.commands.profile_longitudinal_run.subprocess.run",
                               side_effect=git), \
                    mock.patch("world.management.commands.profile_longitudinal_run.MigrationExecutor") as executor:
                with self.assertRaisesMessage(CommandError, "source worktree is dirty"):
                    Command().handle(**options)
                self.assertEqual(calls, [("get", "/api/scenario-configuration/")])
                executor.assert_not_called()
                self.assertFalse((output_dir / "provenance-envelope" / "intent.json").exists())

    def test_source_receipt_records_commit_and_tree_from_a_clean_worktree(self):
        results = [
            SimpleNamespace(stdout="commit-id\n"),
            SimpleNamespace(stdout="tree-id\n"),
            SimpleNamespace(stdout=""),
        ]
        with mock.patch(
                "world.management.commands.profile_longitudinal_run.subprocess.run",
                side_effect=results) as git:
            receipt = _source_provenance_receipt()

        self.assertEqual(receipt["data"]["commit"], "commit-id")
        self.assertEqual(receipt["data"]["tree"], "tree-id")
        self.assertTrue(receipt["data"]["worktree_clean"])
        self.assertEqual(len(receipt["data"]["profiler_sha256"]), 64)
        self.assertEqual(git.call_count, 3)
        self.assertEqual(git.call_args_list[2].args[0][0:2], ["git", "status"])

    def test_capacity_study_rejects_output_root_inside_checkout_before_mkdir(self):
        with tempfile.TemporaryDirectory() as directory:
            config_path = Path(directory) / "capacity.json"
            config_path.write_text(json.dumps(self.capacity_study_config()), encoding="utf-8")
            output_dir = Path(settings.BASE_DIR) / ".test-capacity-provenance-output"
            self.assertFalse(output_dir.exists())
            options = self.parse(
                "--scenario", CAPACITY_STUDY_SCENARIO,
                "--capacity-study-config", str(config_path),
                "--provider", "scripted", "--seed", "7",
                "--max-simulation-seconds", "300", "--wall-seconds", "60",
                "--output-dir", str(output_dir),
            )
            with mock.patch.object(
                    Command, "_request",
                    return_value=(self.response(200, self.scenario_configuration()),
                                  self.metrics("/api/scenario-configuration/"))) as request, \
                    mock.patch.object(Path, "mkdir") as mkdir, \
                    mock.patch("world.management.commands.profile_longitudinal_run._source_provenance_receipt") as source:
                with self.assertRaisesMessage(CommandError, "outside the source checkout"):
                    Command().handle(**options)
            request.assert_called_once()
            mkdir.assert_not_called()
            source.assert_not_called()
            self.assertFalse(output_dir.exists())

    def test_applied_migration_receipt_is_sorted_and_digest_is_repeatable(self):
        executor = SimpleNamespace(
            loader=SimpleNamespace(
                check_consistent_history=mock.Mock(),
                graph=SimpleNamespace(leaf_nodes=mock.Mock(return_value=[("world", "0002_next")])),
            ),
            migration_plan=mock.Mock(return_value=[]),
        )
        recorder = SimpleNamespace(applied_migrations=mock.Mock(return_value={
            ("world", "0002_next"): object(),
            ("auth", "0001_initial"): object(),
        }))
        with mock.patch("world.management.commands.profile_longitudinal_run.connection",
                        SimpleNamespace(alias="default", vendor="mysql")), \
                mock.patch("world.management.commands.profile_longitudinal_run.MigrationExecutor",
                           return_value=executor), \
                mock.patch("world.management.commands.profile_longitudinal_run.MigrationRecorder",
                           return_value=recorder):
            first = _applied_migration_provenance_receipt()
            second = _applied_migration_provenance_receipt()

        self.assertEqual(first, second)
        self.assertEqual(first["data"]["applied_migrations"], [
            {"app_label": "auth", "name": "0001_initial"},
            {"app_label": "world", "name": "0002_next"},
        ])
        self.assertEqual(first["data"]["pending_migrations"], [])
        self.assertTrue(first["data"]["history_consistent"])
        executor.loader.check_consistent_history.assert_called_with(
            mock.ANY,
        )

    def test_pending_migrations_block_applied_migration_receipt(self):
        pending = SimpleNamespace(app_label="world", name="0003_pending")
        executor = SimpleNamespace(
            loader=SimpleNamespace(
                check_consistent_history=mock.Mock(),
                graph=SimpleNamespace(leaf_nodes=mock.Mock(return_value=[("world", "0003_pending")])),
            ),
            migration_plan=mock.Mock(return_value=[(pending, False)]),
        )
        recorder = SimpleNamespace(applied_migrations=mock.Mock(return_value={}))
        with mock.patch("world.management.commands.profile_longitudinal_run.connection",
                        SimpleNamespace(alias="default", vendor="mysql")), \
                mock.patch("world.management.commands.profile_longitudinal_run.MigrationExecutor",
                           return_value=executor), \
                mock.patch("world.management.commands.profile_longitudinal_run.MigrationRecorder",
                           return_value=recorder):
            with self.assertRaisesMessage(CommandError, "pending Django migrations"):
                _applied_migration_provenance_receipt()

    def test_pending_migrations_block_capacity_run_before_post(self):
        with tempfile.TemporaryDirectory() as directory:
            config_path = Path(directory) / "capacity.json"
            config_path.write_text(json.dumps(self.capacity_study_config()), encoding="utf-8")
            output_dir = Path(directory) / "profile"
            options = self.parse(
                "--scenario", CAPACITY_STUDY_SCENARIO,
                "--capacity-study-config", str(config_path),
                "--provider", "scripted", "--seed", "7",
                "--max-simulation-seconds", "300", "--wall-seconds", "60",
                "--output-dir", str(output_dir),
            )
            pending = SimpleNamespace(app_label="world", name="0003_pending")
            executor = SimpleNamespace(
                loader=SimpleNamespace(
                    check_consistent_history=mock.Mock(),
                    graph=SimpleNamespace(leaf_nodes=mock.Mock(return_value=[("world", "0003_pending")])),
                ),
                migration_plan=mock.Mock(return_value=[(pending, False)]),
            )
            recorder = SimpleNamespace(applied_migrations=mock.Mock(return_value={}))
            calls = []

            def request(_client, method, path, **_kwargs):
                calls.append((method, path))
                if method == "get" and path == "/api/scenario-configuration/":
                    return self.response(200, self.scenario_configuration()), self.metrics(path)
                self.fail(f"unexpected request with pending migrations: {method} {path}")

            with mock.patch.object(Command, "_request", side_effect=request), \
                    mock.patch(
                        "world.management.commands.profile_longitudinal_run._source_provenance_receipt",
                        return_value={"data": {}, "sha256": "source"},
                    ), \
                    mock.patch("world.management.commands.profile_longitudinal_run.connection",
                               SimpleNamespace(alias="default", vendor="mysql")), \
                    mock.patch("world.management.commands.profile_longitudinal_run.MigrationExecutor",
                               return_value=executor), \
                    mock.patch("world.management.commands.profile_longitudinal_run.MigrationRecorder",
                               return_value=recorder):
                with self.assertRaisesMessage(CommandError, "pending Django migrations"):
                    Command().handle(**options)

            self.assertEqual(calls, [("get", "/api/scenario-configuration/")])
            self.assertFalse((output_dir / "provenance-envelope" / "intent.json").exists())

    def test_inconsistent_migration_history_fails_closed(self):
        executor = SimpleNamespace(loader=SimpleNamespace(
            check_consistent_history=mock.Mock(side_effect=RuntimeError("inconsistent")),
        ))
        with mock.patch("world.management.commands.profile_longitudinal_run.connection",
                        SimpleNamespace(alias="default", vendor="mysql")), \
                mock.patch("world.management.commands.profile_longitudinal_run.MigrationExecutor",
                           return_value=executor):
            with self.assertRaisesMessage(CommandError, "migration provenance could not be verified"):
                _applied_migration_provenance_receipt()

    def test_ambiguous_create_response_keeps_intent_and_never_retries(self):
        with tempfile.TemporaryDirectory() as directory:
            config_path = Path(directory) / "capacity.json"
            config_path.write_text(json.dumps(self.capacity_study_config()), encoding="utf-8")
            output_dir = Path(directory) / "profile"
            options = self.parse(
                "--scenario", CAPACITY_STUDY_SCENARIO,
                "--capacity-study-config", str(config_path),
                "--provider", "scripted", "--seed", "7",
                "--max-simulation-seconds", "300", "--wall-seconds", "60",
                "--output-dir", str(output_dir),
            )
            calls = []

            def request(_client, method, path, **_kwargs):
                calls.append((method, path))
                if path == "/api/scenario-configuration/":
                    return self.response(200, self.scenario_configuration()), self.metrics(path)
                if method == "post" and path == "/api/runs/":
                    self.assertTrue(
                        (output_dir / "provenance-envelope" / "intent.json").is_file(),
                    )
                    return self.response(503, {"error": "synthetic ambiguous response"}), self.metrics(path)
                self.fail(f"unexpected request after ambiguous create: {method} {path}")

            with mock.patch.object(Command, "_request", side_effect=request), \
                    self.clean_capacity_provenance():
                with self.assertRaisesMessage(CommandError, "no automatic retry was attempted"):
                    Command().handle(**options)

            self.assertEqual(calls, [
                ("get", "/api/scenario-configuration/"), ("post", "/api/runs/"),
            ])
            self.assertTrue((output_dir / "provenance-envelope" / "intent.json").is_file())
            self.assertFalse((output_dir / "provenance-envelope" / "run-binding.json").exists())

    def test_provenance_record_digest_is_canonical_and_write_is_exclusive(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "intent.json"
            digest = _write_envelope_record(path, "intent", config_projection={"seed": 7})
            initial_bytes = path.read_bytes()
            document = json.loads(initial_bytes)
            recorded_digest = document.pop("record_sha256")
            self.assertEqual(recorded_digest, digest)
            self.assertEqual(
                hashlib.sha256(
                    json.dumps(document, ensure_ascii=False, allow_nan=False,
                               sort_keys=True, separators=(",", ":")).encode("utf-8")
                ).hexdigest(),
                digest,
            )
            with self.assertRaisesMessage(CommandError, "refusing to overwrite existing"):
                _write_envelope_record(path, "intent", config_projection={"seed": 8})
            self.assertEqual(path.read_bytes(), initial_bytes)

    def test_capacity_study_requires_config_and_rejects_person_count_before_get(self):
        with mock.patch.object(Command, "_request") as request:
            options = self.parse("--scenario", CAPACITY_STUDY_SCENARIO)
            with self.assertRaisesMessage(CommandError, "requires --capacity-study-config"):
                Command().handle(**options)
            options = self.parse("--scenario", CAPACITY_STUDY_SCENARIO,
                                 "--person-count", "69", "--capacity-study-config", "unused.json")
            with self.assertRaisesMessage(CommandError, "--person-count is not accepted"):
                Command().handle(**options)
        request.assert_not_called()

    def test_ordinary_scenario_still_requires_person_count_when_argument_is_omitted(self):
        options = self.parse("--validate-only", "--scenario", STORM_HOTEL_SCENARIO)
        with mock.patch.object(Command, "_request") as request:
            with self.assertRaisesMessage(CommandError, "require --person-count"):
                Command().handle(**options)
        request.assert_not_called()

    def test_capacity_study_response_verification_checks_guest_roster_schedule_and_settings(self):
        command = Command()
        config = self.capacity_study_config()
        with mock.patch.object(
                Command, "_request",
                return_value=(self.response(200, self.scenario_configuration()),
                              self.metrics("/api/scenario-configuration/"))):
            selection, _metrics = command._resolve_capacity_study_selection(
                mock.sentinel.client, config,
            )
        payload = self.capacity_payload(config)
        observation = command._verify_capacity_study_observation(
            82, payload, selection, 7, "scripted", "synthetic run detail",
        )
        self.assertEqual(observation["guest_count"], 60)
        self.assertEqual(observation["verification_status"], "verified")
        observation_text = json.dumps(observation)
        self.assertTrue(observation["staff_reporting_counts"])
        self.assertFalse(any(member["code"] in observation_text
                             for member in config["staff_roster"]))

        payload["reception_service"]["capacity"] = 2
        with self.assertRaisesMessage(CommandError, "mismatched reception_service_capacity"):
            command._verify_capacity_study_observation(
                82, payload, selection, 7, "scripted", "synthetic run detail",
            )

    def test_capacity_study_initial_detail_mismatch_stops_before_profile_action(self):
        with tempfile.TemporaryDirectory() as directory:
            config = self.capacity_study_config()
            config_path = Path(directory) / "capacity.json"
            config_path.write_text(json.dumps(config), encoding="utf-8")
            output_dir = Path(directory) / "profile"
            options = self.parse(
                "--scenario", CAPACITY_STUDY_SCENARIO,
                "--capacity-study-config", str(config_path),
                "--provider", "scripted", "--seed", "7",
                "--max-simulation-seconds", "300", "--wall-seconds", "60",
                "--output-dir", str(output_dir),
            )
            created = self.capacity_payload(config)
            detail = self.capacity_payload(config)
            detail["guest_room_cleaning_seconds"] = 300
            calls = []

            def request(_client, method, path, **kwargs):
                calls.append((method, path))
                if path.split("?", 1)[0] == "/api/scenario-configuration/":
                    payload = self.scenario_configuration()
                elif method == "post" and path == "/api/runs/":
                    payload = created
                elif method == "get" and path == "/api/runs/82/":
                    payload = detail
                else:
                    self.fail(f"unexpected request after config mismatch: {method} {path}")
                return self.response(201 if method == "post" else 200, payload), self.metrics(path)

            with mock.patch.object(Command, "_request", side_effect=request), \
                    mock.patch.object(Run.objects, "get") as get_run, \
                    self.clean_capacity_provenance():
                with self.assertRaisesMessage(CommandError, "mismatched guest_room_cleaning_seconds"):
                    Command().handle(**options)
                self.assertFalse(
                    (output_dir / "provenance-envelope" / "run-binding.json").exists(),
                )

        get_run.assert_not_called()
        self.assertFalse(any(path.endswith(("/resolve/", "/advance/")) for _, path in calls))

    def test_capacity_study_orm_roster_mismatch_stops_before_profile_action(self):
        class Rows(list):
            def select_related(self, *_args):
                return self

            def order_by(self, *_args):
                return sorted(self, key=lambda person: person.code)

        class Tables:
            def __init__(self, capacities):
                self.capacities = capacities

            def order_by(self, *_args):
                return self

            def values_list(self, _field, flat=False):
                self.assert_flat = flat
                return self.capacities

        config = self.capacity_study_config()
        manager = next(member["code"] for member in config["staff_roster"]
                       if member["job_code"] == "hotel_manager")
        supervisor_jobs = {member["code"]: member["job_code"]
                           for member in config["staff_roster"]}
        for mismatch in ("code", "schedule", "supervisor"):
            with self.subTest(mismatch=mismatch), tempfile.TemporaryDirectory() as directory:
                config_path = Path(directory) / "capacity.json"
                config_path.write_text(json.dumps(config), encoding="utf-8")
                output_dir = Path(directory) / "profile"
                options = self.parse(
                    "--scenario", CAPACITY_STUDY_SCENARIO,
                    "--capacity-study-config", str(config_path),
                    "--provider", "scripted", "--seed", "7",
                    "--max-simulation-seconds", "300", "--wall-seconds", "60",
                    "--output-dir", str(output_dir),
                )
                payload = self.capacity_payload(config)
                people = []
                for member in config["staff_roster"]:
                    code = member["code"]
                    schedule_code = member["schedule_code"]
                    supervisor_code = member["supervisor_code"]
                    if code == "staff-security-day":
                        if mismatch == "code":
                            code = "staff-security-day-mismatch"
                        elif mismatch == "schedule":
                            schedule_code = "overnight_security"
                    if mismatch == "supervisor" and code == "staff-cook-day":
                        supervisor_code = manager
                    people.append(SimpleNamespace(
                        role="staff", code=code, job_code=member["job_code"],
                        staff_schedule_code=schedule_code,
                        supervisor_id=1 if supervisor_code else None,
                        supervisor=(SimpleNamespace(
                            code=supervisor_code, job_code=supervisor_jobs[supervisor_code],
                        ) if supervisor_code else None),
                    ))
                people.extend(SimpleNamespace(role="guest", code=f"guest-{number:03d}")
                              for number in range(1, config["guest_count"] + 1))
                run = SimpleNamespace(
                    scenario=CAPACITY_STUDY_SCENARIO, guest_count=config["guest_count"], seed=7,
                    provider_attempt_contract_version=None,
                    provider="scripted", schedule=resolve_run_schedule({}).model_dump(mode="json"),
                    meal_slot_capacity=config["meal_slot_capacity"],
                    meal_preparation_seconds=config["meal_preparation_seconds"],
                    guest_room_cleaning_seconds=config["guest_room_cleaning_seconds"],
                    reception_service_capacity=config["reception_service_capacity"],
                    staff_room_offer_response_seconds=config["staff_room_offer_response_seconds"],
                    staff_room_count=config["staff_room_count"],
                    staff_room_time_sharing_enabled=config["staff_room_time_sharing_enabled"],
                    restaurant_tables=Tables(sorted(config["restaurant_table_capacities"])),
                    people=Rows(people),
                )
                calls = []

                def request(_client, method, path, **kwargs):
                    calls.append((method, path))
                    if path.split("?", 1)[0] == "/api/scenario-configuration/":
                        result = self.scenario_configuration()
                    elif path in ("/api/runs/", "/api/runs/82/"):
                        result = payload
                    else:
                        self.fail(f"unexpected request after ORM mismatch: {method} {path}")
                    return self.response(201 if method == "post" else 200, result), self.metrics(path)

                with mock.patch.object(Command, "_request", side_effect=request), \
                        mock.patch.object(Run.objects, "get", return_value=run), \
                        self.clean_capacity_provenance():
                    with self.assertRaisesMessage(CommandError, "mismatched typed roster"):
                        Command().handle(**options)

                self.assertFalse(
                    (output_dir / "provenance-envelope" / "run-binding.json").exists(),
                )
                self.assertFalse(any(path.endswith(("/resolve/", "/advance/"))
                                     for _, path in calls))
                self.assertFalse((output_dir / "summary-82.json").exists())

    def test_capacity_study_saved_summary_contains_no_staff_or_supervisor_codes(self):
        class Rows(list):
            def select_related(self, *_args):
                return self

            def order_by(self, *_args):
                return sorted(self, key=lambda person: person.code)

        class Tables:
            def __init__(self, capacities):
                self.capacities = capacities

            def order_by(self, *_args):
                return self

            def values_list(self, _field, flat=False):
                self.assert_flat = flat
                return self.capacities

        with tempfile.TemporaryDirectory() as directory:
            config = self.capacity_study_config()
            config_path = Path(directory) / "capacity.json"
            config_path.write_text(json.dumps(config), encoding="utf-8")
            output_dir = Path(directory) / "profile"
            options = self.parse(
                "--scenario", CAPACITY_STUDY_SCENARIO,
                "--capacity-study-config", str(config_path),
                "--provider", "scripted", "--seed", "7",
                "--max-simulation-seconds", "300", "--wall-seconds", "60",
                "--output-dir", str(output_dir),
            )
            payload = self.capacity_payload(config)
            supervisor_jobs = {member["code"]: member["job_code"]
                               for member in config["staff_roster"]}
            staff_people = []
            for member in config["staff_roster"]:
                supervisor_code = member["supervisor_code"]
                staff_people.append(SimpleNamespace(
                    role="staff", code=member["code"], job_code=member["job_code"],
                    staff_schedule_code=member["schedule_code"],
                    supervisor_id=1 if supervisor_code else None,
                    supervisor=(SimpleNamespace(
                        code=supervisor_code, job_code=supervisor_jobs[supervisor_code],
                    )
                                if supervisor_code else None),
                ))
            guest_people = [
                SimpleNamespace(role="guest", code=f"guest-{number:03d}")
                for number in range(1, config["guest_count"] + 1)
            ]
            run = SimpleNamespace(
                scenario=CAPACITY_STUDY_SCENARIO, guest_count=config["guest_count"], seed=7,
                provider_attempt_contract_version=None,
                provider="scripted", schedule=resolve_run_schedule({}).model_dump(mode="json"),
                meal_slot_capacity=config["meal_slot_capacity"],
                meal_preparation_seconds=config["meal_preparation_seconds"],
                guest_room_cleaning_seconds=config["guest_room_cleaning_seconds"],
                reception_service_capacity=config["reception_service_capacity"],
                staff_room_offer_response_seconds=config["staff_room_offer_response_seconds"],
                staff_room_count=config["staff_room_count"],
                staff_room_time_sharing_enabled=config["staff_room_time_sharing_enabled"],
                restaurant_tables=Tables(sorted(config["restaurant_table_capacities"])),
                people=Rows([*staff_people, *guest_people]),
                bootstrap_ruleset="test-ruleset",
            )
            calls = []

            def request(_client, method, path, **kwargs):
                calls.append((method, path))
                if path.split("?", 1)[0] == "/api/scenario-configuration/":
                    result = self.scenario_configuration()
                elif method == "post" and path == "/api/runs/":
                    intent_path = output_dir / "provenance-envelope" / "intent.json"
                    self.assertTrue(
                        intent_path.is_file(),
                        "capacity-study intent must be durable before the Run-create POST",
                    )
                    intent_text = intent_path.read_text(encoding="utf-8")
                    self.assertNotIn("staff-manager", intent_text)
                    self.assertNotIn("staff-cook-day", intent_text)
                    result = payload
                elif method == "get" and path == "/api/runs/82/":
                    self.assertFalse(
                        (output_dir / "provenance-envelope" / "run-binding.json").exists(),
                        "Run binding must wait for the initial detail and ORM checks",
                    )
                    result = payload
                elif method == "post" and path == "/api/runs/82/advance/":
                    binding_path = output_dir / "provenance-envelope" / "run-binding.json"
                    self.assertTrue(
                        binding_path.is_file(),
                        "verified Run binding must be durable before the first profile action",
                    )
                    result = {"error": "synthetic profile-action stop"}
                else:
                    self.fail(f"unexpected API request while building synthetic summary: {method} {path}")
                status_code = 201 if path == "/api/runs/" else (
                    400 if path.endswith("/advance/") else 200
                )
                return self.response(status_code, result), self.metrics(path)

            clock = SimpleNamespace(
                monotonic=mock.Mock(side_effect=(100.0, 101.0, 161.0)),
                perf_counter=mock.Mock(return_value=10.0),
                process_time=mock.Mock(return_value=5.0),
            )
            with mock.patch.object(Command, "_request", side_effect=request), \
                    mock.patch.object(Run.objects, "get", return_value=run), \
                    self.clean_capacity_provenance(), \
                    mock.patch("world.management.commands.profile_longitudinal_run.time", clock):
                Command().handle(**options)

            summary_text = (output_dir / "summary-82.json").read_text(encoding="utf-8")
            summary = json.loads(summary_text)
            intent_text = (output_dir / "provenance-envelope" / "intent.json").read_text(
                encoding="utf-8",
            )
            binding_text = (output_dir / "provenance-envelope" / "run-binding.json").read_text(
                encoding="utf-8",
            )

        for member in config["staff_roster"]:
            self.assertNotIn(member["code"], summary_text)
            if member["supervisor_code"] is not None:
                self.assertNotIn(member["supervisor_code"], summary_text)
        for member in config["staff_roster"]:
            self.assertNotIn(member["code"], intent_text)
            self.assertNotIn(member["code"], binding_text)
            if member["supervisor_code"] is not None:
                self.assertNotIn(member["supervisor_code"], intent_text)
                self.assertNotIn(member["supervisor_code"], binding_text)
        intent = json.loads(intent_text)
        binding = json.loads(binding_text)
        self.assertEqual(intent["record_type"], "intent")
        self.assertEqual(binding["record_type"], "run-binding")
        self.assertEqual(binding["intent_sha256"], intent["record_sha256"])
        self.assertEqual(binding["verification_status"], "verified")
        self.assertEqual(binding["run_projection"]["run_id"], 82)
        persisted = summary["scenario_selection"]["persisted"]
        self.assertEqual(persisted["verification_status"], "verified")
        self.assertEqual(persisted["staff_count"], len(config["staff_roster"]))
        self.assertEqual(persisted["staff_schedule_counts"],
                         summary["scenario_selection"]["expected_staff_schedule_counts"])
        self.assertTrue(persisted["staff_reporting_counts"])
        self.assertTrue(any(path.endswith("/advance/") for _, path in calls))

    def test_ordinary_hundred_person_selection_is_not_an_unsupported_80_20_roster(self):
        options = self.parse("--validate-only", "--scenario", STORM_HOTEL_SCENARIO,
                             "--person-count", "100")
        output = io.StringIO()
        command = Command(stdout=output)
        with mock.patch.object(
                Command, "_request",
                return_value=(self.response(200, self.scenario_configuration()),
                              self.metrics("/api/scenario-configuration/"))) as request:
            command.handle(**options)

        request.assert_called_once()
        selection = json.loads(output.getvalue())
        self.assertEqual((selection["guest_count"], selection["staff_count"]), (89, 11))
        self.assertNotEqual((selection["guest_count"], selection["staff_count"]), (80, 20))

    def test_unsupported_or_incompatible_selection_stops_before_output_or_run_creation(self):
        cases = (
            ("staff_80_guest_20", 100, "not supported"),
            (MANAGEMENT_COVERAGE_CONTROL_SCENARIO, 100, "exactly 112"),
        )
        for scenario, count, message in cases:
            with self.subTest(scenario=scenario, count=count), tempfile.TemporaryDirectory() as directory:
                output_dir = Path(directory) / "profile-output"
                options = self.profile_options(output_dir, scenario=scenario, person_count=count)
                calls = []

                def request(_client, method, path, **kwargs):
                    calls.append((method, path))
                    return (self.response(200, self.scenario_configuration()),
                            self.metrics(path))

                with mock.patch.object(Command, "_request", side_effect=request):
                    with self.assertRaisesMessage(CommandError, message):
                        Command().handle(**options)
                self.assertEqual(calls, [("get", "/api/scenario-configuration/?audience=tooling")])
                self.assertFalse(output_dir.exists())

    def test_explicit_empty_scenario_is_rejected_before_output_or_run_creation(self):
        with tempfile.TemporaryDirectory() as directory:
            output_dir = Path(directory) / "profile-output"
            options = self.profile_options(output_dir, scenario="", person_count=112)
            calls = []

            def request(_client, method, path, **kwargs):
                calls.append((method, path))
                if method == "get" and path.split("?", 1)[0] == "/api/scenario-configuration/":
                    return self.response(200, self.scenario_configuration()), self.metrics(path)
                return self.response(400, {}), self.metrics(path)

            error = None
            with mock.patch.object(Command, "_request", side_effect=request):
                try:
                    Command().handle(**options)
                except CommandError as caught:
                    error = caught

            self.assertEqual(calls, [("get", "/api/scenario-configuration/?audience=tooling")])
            self.assertFalse(output_dir.exists())
            self.assertIsInstance(error, CommandError)
            self.assertEqual(str(error), "scenario '' is not supported by this profiler revision")

    def test_advertised_shift_schedule_mismatch_stops_before_output_or_run_creation(self):
        with tempfile.TemporaryDirectory() as directory:
            output_dir = Path(directory) / "profile-output"
            options = self.profile_options(
                output_dir, scenario=MANAGEMENT_COVERAGE_CONTROL_SCENARIO, person_count=112,
            )
            configuration = self.scenario_configuration()
            control = next(item for item in configuration["scenarios"]
                           if item["code"] == MANAGEMENT_COVERAGE_CONTROL_SCENARIO)
            control["schedule"] = "Manager 08:00-20:00; deputy 20:00-08:00"
            calls = []

            def request(_client, method, path, **kwargs):
                calls.append((method, path))
                return self.response(200, configuration), self.metrics(path)

            with mock.patch.object(Command, "_request", side_effect=request), \
                    mock.patch.object(Path, "mkdir") as mkdir:
                with self.assertRaisesMessage(
                        CommandError, "advertised staff schedule does not match"):
                    Command().handle(**options)

            mkdir.assert_not_called()
            self.assertEqual(calls, [("get", "/api/scenario-configuration/?audience=tooling")])

    def exercise_profile(self, *, scenario, person_count, requested_scenario, output_dir,
                         fixed_endpoint=False, include_semantic_output=False):
        options = self.profile_options(output_dir,
                                       scenario=requested_scenario, person_count=person_count,
                                       fixed_endpoint=fixed_endpoint,
                                       include_semantic_output=include_semantic_output)
        endpoint = 64_800 + 300 if fixed_endpoint else None
        created = self.run_payload(scenario, person_count=person_count,
                                   observation_end_seconds=endpoint)
        detail_initial = self.run_payload(scenario, person_count=person_count,
                                          observation_end_seconds=endpoint)
        detail_complete = self.run_payload(scenario, person_count=person_count,
                                           status="complete", observation_end_seconds=endpoint)
        run = Run(
            pk=71, simulation_time=64_800, scenario=scenario, seed=7,
            status=Run.Status.PAUSED,
            meal_slot_capacity=1, meal_preparation_seconds=600,
            bootstrap_ruleset="test-ruleset",
        )
        run.refresh_from_db = mock.Mock()
        semantic_document = {
            "events": [
                {"sequence": 12, "kind": "person_arrived", "payload": {"location": "lounge"}},
                {"sequence": 13, "kind": "activity_completed", "payload": {"reason": "done"}},
            ],
            "boundaries": [{"sequence": 4, "decisions": [{
                "person": "guest-01", "packet": {"option_ids": ["rest", "eat"]},
                "answer": {"option_id": "rest"},
            }]}],
        }
        calls = []
        summaries = {}
        detail_reads = 0

        def request(_client, method, path, **kwargs):
            nonlocal detail_reads
            calls.append((method, path, kwargs.get("data")))
            if path.split("?", 1)[0] == "/api/scenario-configuration/":
                return self.response(200, self.scenario_configuration()), self.metrics(path)
            if method == "post" and path == "/api/runs/":
                return self.response(201, created), self.metrics(path)
            if method == "get" and path == "/api/runs/71/":
                detail_reads += 1
                payload = detail_initial if detail_reads == 1 else detail_complete
                return self.response(200, payload), self.metrics(path)
            if method == "post" and path == "/api/runs/71/advance/":
                return self.response(200, {"no_future_work": True}), self.metrics(path)
            if method == "get" and path == "/api/runs/":
                return self.response(200, {"runs": []}), self.metrics(path)
            self.fail(f"unexpected API request: {method} {path}")

        def write_summary(path, text):
            summaries[Path(path).name] = text

        output = io.StringIO()
        command = Command(stdout=output)
        with (
            mock.patch.object(Command, "_request", side_effect=request),
            mock.patch.object(Command, "_write_exclusive", side_effect=write_summary),
            mock.patch("world.management.commands.profile_longitudinal_run._event_counts",
                       return_value=({}, 0)),
            mock.patch("world.management.commands.profile_longitudinal_run._history_size",
                       return_value={"total_rows": 0}),
            mock.patch("world.management.commands.profile_longitudinal_run._memory_reading",
                       return_value={"metric": "test", "value": 0}),
            mock.patch("world.management.commands.profile_longitudinal_run._semantic_output_document",
                       return_value=semantic_document),
            mock.patch.object(Run.objects, "get", return_value=run),
        ):
            command.handle(**options)
        metadata = json.loads(summaries["summary-71.json"])
        return calls, metadata, summaries

    def test_explicit_scenario_reaches_run_request_and_persisted_profile_metadata(self):
        with tempfile.TemporaryDirectory() as directory:
            calls, metadata, _artifacts = self.exercise_profile(
                scenario=MANAGEMENT_COVERAGE_EXPERIMENTAL_SCENARIO,
                person_count=112,
                requested_scenario=MANAGEMENT_COVERAGE_EXPERIMENTAL_SCENARIO,
                output_dir=Path(directory) / "output",
            )
        create_call = next(call for call in calls if call[1] == "/api/runs/")
        self.assertEqual(create_call[2]["scenario"], MANAGEMENT_COVERAGE_EXPERIMENTAL_SCENARIO)
        self.assertEqual(metadata["scenario"], MANAGEMENT_COVERAGE_EXPERIMENTAL_SCENARIO)
        self.assertEqual(metadata["scenario_selection"]["selected_code"],
                         MANAGEMENT_COVERAGE_EXPERIMENTAL_SCENARIO)
        self.assertEqual(metadata["scenario_selection"]["persisted"]["guest_count"], 100)
        self.assertEqual(metadata["scenario_selection"]["persisted"]["staff_count"], 12)
        self.assertIsNone(metadata["semantic_output_file"])
        self.assertEqual(metadata["scenario_selection"]["advertised"]["staff_schedule"],
                         "Manager 08:00-20:00; deputy 20:00-08:00")
        actual_schedules = metadata["scenario_selection"]["persisted"]["staff_schedule_counts"]
        self.assertTrue(any(item["shift_code"] == "coverage_day" for item in actual_schedules))
        self.assertTrue(any(item["shift_code"] == "coverage_overnight"
                            for item in actual_schedules))

    def test_profile_opt_in_writes_full_semantic_output_artifact(self):
        with tempfile.TemporaryDirectory() as directory:
            _calls, metadata, artifacts = self.exercise_profile(
                scenario=STORM_HOTEL_SCENARIO,
                person_count=12,
                requested_scenario=None,
                output_dir=Path(directory) / "output",
                include_semantic_output=True,
            )

        self.assertEqual(metadata["semantic_output_file"], "semantic-output-71.json")
        self.assertIn("semantic-output-71.json", artifacts)
        artifact = json.loads(artifacts["semantic-output-71.json"])
        self.assertEqual([event["sequence"] for event in artifact["events"]], [12, 13])
        self.assertEqual(artifact["events"][0]["payload"], {"location": "lounge"})
        self.assertEqual(artifact["boundaries"][0]["decisions"][0]["answer"],
                         {"option_id": "rest"})

    def test_fixed_endpoint_is_sent_and_verified_as_run_observation_end(self):
        with tempfile.TemporaryDirectory() as directory:
            calls, metadata, _artifacts = self.exercise_profile(
                scenario=MANAGEMENT_COVERAGE_CONTROL_SCENARIO,
                person_count=112,
                requested_scenario=MANAGEMENT_COVERAGE_CONTROL_SCENARIO,
                output_dir=Path(directory) / "profile-output",
                fixed_endpoint=True,
            )

        create = next(data for method, path, data in calls
                      if method == "post" and path == "/api/runs/")
        self.assertEqual(create["observation_end_seconds"], 65_100)
        self.assertTrue(metadata["fixed_endpoint"])
        self.assertEqual(metadata["observation_end_seconds"], 65_100)

    def test_omitted_scenario_is_sent_as_explicit_ordinary_default(self):
        with tempfile.TemporaryDirectory() as directory:
            calls, metadata, _artifacts = self.exercise_profile(
                scenario=STORM_HOTEL_SCENARIO, person_count=12, requested_scenario=None,
                output_dir=Path(directory) / "output",
            )
        create_call = next(call for call in calls if call[1] == "/api/runs/")
        self.assertEqual(create_call[2]["scenario"], STORM_HOTEL_SCENARIO)
        self.assertIsNone(metadata["scenario_selection"]["requested_code"])
        self.assertEqual(metadata["scenario_selection"]["selected_code"], STORM_HOTEL_SCENARIO)
        self.assertEqual(metadata["scenario_selection"]["persisted"]["guest_count"], 1)
        self.assertEqual(metadata["scenario_selection"]["persisted"]["staff_count"], 11)

    def test_persisted_mismatch_fails_before_any_profile_action(self):
        scenario_mismatch = self.run_payload(MANAGEMENT_COVERAGE_EXPERIMENTAL_SCENARIO)
        roster_mismatch = self.run_payload(MANAGEMENT_COVERAGE_CONTROL_SCENARIO)
        roster_mismatch["people"].pop()
        schedule_mismatch = self.run_payload(MANAGEMENT_COVERAGE_CONTROL_SCENARIO)
        manager = next(person for person in schedule_mismatch["people"]
                       if (person.get("staff_profile") or {}).get("job_code") == "hotel_manager")
        manager["staff_schedule"]["shift_code"] = "coverage_day"
        cases = (
            (scenario_mismatch, "initial persisted run detail does not match the selected scenario"),
            (roster_mismatch, "initial persisted run detail has a different roster"),
            (schedule_mismatch, "initial persisted run detail has a different staff schedule"),
        )
        for detail, expected_message in cases:
            with self.subTest(expected_message=expected_message), tempfile.TemporaryDirectory() as directory:
                output_dir = Path(directory) / "output"
                options = self.profile_options(
                    output_dir, scenario=MANAGEMENT_COVERAGE_CONTROL_SCENARIO, person_count=112,
                )
                created = self.run_payload(MANAGEMENT_COVERAGE_CONTROL_SCENARIO)
                calls = []

                def request(_client, method, path, **kwargs):
                    calls.append((method, path))
                    if path.split("?", 1)[0] == "/api/scenario-configuration/":
                        payload = self.scenario_configuration()
                    elif method == "post" and path == "/api/runs/":
                        return self.response(201, created), self.metrics(path)
                    elif method == "get" and path == "/api/runs/71/":
                        payload = detail
                    else:
                        self.fail(f"unexpected API request after mismatched detail: {method} {path}")
                    return self.response(200, payload), self.metrics(path)

                with mock.patch.object(Command, "_request", side_effect=request), \
                        mock.patch.object(Run.objects, "get") as get_run:
                    with self.assertRaisesMessage(CommandError, expected_message):
                        Command().handle(**options)

                get_run.assert_not_called()
                self.assertEqual([path for _method, path in calls].count("/api/runs/"), 1)
                self.assertFalse(any(path.endswith(("/resolve/", "/advance/", "/pause/"))
                                    for _method, path in calls))

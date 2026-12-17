import io
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
from unittest import mock

from django.core.management.base import CommandError
from django.test import SimpleTestCase

from world.codex import STAFF_SCHEDULE_DEFINITIONS
from world.engine import EngineRuntime
from world.management.commands.profile_longitudinal_run import (
    Command, _engine_measurement, _semantic_output_json,
)
from world.models import Run
from world.scenario import (MANAGEMENT_COVERAGE_CONTROL_SCENARIO,
                            MANAGEMENT_COVERAGE_EXPERIMENTAL_SCENARIO,
                            STORM_HOTEL_SCENARIO, staff_roster_for_scenario)


class ProfileLongitudinalRunCommandTests(SimpleTestCase):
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
            self.assertEqual((method, path), ("get", "/api/scenario-configuration/"))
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
                self.assertEqual(calls, [("get", "/api/scenario-configuration/")])
                self.assertFalse(output_dir.exists())

    def test_explicit_empty_scenario_is_rejected_before_output_or_run_creation(self):
        with tempfile.TemporaryDirectory() as directory:
            output_dir = Path(directory) / "profile-output"
            options = self.profile_options(output_dir, scenario="", person_count=112)
            calls = []

            def request(_client, method, path, **kwargs):
                calls.append((method, path))
                if (method, path) == ("get", "/api/scenario-configuration/"):
                    return self.response(200, self.scenario_configuration()), self.metrics(path)
                return self.response(400, {}), self.metrics(path)

            error = None
            with mock.patch.object(Command, "_request", side_effect=request):
                try:
                    Command().handle(**options)
                except CommandError as caught:
                    error = caught

            self.assertEqual(calls, [("get", "/api/scenario-configuration/")])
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
            self.assertEqual(calls, [("get", "/api/scenario-configuration/")])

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
            if path == "/api/scenario-configuration/":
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
                    if path == "/api/scenario-configuration/":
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

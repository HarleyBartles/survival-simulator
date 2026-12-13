import asyncio
import json
from pathlib import Path
import shutil
import tempfile
import threading
import time
import warnings
from io import StringIO
from unittest import mock

from django.core.management import call_command
from django.test import SimpleTestCase, override_settings

from world.codex import ChoiceAnswer
from world.decision import DecisionError, SystemOneWithJevFallback
from world.test_decision import packet


class ProviderFallbackHookTests(SimpleTestCase):
    def test_jev_provider_initialization_failure_is_recorded_without_a_hosted_request(self):
        decision_packet = packet()
        hosted_requests = []

        class LocalProvider:
            name = "system_one"
            model = "d1:3b"

            async def choose(self, _packet):
                raise DecisionError("local_unavailable", "private local failure")

        def initialize_hosted_provider():
            raise DecisionError("authentication", "missing hosted credentials")

        chooser = SystemOneWithJevFallback(
            local_provider=LocalProvider(),
            hosted_factory=initialize_hosted_provider,
            deadline_seconds=2,
        )
        with mock.patch("world.decision.schedule_provider_fallback_diagnostic") as schedule:
            with self.assertRaises(DecisionError) as raised:
                asyncio.run(chooser.choose(decision_packet))

        attempts = raised.exception.provider_evidence["attempts"]
        self.assertEqual([attempt["provider"] for attempt in attempts], ["system_one", "jev"])
        self.assertEqual(attempts[-1]["outcome"], "unavailable")
        self.assertEqual(hosted_requests, [])
        schedule.assert_called_once_with(decision_packet, raised.exception.provider_evidence, None)

    def test_jev_fallback_answer_is_scheduled_once_after_the_provider_chain(self):
        decision_packet = packet()

        class LocalProvider:
            name = "system_one"
            model = "d1:3b"

            async def choose(self, _packet):
                raise DecisionError("local_context_limit", "private provider error")

        class HostedProvider:
            name = "jev"
            model = "jev-latest"

            async def choose(self, received):
                return ChoiceAnswer(
                    request_id=received.request_id,
                    option_id=received.options[0].id,
                    provider="jev",
                    model=self.model,
                ), {}

        chooser = SystemOneWithJevFallback(
            local_provider=LocalProvider(),
            hosted_provider=HostedProvider(),
            deadline_seconds=2,
        )
        with mock.patch("world.decision.schedule_provider_fallback_diagnostic") as write:
            answer, evidence = asyncio.run(chooser.choose(decision_packet))

        self.assertEqual(answer.provider, "jev")
        self.assertEqual(evidence["winner"]["provider"], "jev")
        write.assert_called_once_with(decision_packet, evidence, answer)

    def test_completed_fallback_is_persisted_by_background_writer(self):
        import world.provider_diagnostics as diagnostics_module

        decision_packet = packet()

        class LocalProvider:
            model = "d1:3b"

            async def choose(self, _packet):
                raise DecisionError("local_context_limit", "private detail", retryable=True)

        class HostedProvider:
            model = "jev-latest"

            async def choose(self, received):
                return ChoiceAnswer(
                    request_id=received.request_id,
                    option_id=received.options[0].id,
                    provider="jev",
                    model=self.model,
                ), {}

        chooser = SystemOneWithJevFallback(
            local_provider=LocalProvider(),
            hosted_provider=HostedProvider(),
            deadline_seconds=2,
        )
        with tempfile.TemporaryDirectory() as directory, override_settings(BASE_DIR=Path(directory)):
            with mock.patch.object(diagnostics_module, "_default_diagnostics", None):
                try:
                    answer, evidence = asyncio.run(chooser.choose(decision_packet))
                    diagnostics_module._diagnostic_queue.join()
                    log_path = Path(directory) / ".local" / "diagnostics" / "provider-fallbacks.jsonl"
                    entries = diagnostics_module.read_recent_provider_fallback_diagnostics(path=log_path)
                finally:
                    writer = diagnostics_module._default_diagnostics
                    if writer is not None:
                        writer.close()
                    diagnostics_module._default_diagnostics = None

        self.assertEqual(answer.provider, "jev")
        self.assertEqual(evidence["winner"]["provider"], "jev")
        self.assertEqual(len(entries), 1)
        self.assertEqual(
            [attempt["provider"] for attempt in entries[0]["provider_attempts"]],
            ["system_one", "system_one", "jev"],
        )
        self.assertEqual(entries[0]["event_type"], "jev_fallback_answered")

    def test_slow_diagnostic_writer_cannot_consume_outer_deadline_or_block_loop(self):
        decision_packet = packet()

        class LocalProvider:
            name = "system_one"
            model = "d1:3b"

            async def choose(self, _packet):
                raise DecisionError("local_context_limit", "private provider error")

        class HostedProvider:
            name = "jev"
            model = "jev-latest"

            async def choose(self, received):
                return ChoiceAnswer(
                    request_id=received.request_id,
                    option_id=received.options[0].id,
                    provider="jev",
                    model=self.model,
                ), {}

        chooser = SystemOneWithJevFallback(
            local_provider=LocalProvider(),
            hosted_provider=HostedProvider(),
            deadline_seconds=0.01,
        )
        writer_started = threading.Event()
        writer_finished = threading.Event()

        def slow_writer(_entry):
            writer_started.set()
            time.sleep(0.15)
            writer_finished.set()

        async def choose_with_concurrent_heartbeat():
            started = time.perf_counter()

            async def heartbeat():
                await asyncio.sleep(0.005)
                return time.perf_counter() - started

            heartbeat_task = asyncio.create_task(heartbeat())
            result = await asyncio.wait_for(chooser.choose(decision_packet), timeout=0.05)
            return result, await heartbeat_task

        decision_started = time.perf_counter()
        with mock.patch("world.provider_diagnostics._write_provider_fallback_entry", side_effect=slow_writer):
            (answer, evidence), heartbeat_elapsed = asyncio.run(choose_with_concurrent_heartbeat())
            decision_elapsed = time.perf_counter() - decision_started
            self.assertTrue(writer_started.wait(1))
            self.assertFalse(writer_finished.is_set())
            self.assertTrue(writer_finished.wait(1))

        self.assertEqual(answer.provider, "jev")
        self.assertEqual(evidence["winner"]["provider"], "jev")
        self.assertLess(heartbeat_elapsed, 0.03)
        self.assertLess(decision_elapsed, 0.05)

    def test_full_diagnostic_queue_drops_record_without_failing_schedule(self):
        import queue

        from world.provider_diagnostics import schedule_provider_fallback_diagnostic

        decision_packet = packet()
        evidence = {
            "requested_provider": "system_one",
            "attempts": [
                {"provider": "system_one", "model": "d1:3b", "outcome": "context_limit",
                 "elapsed_ms": 1, "usage": None, "error_code": None},
                {"provider": "jev", "model": "jev-latest", "outcome": "answered",
                 "elapsed_ms": 1, "usage": None, "error_code": None},
            ],
            "winner": {"provider": "jev", "model": "jev-latest", "probabilities": {}},
        }
        with (
            mock.patch("world.provider_diagnostics._ensure_provider_fallback_diagnostic_worker"),
            mock.patch("world.provider_diagnostics._diagnostic_queue.put_nowait", side_effect=queue.Full),
            mock.patch("world.provider_diagnostics._diagnostic_warning_pending") as warning_pending,
            mock.patch("world.provider_diagnostics._diagnostic_warning_logger") as warning_logger,
        ):
            schedule_provider_fallback_diagnostic(decision_packet, evidence, answer=None)

        warning_pending.set.assert_called_once_with()
        warning_logger.warning.assert_not_called()

    def test_first_record_format_failure_is_reported_by_background_worker(self):
        import world.provider_diagnostics as diagnostics_module

        worker_started = threading.Event()
        warning_delivered = threading.Event()
        warning_messages = []
        warning_thread_ids = []

        def record_warning(message):
            warning_messages.append(message)
            warning_thread_ids.append(threading.get_ident())
            warning_delivered.set()

        worker_thread = None

        def start_worker():
            nonlocal worker_thread
            worker_started.set()

            def emit_after_failure_is_signalled():
                if diagnostics_module._diagnostic_warning_pending.wait(1):
                    diagnostics_module._emit_pending_diagnostic_warning()

            worker_thread = threading.Thread(target=emit_after_failure_is_signalled, daemon=True)
            worker_thread.start()

        def fail_formatting_after_worker_start(*_args, **_kwargs):
            self.assertTrue(worker_started.is_set())
            raise ValueError("private serialization detail")

        diagnostics_module._diagnostic_warning_pending.clear()
        with (
            mock.patch(
                "world.provider_diagnostics._diagnostic_entry",
                side_effect=fail_formatting_after_worker_start,
            ),
            mock.patch(
                "world.provider_diagnostics._ensure_provider_fallback_diagnostic_worker",
                side_effect=start_worker,
            ),
            mock.patch("world.provider_diagnostics._diagnostic_warning_logger") as warning_logger,
        ):
            warning_logger.warning.side_effect = record_warning
            schedule = diagnostics_module.schedule_provider_fallback_diagnostic
            evidence = {"attempts": [{"provider": "jev"}]}
            started = time.perf_counter()
            schedule(packet(), evidence)
            schedule_elapsed = time.perf_counter() - started
            self.assertTrue(warning_delivered.wait(1))
            worker_thread.join(1)

        self.assertLess(schedule_elapsed, 0.05)
        self.assertTrue(worker_started.is_set())
        self.assertFalse(worker_thread.is_alive())
        self.assertEqual(
            warning_messages,
            ["Provider fallback diagnostics were dropped or could not be written."],
        )
        self.assertNotEqual(warning_thread_ids[0], threading.get_ident())

    def test_fallback_failure_is_logged_but_provider_error_is_preserved(self):
        decision_packet = packet()

        class LocalProvider:
            name = "system_one"
            model = "d1:3b"

            async def choose(self, _packet):
                raise DecisionError("local_unavailable", "local private detail", retryable=True)

        class HostedProvider:
            name = "jev"
            model = "jev-latest"

            async def choose(self, _packet):
                raise DecisionError("provider_unavailable", "hosted private detail")

        chooser = SystemOneWithJevFallback(
            local_provider=LocalProvider(),
            hosted_provider=HostedProvider(),
            deadline_seconds=2,
        )
        with mock.patch("world.decision.schedule_provider_fallback_diagnostic") as write:
            with self.assertRaises(DecisionError) as raised:
                asyncio.run(chooser.choose(decision_packet))

        self.assertEqual(raised.exception.code, "provider_unavailable")
        self.assertEqual(
            [attempt["provider"] for attempt in raised.exception.provider_evidence["attempts"]],
            ["system_one", "system_one", "jev"],
        )
        write.assert_called_once_with(
            decision_packet, raised.exception.provider_evidence, None,
        )

    def test_failed_fallback_then_local_recovery_records_only_the_failure(self):
        decision_packet = packet()

        class LocalProvider:
            name = "system_one"
            model = "d1:3b"

            def __init__(self):
                self.calls = 0

            async def choose(self, received):
                self.calls += 1
                if self.calls == 1:
                    raise DecisionError("local_context_limit", "local detail")
                return ChoiceAnswer(
                    request_id=received.request_id,
                    option_id=received.options[0].id,
                    provider="system_one",
                    model=self.model,
                ), {}

        class HostedProvider:
            name = "jev"
            model = "jev-latest"

            async def choose(self, _packet):
                raise DecisionError("provider_unavailable", "hosted detail")

        chooser = SystemOneWithJevFallback(
            local_provider=LocalProvider(),
            hosted_provider=HostedProvider(),
            deadline_seconds=2,
        )
        with mock.patch("world.decision.schedule_provider_fallback_diagnostic") as write:
            with self.assertRaises(DecisionError):
                asyncio.run(chooser.choose(decision_packet))
            answer, evidence = asyncio.run(chooser.choose(decision_packet))

        self.assertEqual(answer.provider, "system_one")
        self.assertEqual(evidence["winner"]["provider"], "system_one")
        write.assert_called_once()
        self.assertIsNone(write.call_args.args[2])

    def test_local_success_and_engine_singleton_do_not_emit_fallback_diagnostics(self):
        decision_packet = packet()

        class LocalProvider:
            name = "system_one"
            model = "d1:3b"

            async def choose(self, received):
                return ChoiceAnswer(
                    request_id=received.request_id,
                    option_id=received.options[0].id,
                    provider="system_one",
                    model=self.model,
                ), {}

        class HostedProvider:
            async def choose(self, _packet):
                raise AssertionError("local success must not call hosted fallback")

        chooser = SystemOneWithJevFallback(
            local_provider=LocalProvider(),
            hosted_provider=HostedProvider(),
            deadline_seconds=2,
        )
        singleton = decision_packet.model_copy(update={"options": [decision_packet.options[0]]})
        with mock.patch("world.decision.schedule_provider_fallback_diagnostic") as write:
            local_answer, _ = asyncio.run(chooser.choose(decision_packet))
            singleton_answer, singleton_evidence = asyncio.run(chooser.choose(singleton))

        self.assertEqual(local_answer.provider, "system_one")
        self.assertEqual(singleton_answer.provider, "system_one")
        self.assertEqual(singleton_evidence["resolution"], "engine_sole_option")
        write.assert_not_called()

    def test_diagnostic_write_failure_does_not_change_success_or_log_private_error(self):
        decision_packet = packet()

        class LocalProvider:
            name = "system_one"
            model = "d1:3b"

            async def choose(self, _packet):
                raise DecisionError("local_context_limit", "super secret error message")

        class HostedProvider:
            name = "jev"
            model = "jev-latest"

            async def choose(self, received):
                return ChoiceAnswer(
                    request_id=received.request_id,
                    option_id=received.options[0].id,
                    provider="jev",
                    model=self.model,
                ), {}

        chooser = SystemOneWithJevFallback(
            local_provider=LocalProvider(),
            hosted_provider=HostedProvider(),
            deadline_seconds=2,
        )
        with mock.patch(
            "world.decision.schedule_provider_fallback_diagnostic",
            side_effect=OSError("super secret filesystem detail"),
        ), mock.patch("world.decision.note_provider_fallback_diagnostic_failure") as note_failure:
            answer, evidence = asyncio.run(chooser.choose(decision_packet))

        self.assertEqual(answer.provider, "jev")
        self.assertEqual(evidence["winner"]["provider"], "jev")
        note_failure.assert_called_once_with()


class ProviderFallbackDiagnosticFileTests(SimpleTestCase):
    def test_serialized_entry_excludes_free_text_ids_secrets_and_arbitrary_models(self):
        from world.provider_catalog import DecisionProviderCode, ProviderAttemptOutcome
        from world.provider_diagnostics import ProviderFallbackDiagnostics

        decision_packet = packet()
        secret = "credential-S3CR3T"
        answer = ChoiceAnswer(
            request_id=decision_packet.request_id,
            option_id=decision_packet.options[0].id,
            provider="jev",
            model=secret,
        )
        evidence = {
            "requested_provider": DecisionProviderCode.SYSTEM_ONE.value,
            "attempts": [
                {
                    "provider": DecisionProviderCode.SYSTEM_ONE.value,
                    "model": "d1:3b",
                    "outcome": ProviderAttemptOutcome.CONTEXT_LIMIT.value,
                    "elapsed_ms": 9,
                    "error_code": secret,
                    "usage": None,
                    "probabilities": {decision_packet.options[0].id: 1.0},
                },
                {
                    "provider": DecisionProviderCode.JEV.value,
                    "model": secret,
                    "outcome": ProviderAttemptOutcome.ANSWERED.value,
                    "elapsed_ms": 10,
                    "error_code": None,
                    "usage": {"input_tokens": 100, "output_tokens": 3},
                    "probabilities": {decision_packet.options[0].id: 1.0},
                },
            ],
            "winner": {
                "provider": DecisionProviderCode.JEV.value,
                "model": secret,
                "usage": {"input_tokens": 100, "output_tokens": 3},
                "probabilities": {decision_packet.options[0].id: 1.0},
            },
        }

        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "provider-fallbacks.jsonl"
            diagnostics = ProviderFallbackDiagnostics(path=path)
            try:
                diagnostics.record(decision_packet, evidence, answer)
                stored = path.read_text(encoding="utf-8")
            finally:
                diagnostics.close()

        self.assertNotIn(secret, stored)
        self.assertNotIn("Alex", stored)
        self.assertNotIn(decision_packet.person.id, stored)
        self.assertNotIn(decision_packet.options[0].id, stored)
        self.assertNotIn(decision_packet.options[0].label, stored)
        entry = json.loads(stored)
        self.assertEqual(entry["choice_result"]["status"], "selected")
        self.assertEqual(entry["choice_result"]["label"], "activity")
        self.assertNotIn("id", entry["choice_result"])
        self.assertEqual(entry["provider_attempts"][0]["model"], "d1:3b")
        self.assertEqual(entry["winner"]["model"], "unknown")

    def test_rotation_is_bounded_and_keeps_recent_fallbacks(self):
        from world.provider_catalog import DecisionProviderCode, ProviderAttemptOutcome
        from world.provider_diagnostics import ProviderFallbackDiagnostics

        decision_packet = packet()
        evidence = {
            "requested_provider": DecisionProviderCode.SYSTEM_ONE.value,
            "attempts": [
                {
                    "provider": DecisionProviderCode.SYSTEM_ONE.value,
                    "model": "d1:3b",
                    "outcome": ProviderAttemptOutcome.CONTEXT_LIMIT.value,
                    "elapsed_ms": 1,
                    "error_code": "local_context_limit",
                    "usage": None,
                    "probabilities": {},
                },
                {
                    "provider": DecisionProviderCode.JEV.value,
                    "model": "jev-latest",
                    "outcome": ProviderAttemptOutcome.ANSWERED.value,
                    "elapsed_ms": 2,
                    "error_code": None,
                    "usage": None,
                    "probabilities": {},
                },
            ],
            "winner": {"provider": DecisionProviderCode.JEV.value, "model": "jev-latest",
                       "usage": None, "probabilities": {}},
        }
        answer = ChoiceAnswer(
            request_id=decision_packet.request_id,
            option_id=decision_packet.options[0].id,
            provider="jev",
            model="jev-latest",
        )

        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "provider-fallbacks.jsonl"
            diagnostics = ProviderFallbackDiagnostics(path=path, max_bytes=1000, backup_count=2)
            try:
                for _ in range(40):
                    diagnostics.record(decision_packet, evidence, answer)
                files = [item for item in Path(directory).iterdir() if item.is_file()]
                total_bytes = sum(item.stat().st_size for item in files)
                line_sizes = [
                    len(line.encode("utf-8"))
                    for item in files for line in item.read_text(encoding="utf-8").splitlines()
                ]
                entries = diagnostics.read_recent(limit=3)
            finally:
                diagnostics.close()

        self.assertLessEqual(len(files), 3)
        self.assertLessEqual(total_bytes, 3 * 1000)
        self.assertTrue(line_sizes)
        self.assertLessEqual(max(line_sizes), 8 * 1024)
        self.assertEqual(len(entries), 3)
        self.assertEqual(entries[-1]["event_type"], "jev_fallback_answered")

    def test_inspection_works_after_disposable_run_directory_is_removed(self):
        from world.provider_catalog import DecisionProviderCode, ProviderAttemptOutcome
        from world.provider_diagnostics import (
            ProviderFallbackDiagnostics,
            read_recent_provider_fallback_diagnostics,
        )

        decision_packet = packet()
        evidence = {
            "requested_provider": DecisionProviderCode.SYSTEM_ONE.value,
            "attempts": [
                {"provider": DecisionProviderCode.SYSTEM_ONE.value, "model": "d1:3b",
                 "outcome": ProviderAttemptOutcome.CONTEXT_LIMIT.value, "elapsed_ms": 1,
                 "error_code": "local_context_limit", "usage": None, "probabilities": {}},
                {"provider": DecisionProviderCode.JEV.value, "model": "jev-latest",
                 "outcome": ProviderAttemptOutcome.ANSWERED.value, "elapsed_ms": 2,
                 "error_code": None, "usage": None, "probabilities": {}},
            ],
            "winner": {"provider": DecisionProviderCode.JEV.value, "model": "jev-latest",
                       "usage": None, "probabilities": {}},
        }
        answer = ChoiceAnswer(request_id=decision_packet.request_id,
                              option_id=decision_packet.options[0].id,
                              provider="jev", model="jev-latest")

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            disposable_run = root / "run-data"
            disposable_run.mkdir()
            (disposable_run / "run.json").write_text("temporary", encoding="utf-8")
            diagnostics = ProviderFallbackDiagnostics(path=root / ".local" / "diagnostics" / "fallback.jsonl")
            try:
                diagnostics.record(decision_packet, evidence, answer)
                shutil.rmtree(disposable_run)
                entries = read_recent_provider_fallback_diagnostics(limit=5, path=diagnostics.path)
                diagnostics.record(decision_packet, evidence, answer)
                entries_after_second_write = diagnostics.read_recent(limit=5)
            finally:
                diagnostics.close()

        self.assertEqual(len(entries), 1)
        self.assertEqual(entries[0]["choice_result"]["status"], "selected")
        self.assertEqual(len(entries_after_second_write), 2)

    def test_failed_fallback_has_bounded_unanswered_result(self):
        from world.provider_catalog import DecisionProviderCode, ProviderAttemptOutcome
        from world.provider_diagnostics import ProviderFallbackDiagnostics

        decision_packet = packet()
        evidence = {
            "requested_provider": DecisionProviderCode.SYSTEM_ONE.value,
            "attempts": [
                {"provider": DecisionProviderCode.SYSTEM_ONE.value, "model": "d1:3b",
                 "outcome": ProviderAttemptOutcome.CONTEXT_LIMIT.value, "elapsed_ms": 1,
                 "error_code": "local_context_limit", "usage": None, "probabilities": {}},
                {"provider": DecisionProviderCode.JEV.value, "model": "jev-latest",
                 "outcome": ProviderAttemptOutcome.UNAVAILABLE.value, "elapsed_ms": 2,
                 "error_code": "provider_unavailable", "usage": None, "probabilities": {}},
            ],
            "winner": None,
        }
        with tempfile.TemporaryDirectory() as directory:
            diagnostics = ProviderFallbackDiagnostics(path=Path(directory) / "fallback.jsonl")
            try:
                diagnostics.record(decision_packet, evidence, None)
                entries = diagnostics.read_recent()
            finally:
                diagnostics.close()

        self.assertEqual(entries[0]["event_type"], "jev_fallback_failed")
        self.assertEqual(entries[0]["choice_result"], {"status": "unanswered", "label": None})

    def test_reader_drops_unrecognized_fields_and_malformed_json_values(self):
        from world.provider_catalog import DecisionProviderCode, ProviderAttemptOutcome
        from world.provider_diagnostics import ProviderFallbackDiagnostics

        decision_packet = packet()
        evidence = {
            "requested_provider": DecisionProviderCode.SYSTEM_ONE.value,
            "attempts": [
                {"provider": DecisionProviderCode.SYSTEM_ONE.value, "model": "d1:3b",
                 "outcome": ProviderAttemptOutcome.CONTEXT_LIMIT.value, "elapsed_ms": 1,
                 "error_code": "local_context_limit", "usage": None, "probabilities": {}},
                {"provider": DecisionProviderCode.JEV.value, "model": "jev-latest",
                 "outcome": ProviderAttemptOutcome.ANSWERED.value, "elapsed_ms": 2,
                 "error_code": None, "usage": None, "probabilities": {}},
            ],
            "winner": {"provider": DecisionProviderCode.JEV.value, "model": "jev-latest",
                       "usage": None, "probabilities": {}},
        }
        answer = ChoiceAnswer(request_id=decision_packet.request_id,
                              option_id=decision_packet.options[0].id,
                              provider="jev", model="jev-latest")
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "fallback.jsonl"
            diagnostics = ProviderFallbackDiagnostics(path=path)
            try:
                diagnostics.record(decision_packet, evidence, answer)
            finally:
                diagnostics.close()
            raw = json.loads(path.read_text(encoding="utf-8"))
            raw["unrecognized_private_field"] = "credential-SHOULD-NOT-PRINT"
            raw["provider_attempts"][0]["provider"] = {}
            with path.open("w", encoding="utf-8") as stream:
                stream.write(json.dumps(raw) + "\n")
                stream.write('{"schema_version":true,"event_type":{}}\n')
            entries = ProviderFallbackDiagnostics(path=path).read_recent()

        rendered = json.dumps(entries)
        self.assertNotIn("credential-SHOULD-NOT-PRINT", rendered)
        self.assertNotIn("unrecognized_private_field", rendered)
        self.assertNotIn("{}", rendered)


class ProviderFallbackDiagnosticCommandTests(SimpleTestCase):
    def test_command_disables_system_and_migration_checks(self):
        from world.management.commands.provider_fallback_diagnostics import Command

        self.assertEqual(Command.requires_system_checks, [])
        self.assertFalse(Command.requires_migrations_checks)

    def test_command_reads_log_without_opening_the_database(self):
        from django.db import connections
        connection_handler = type(connections)

        with tempfile.TemporaryDirectory() as directory:
            output = StringIO()
            with warnings.catch_warnings():
                warnings.simplefilter("ignore", UserWarning)
                with override_settings(
                    BASE_DIR=Path(directory),
                    DATABASES={"default": {"ENGINE": "django.db.backends.dummy"}},
                ), mock.patch.object(
                    connection_handler,
                    "__getitem__",
                    side_effect=AssertionError("diagnostic command attempted to open a database connection"),
                ):
                    call_command("provider_fallback_diagnostics", limit=20, stdout=output)

        self.assertEqual(output.getvalue().strip(), "[]")

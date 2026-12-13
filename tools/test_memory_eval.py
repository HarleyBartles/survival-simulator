"""Behavior tests for the offline memory evaluation harness."""

import os
import asyncio
import json
import subprocess
import sys
import tempfile
import threading
import unittest
import hashlib
import httpx
from unittest import mock
from pathlib import Path

from tools.memory_eval.contracts import (CaseError, candidate_ids, correction_components, validate_case,
                                         validate_score_case, validate_score_map)
from tools.memory_eval.scoring import (assert_score_order_pair, build_score_batches,
                                       interleave_score_order_batches, _interleave_score_order_batches,
                                       canonical_json, normalize_score_order_batch, parse_score_response,
                                       validate_score_batch_rubric)
from tools.memory_eval.selectors import find_token_matched_control_pair, select, select_reference
from tools.memory_eval import runner
from tools.memory_eval import context_admission
from tools.memory_eval import run_manifest as manifest_module
from tools.memory_eval.context_admission import score_request_set_sha256
from tools.memory_eval.packets import project_packet
from tools.memory_eval.scoring import (CORRECTION_AWARE_SCORE_CRITERIA, SCORE_CRITERIA,
                                       SCORE_INSTRUCTIONS)
from tools.memory_eval.run_manifest import (MAX_CHOICE_CALLS, MAX_SCORE_CALLS, CaseError as ManifestError,
                                            bounded_attempt_timeout, finish_attempt, freeze_run_manifest, load_manifest,
                                            open_ledger, reserve_attempt, sha256)
from tools.memory_eval.token_costs import TokenCostOracle
from tools.memory_eval.choice_requests import freeze_choice_request


def _sha(value):
    import hashlib
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


class FixtureCostOracle:
    test_only = True

    def __init__(self, case_value, policy_id, costs):
        self.policy_id = policy_id
        self.packet_sha256 = _sha(case_value.get("frozen_packet", {"test_case": case_value["family_id"]}))
        self.candidate_ids = set(candidate_ids(case_value))
        self._candidate_id_by_source = {source: candidate_id for candidate_id, source
                                        in candidate_ids(case_value).items()}
        self.costs = costs
        self.subsets = {}

    def verify_binding(self, case_value, policy_id):
        expected = _sha(case_value.get("frozen_packet", {"test_case": case_value["family_id"]}))
        if expected != self.packet_sha256 or policy_id != self.policy_id:
            raise CaseError("test cost fixture has an invalid binding")

    def cost(self, ids):
        key = ",".join(sorted(ids))
        value = sum(self.costs[item] for item in ids)
        self.subsets[key] = value
        return value

    def manifest(self):
        return {"test_only": True, "policy_id": self.policy_id,
                "packet_sha256": self.packet_sha256, "tested_subsets": self.subsets}


def select_with_costs(case_value, policy_id, scores, costs, **kwargs):
    oracle = FixtureCostOracle(case_value, policy_id, costs)
    return select(case_value, policy_id, scores, cost_oracle=oracle,
                  allow_test_costs=True, **kwargs)


def record(source, learned_at, *, score=1, value=None, parent=None, seq=None):
    row = {
        "synthetic_source_id": source,
        "run_id": "synthetic-run",
        "owner_id": "synthetic-owner",
        "subject_kind": "event",
        "subject_id": f"event-{source}",
        "predicate": "activity_outcome",
        "value": value or {"activity_code": "read"},
        "kind": "experienced",
        "source": "constructed_fixture",
        "learned_at": learned_at,
        "effective_at": learned_at,
        "source_event_sequence": seq,
        "score": score,
    }
    if parent:
        row["correction_of_synthetic_source_id"] = parent
        row["subject_id"] = "same-fact"
        row["subject_kind"] = "world"
        row["predicate"] = "status"
    return row


def case(records):
    for row in records:
        if row.get("correction_of_synthetic_source_id"):
            row["subject_id"] = "same-fact"
            for parent in records:
                if parent.get("synthetic_source_id") == row["correction_of_synthetic_source_id"]:
                    parent["subject_id"] = "same-fact"
                    parent["subject_kind"] = "world"
                    parent["predicate"] = "status"
    return {
        "artifact_version": 1,
        "projection_mode": "production_full_ledger",
        "family_id": "synthetic-family",
        "case_kind": "constructed",
        "run_id": "synthetic-run",
        "owner_id": "synthetic-owner",
        "as_of": 100,
        "options": [{"id": "read:room", "activity_code": "read", "intention_code": "recreation",
                     "target_location_id": "room", "label": "Read", "reason": "recreation"}],
        "candidates": records,
    }


def scoring(case_value, values):
    mapping = candidate_ids(case_value)
    inverse = {key: candidate_id for candidate_id, key in mapping.items()}
    return {inverse[f"syn:{key}"]: value for key, value in values.items()}


def with_frozen_packet(case_value):
    os.environ.setdefault("DJANGO_SECRET_KEY", "memory-eval-unit-test")
    os.environ.setdefault("DB_USER", "unused")
    os.environ.setdefault("DB_PASSWORD", "unused")
    os.environ.setdefault("DB_PORT", "3306")
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
    import django
    django.setup()
    from world.test_decision import packet as build_packet

    packet = build_packet()
    case_value["owner_id"] = packet.person.id
    case_value["as_of"] = packet.simulation_time
    case_value["options"] = [option.model_dump(mode="json") for option in packet.options]
    case_value["frozen_packet"] = packet.model_dump(mode="json")
    for row in case_value["candidates"]:
        row["owner_id"] = packet.person.id
    case_value["owner_ledger"] = json.loads(json.dumps(case_value["candidates"]))
    return case_value


class MemoryEvaluationTests(unittest.TestCase):
    def test_atomic_skip_backfills_next_complete_component(self):
        rows = [record("a", 1)] + [record(f"b{i}", i + 2, parent="a") for i in range(4)] + [record("c", 8)]
        fixture = case(rows)
        score_map = scoring(fixture, {"a": 3, "b0": 3, "b1": 3, "b2": 3, "b3": 3, "c": 2})
        id_map = {key: candidate_id for candidate_id, key in candidate_ids(fixture).items()}
        costs = {candidate_id: 1 for candidate_id in score_map}
        # A five-record connected group can never fit the four-record cap; it
        # must be skipped atomically while a later singleton backfills.
        result = select_with_costs(fixture, "G-v1", score_map, costs)
        self.assertEqual(result["selected_ids"], [id_map["syn:c"]])
        self.assertEqual(result["skipped_groups"][0]["reason"], "over_record_budget")

    def test_admission_compares_total_subset_cost_once_at_budget_boundary(self):
        fixture = case([record("a", 1), record("b", 2)])
        score_map = scoring(fixture, {"a": 3, "b": 2})
        ids = {key: candidate_id for candidate_id, key in candidate_ids(fixture).items()}

        class NonAdditiveOracle(FixtureCostOracle):
            def cost(self, selected_ids):
                self.subsets[json.dumps(selected_ids)] = 800 if len(selected_ids) == 1 else 1400
                return self.subsets[json.dumps(selected_ids)]

        oracle = NonAdditiveOracle(fixture, "G-v1", {key: 1 for key in score_map})
        result = select(fixture, "G-v1", score_map, cost_oracle=oracle,
                        token_budget=1500, record_budget=4, allow_test_costs=True)
        self.assertEqual(set(result["selected_ids"]), set(ids.values()))
        self.assertEqual(result["used_tokens"], 1400)

    def test_record_first_and_group_first_have_a_real_ordering_contrast(self):
        fixture = case([record("old-report", 1, seq=1),
                        record("new-correction", 10, parent="old-report", seq=10),
                        record("recent-singleton", 5, seq=5),
                        record("blocker-a", 4, seq=4), record("blocker-b", 3, seq=3)])
        score_map = scoring(fixture, {"old-report": 3, "new-correction": 1,
                                      "recent-singleton": 3, "blocker-a": 3, "blocker-b": 3})
        ids = {key: candidate_id for candidate_id, key in candidate_ids(fixture).items()}
        costs = {candidate_id: 1 for candidate_id in score_map}
        s = select_with_costs(fixture, "S-v1", score_map, costs)
        g = select_with_costs(fixture, "G-v1", score_map, costs)
        self.assertNotEqual(set(s["selected_ids"]), set(g["selected_ids"]))
        self.assertIn(ids["syn:recent-singleton"], s["selected_ids"])
        self.assertNotIn(ids["syn:old-report"], s["selected_ids"])
        self.assertIn(ids["syn:old-report"], g["selected_ids"])
        self.assertIn(ids["syn:new-correction"], g["selected_ids"])

    def test_reference_selectors_expand_direct_pairs_rank_nonannotated_and_include_full_history(self):
        fixture = case([record("report", 1), record("correction", 2, parent="report"),
                        record("other", 3), record("unrelated", 4)])
        scores = scoring(fixture, {"report": 3, "correction": 2, "other": 2, "unrelated": 0})
        ids = {key: candidate_id for candidate_id, key in candidate_ids(fixture).items()}
        annotated = ["syn:report"]
        r = select_reference(fixture, "R-v1", cost_oracle=FixtureCostOracle(
            fixture, "R-v1", {candidate_id: 1 for candidate_id in scores}),
            direct_relevant_source_keys=annotated, allow_test_costs=True)
        self.assertEqual(set(r["selected_ids"]), {ids["syn:report"], ids["syn:correction"]})
        class PairOverBudget(FixtureCostOracle):
            def cost(self, selected_ids):
                return 1601 if len(selected_ids) == 2 else 1
        over_budget = select_reference(fixture, "R-v1", cost_oracle=PairOverBudget(
            fixture, "R-v1", {candidate_id: 1 for candidate_id in scores}),
            direct_relevant_source_keys=annotated, allow_test_costs=True)
        self.assertEqual(over_budget["selected_ids"], [])
        self.assertEqual(over_budget["skipped_groups"][0]["reason"], "over_token_budget")
        n = select_reference(fixture, "N-v1", scores=scores,
            cost_oracle=FixtureCostOracle(fixture, "N-v1", {candidate_id: 1 for candidate_id in scores}),
            direct_relevant_source_keys=annotated, allow_test_costs=True)
        self.assertEqual(n["selected_ids"], [ids["syn:unrelated"], ids["syn:other"]])
        self.assertIn("not_ground_truth", n["reference_basis"])
        f = select_reference(fixture, "F-v1", cost_oracle=FixtureCostOracle(
            fixture, "F-v1", {candidate_id: 1 for candidate_id in scores}), allow_test_costs=True)
        self.assertEqual(f["selected_ids"], list(candidate_ids(fixture)))
        with self.assertRaisesRegex(CaseError, "unknown source keys"):
            select_reference(fixture, "R-v1", cost_oracle=FixtureCostOracle(
                fixture, "R-v1", {candidate_id: 1 for candidate_id in scores}),
                direct_relevant_source_keys=["syn:missing"], allow_test_costs=True)

    def test_chain_and_branch_are_atomic_and_not_pair_reserved(self):
        fixture = case([record("root", 1), record("branch-a", 2, parent="root"),
                        record("branch-b", 3, parent="root")])
        score_map = scoring(fixture, {"root": 0, "branch-a": 3, "branch-b": 1})
        costs = {candidate_id: 1 for candidate_id in score_map}
        result = select_with_costs(fixture, "HR-v1", score_map, costs)
        self.assertIsNone(result["reserve_ineligible"])
        self.assertEqual(len(result["selected_ids"]), 3)
        self.assertEqual(len(correction_components(fixture)), 1)

    def test_deterministic_selector_uses_only_frozen_typed_option_fields(self):
        fixture = case([record("activity-match", 1, value={"activity_code": "read"}),
                        record("no-match", 2, value={"activity_code": "sleep"})])
        scores = scoring(fixture, {"activity-match": 0, "no-match": 3})
        ids = {key: candidate_id for candidate_id, key in candidate_ids(fixture).items()}
        result = select_with_costs(fixture, "D-v1", scores,
                                   {candidate_id: 1 for candidate_id in scores})
        self.assertEqual(result["selected_ids"][0], ids["syn:activity-match"])

    def test_score_context_cannot_drift_from_frozen_packet(self):
        fixture = with_frozen_packet(case([record("a", 1)]))
        fixture["as_of"] -= 1
        with self.assertRaises(CaseError):
            validate_score_case(fixture)

    def test_score_candidate_must_match_immutable_owner_ledger_row(self):
        fixture = with_frozen_packet(case([record("a", 1)]))
        fixture["candidates"][0]["value"] = {"activity_code": "sleep"}
        with self.assertRaisesRegex(CaseError, "differs from its immutable owner-ledger record"):
            validate_score_case(fixture)

    def test_token_costs_are_exact_and_bound_to_packet_and_policy(self):
        fixture = with_frozen_packet(case([record("costed", 1)]))
        oracle = TokenCostOracle(fixture, "S-v1")
        delta = oracle.cost(["m000"])
        manifest = oracle.manifest()
        self.assertGreater(delta, 0)
        self.assertEqual(manifest["baseline"]["known_evidence"], [])
        entry = next(item for item in manifest["tested_subsets"]
                     if item["candidate_ids"] == ["m000"])
        self.assertEqual(entry["incremental_prompt_tokens"], delta)
        self.assertEqual(entry["source_keys"], ["syn:costed"])
        self.assertEqual(len(manifest["calculation_source_sha256"]), 5)
        self.assertEqual(manifest["projection_mode"], "production_full_ledger")
        oracle.verify_binding(fixture, "S-v1")
        with self.assertRaises(CaseError):
            oracle.verify_binding(fixture, "G-v1")
        modified = dict(fixture)
        modified["frozen_packet"] = dict(fixture["frozen_packet"])
        modified["frozen_packet"]["request_id"] = "changed-request"
        with self.assertRaises(CaseError):
            oracle.verify_binding(modified, "S-v1")
        changed_mode = json.loads(json.dumps(fixture))
        changed_mode["projection_mode"] = "counterfactual"
        with self.assertRaisesRegex(CaseError, "projection mode"):
            oracle.verify_binding(changed_mode, "S-v1")
        substituted = json.loads(json.dumps(fixture))
        substituted["candidates"][0]["value"] = {"activity_code": "sleep"}
        with self.assertRaisesRegex(CaseError, "candidate pool content changed"):
            oracle.verify_binding(substituted, "S-v1")

    def test_choice_packet_evidence_must_match_costed_projection(self):
        fixture = with_frozen_packet(case([record("costed", 1)]))
        oracle = TokenCostOracle(fixture, "S-v1")
        mapping = candidate_ids(fixture)
        source_keys = [mapping["m000"]]
        oracle.cost(["m000"])
        cost_manifest = oracle.manifest()
        projected = project_packet(fixture["frozen_packet"], owner_id=str(fixture["owner_id"]),
                                   as_of=fixture["as_of"], full_ledger=fixture["owner_ledger"],
                                   selected_source_keys=source_keys)
        from world.codex import DecisionPacket
        packet = DecisionPacket.model_validate(projected)
        runner._validate_cost_projection(packet, cost_manifest, source_keys)
        altered = packet.model_copy(update={"known_evidence": []})
        with self.assertRaisesRegex(CaseError, "differs from the measured token-cost subset"):
            runner._validate_cost_projection(altered, cost_manifest, source_keys)

    def test_typed_party_choice_packets_share_offline_serializer_and_cost_projection(self):
        from world.codex import (DecisionOption, DecisionPacket, PartyMealCancellationOption, PartyMealInvitationContext,
                                 PartyMealProposalOption, PartyMealResponseOption)
        from world.test_decision import party_meal_packet

        invitation = PartyMealInvitationContext(
            invitation_id="invite-constructed", plan_id="plan-constructed", initiator_id="p2",
            initiator_name="Jordan Lee", service_window="dinner", opening_at=64_800,
            source_event_sequence=25, status="pending",
        )
        options = (
            PartyMealProposalOption(
                id="party-meal:propose:party-001:dinner:64800", kind="party_meal", action="propose",
                service_window="dinner", opening_at=64_800, invitee_ids=["p2"],
                roster_evidence_id=17, schedule_evidence_id=18,
                reason="Constructed party roster supports an opt-in plan.", label="Invite Jordan to dinner",
            ),
            PartyMealResponseOption(
                id="party-meal:invite-constructed:accept", kind="party_meal", action="accept",
                invitation_id="invite-constructed", reason="Constructed invitation is pending.",
                label="Accept Jordan's dinner invitation",
            ),
            PartyMealCancellationOption(
                id="party-meal:plan-constructed:cancel", kind="party_meal", action="cancel",
                plan_id="plan-constructed", reason="Constructed plan is pending.",
                label="Cancel your constructed dinner plan",
            ),
        )
        expected_criteria = (
            "does not reserve a table", "jordan lee", "pending invitations end",
        )
        for option, expected in zip(options, expected_criteria):
            with self.subTest(option=type(option).__name__):
                fixture = case([record("typed-choice-evidence", 1)])
                party_packet = party_meal_packet(
                    option, [invitation] if isinstance(option, PartyMealResponseOption) else [])
                packet = party_packet.model_copy(update={
                    "options": [option, DecisionOption(
                        id="drink_water", kind="drink_water", activity_code="drink_water",
                        intention_code="quench_thirst", setting="private", reason="Constructed alternative.",
                        label="Drink water here", estimated_duration_seconds=5,
                    )]
                })
                fixture["owner_id"] = packet.person.id
                fixture["as_of"] = packet.simulation_time
                fixture["options"] = [item.model_dump(mode="json") for item in packet.options]
                fixture["frozen_packet"] = packet.model_dump(mode="json")
                fixture["candidates"][0]["owner_id"] = packet.person.id
                fixture["owner_ledger"] = json.loads(json.dumps(fixture["candidates"]))

                oracle = TokenCostOracle(fixture, "S-v1")
                oracle.cost(["m000"])
                cost_manifest = oracle.manifest()
                source_keys = [cost_manifest["tested_subsets"][0]["source_keys"][0]]
                projected = project_packet(
                    fixture["frozen_packet"], owner_id=str(fixture["owner_id"]),
                    as_of=fixture["as_of"], full_ledger=fixture["owner_ledger"],
                    selected_source_keys=source_keys,
                )
                frozen_packet = projected
                serialized = freeze_choice_request(DecisionPacket.model_validate(frozen_packet),
                                                   cost_manifest["profile"]["model"])
                call_id = "constructed-" + type(option).__name__
                manifest = {
                    "choice_cost_manifest_sha256": {call_id: cost_manifest["manifest_sha256"]},
                    "choice_request_sha256": {call_id: serialized["request_sha256"]},
                    "limits": {"per_request_tokens": 16_383},
                }
                call = {"call_id": call_id, "packet": frozen_packet,
                        "cost_manifest": cost_manifest, "selected_source_keys": source_keys}

                with mock.patch.object(runner, "open_ledger", side_effect=AssertionError("ledger opened")), \
                        mock.patch.object(runner, "_new_http_client", side_effect=AssertionError("HTTP client created")):
                    prepared = runner.prepare_choice_calls([call], manifest)

                self.assertEqual(prepared[0]["body_json"], serialized["request_json"])
                self.assertEqual(prepared[0]["body_sha256"], serialized["request_sha256"])
                self.assertGreater(prepared[0]["expected_prompt_tokens"], 0)
                self.assertEqual(prepared[0]["expected_prompt_tokens"],
                                 oracle._count_prompt_tokens(serialized["body"]))
                criteria_text = " ".join(serialized["body"]["questions"][packet.request_id]["criteria"].values()).lower()
                self.assertIn(expected, criteria_text)

    def test_duplicate_and_missing_correction_targets_fail_closed(self):
        duplicate = case([record("same", 1), record("same", 2)])
        self.assertTrue(any("duplicate" in item for item in validate_case(duplicate)))
        missing = case([record("child", 2, parent="absent")])
        self.assertTrue(any("missing" in item for item in validate_case(missing)))

    def test_cycles_cross_owner_and_future_memories_are_rejected(self):
        cycle_rows = [record("a", 1, parent="b"), record("b", 2, parent="a")]
        cycle = case(cycle_rows)
        self.assertTrue(any("cycle" in item for item in validate_case(cycle)))
        wrong_owner = case([record("a", 1)])
        wrong_owner["candidates"][0]["owner_id"] = "other-owner"
        self.assertTrue(any("another owner" in item for item in validate_case(wrong_owner)))
        future = case([record("a", 101)])
        self.assertTrue(any("after the decision" in item for item in validate_case(future)))

    def test_same_fact_and_run_are_required_for_correction_edges(self):
        fixture = case([record("root", 1), record("child", 2, parent="root")])
        fixture["candidates"][1]["subject_id"] = "different-fact"
        self.assertTrue(any("crosses subject_id" in item for item in validate_case(fixture)))
        fixture = case([record("root", 1), record("child", 2, parent="root")])
        fixture["candidates"][1]["run_id"] = "other-run"
        self.assertTrue(any("crosses run_id" in item for item in validate_case(fixture)))

    def test_correction_edges_only_support_current_world_status_contract(self):
        fixture = case([record("root", 1), record("child", 2, parent="root")])
        fixture["candidates"][1]["subject_kind"] = "event"
        self.assertTrue(any("unsupported v2 correction contract" in item for item in validate_case(fixture)))

    def test_remote_user_info_url_is_rejected_before_any_http_client_or_output(self):
        hostile = "http://127.0.0.1:11537@attacker.example"
        for function, kwargs in (
            (runner.run_score_batches, {"batches": []}),
            (runner.run_choice_packets, {"calls": []}),
        ):
            with self.subTest(function=function.__name__), tempfile.TemporaryDirectory() as temp_dir:
                output = Path(temp_dir) / "output"
                with mock.patch.object(runner.httpx, "AsyncClient") as client:
                    with self.assertRaises(CaseError):
                        asyncio.run(function(base_url=hostile,
                                            manifest_path=output / "run-manifest.json",
                                            manifest_sha256="invalid", **kwargs))
                    client.assert_not_called()
                self.assertFalse(output.exists())

    def test_shared_manifest_enforces_caps_and_failed_attempt_amendment(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            manifest_path = root / "run-manifest.json"
            ledger_path = root / "attempt-ledger.json"
            score_ids = ["score-1"]
            choice_ids = ["choice-1", "choice-2"]
            profile = {"model": "d1:3b", "profile_sha256": "a" * 64}
            hashes = {"score-1": "b" * 64}
            choice_hashes = {item: "c" * 64 for item in choice_ids}
            manifest = freeze_run_manifest(
                manifest_path=manifest_path, ledger_path=ledger_path, experiment_id="synthetic-test",
                approved_jit_sha256="d" * 64, code_commit="commit", case_manifest_sha256="e" * 64,
                score_call_ids=score_ids, choice_call_ids=choice_ids,
                score_request_sha256=hashes, choice_request_sha256=choice_hashes,
                choice_cost_manifest_sha256={item: "9" * 64 for item in choice_ids}, profile=profile)
            loaded = load_manifest(manifest_path, manifest["manifest_sha256"])
            ledger = open_ledger(loaded)
            reserve_attempt(loaded, ledger, phase="score", call_id="score-1",
                            request_sha256=hashes["score-1"], request_body="frozen score request")
            finish_attempt(loaded, ledger, call_id="score-1", status="failed", elapsed_seconds=.1,
                           error="synthetic injected failure")
            with self.assertRaises(ManifestError):
                open_ledger(loaded)
            amended_path = root / "run-manifest-amendment-1.json"
            amended = freeze_run_manifest(
                manifest_path=amended_path, ledger_path=ledger_path, experiment_id="synthetic-test",
                approved_jit_sha256="f" * 64, code_commit="new-commit", case_manifest_sha256="1" * 64,
                score_call_ids=score_ids, choice_call_ids=choice_ids,
                score_request_sha256=hashes, choice_request_sha256=choice_hashes,
                choice_cost_manifest_sha256={item: "9" * 64 for item in choice_ids}, profile=profile,
                amendment_id="JIT-1", parent_manifest_sha256=manifest["manifest_sha256"])
            amended = load_manifest(amended_path, amended["manifest_sha256"])
            resumed = open_ledger(amended)
            with self.assertRaises(ManifestError):
                reserve_attempt(amended, resumed, phase="score", call_id="score-1",
                                request_sha256=hashes["score-1"], request_body="must not retry")
            reserve_attempt(amended, resumed, phase="choice", call_id="choice-1",
                            request_sha256=choice_hashes["choice-1"], request_body="untouched")
            self.assertEqual(len(resumed["attempts"]), 2)

    def test_manifest_rejects_phase_call_overrides_and_moved_path(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            common = dict(manifest_path=root / "run.json", ledger_path=root / "ledger.json",
                          experiment_id="synthetic-test", approved_jit_sha256="a" * 64,
                          code_commit="commit", case_manifest_sha256="b" * 64,
                          choice_call_ids=[], score_request_sha256={}, choice_request_sha256={},
                          choice_cost_manifest_sha256={},
                          profile={"model": "d1:3b"})
            with self.assertRaises(ManifestError):
                freeze_run_manifest(**{**common, "score_call_ids":[f"s{i}" for i in range(MAX_SCORE_CALLS + 1)]})
            with self.assertRaises(ManifestError):
                freeze_run_manifest(**{**common, "score_call_ids":[],
                                       "choice_call_ids":[f"c{i}" for i in range(MAX_CHOICE_CALLS + 1)]})
            manifest = freeze_run_manifest(**{**common, "score_call_ids":[]})
            moved = root / "moved.json"
            moved.write_text((root / "run.json").read_text(encoding="utf-8"), encoding="utf-8")
            with self.assertRaises(ManifestError):
                load_manifest(moved, manifest["manifest_sha256"])

    def test_manifest_accepts_stricter_historical_limits_without_raising_them(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            manifest_path = root / "historical.json"
            manifest = freeze_run_manifest(
                manifest_path=manifest_path, ledger_path=root / "ledger.json",
                experiment_id="historical-caps", approved_jit_sha256="a" * 64,
                code_commit="commit", case_manifest_sha256="b" * 64,
                score_call_ids=[], choice_call_ids=[], score_request_sha256={},
                choice_request_sha256={}, choice_cost_manifest_sha256={}, profile={"model": "d1:3b"})
            historical = json.loads(manifest_path.read_text(encoding="utf-8"))
            historical["limits"].update({"score_calls": 32, "choice_calls": 96,
                                          "total_calls": 128, "total_tokens": 2_097_024})
            historical.pop("manifest_sha256")
            historical["manifest_sha256"] = sha256(historical)
            manifest_path.write_text(json.dumps(historical), encoding="utf-8")
            loaded = load_manifest(manifest_path, historical["manifest_sha256"])
            self.assertEqual(loaded["limits"]["score_calls"], 32)
            self.assertEqual(loaded["limits"]["choice_calls"], 96)
            self.assertEqual(loaded["limits"]["total_calls"], 128)

    def test_attempt_timeout_uses_remaining_call_and_phase_wall_budgets(self):
        self.assertEqual(bounded_attempt_timeout(cumulative_call_seconds=7195, phase_wall_seconds=0), 5)
        self.assertEqual(bounded_attempt_timeout(cumulative_call_seconds=0, phase_wall_seconds=10795), 5)
        with self.assertRaisesRegex(ManifestError, "no inference time remains"):
            bounded_attempt_timeout(cumulative_call_seconds=7200, phase_wall_seconds=0)

    def test_runner_total_timeout_cancels_multi_await_provider_operation(self):
        async def slow_operation():
            await asyncio.sleep(0.05)
            await asyncio.sleep(0.05)
            return "late"
        with self.assertRaises(TimeoutError):
            asyncio.run(runner._with_total_timeout(slow_operation(), 0.01))

    def test_score_post_entrypoint_enforces_total_timeout(self):
        class SlowClient:
            async def post(self, *args, **kwargs):
                await asyncio.sleep(0.05)
                return "late response body"
        batch = {"request_json": "frozen"}
        with self.assertRaises(TimeoutError):
            asyncio.run(runner._post_score_with_deadline(SlowClient(), "http://127.0.0.1/v1/systemone",
                                                         batch, 0.01))

    def test_choice_entrypoint_bounds_profile_and_inference_awaits_together(self):
        class SlowProvider:
            async def choose(self, packet):
                for _ in range(4):
                    await asyncio.sleep(0.02)
                return "late choice", {}
        with self.assertRaises(TimeoutError):
            asyncio.run(runner._choose_with_deadline(SlowProvider(), {}, 0.03))

    def test_choice_phase_wall_clock_ignores_idle_gap_but_keeps_global_call_time(self):
        from datetime import datetime, timedelta, timezone
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            manifest_path, ledger_path = root / "score.json", root / "ledger.json"
            profile = {"model": "d1:3b", "profile_sha256": "a" * 64}
            parent = freeze_run_manifest(
                manifest_path=manifest_path, ledger_path=ledger_path, experiment_id="phase-budget",
                approved_jit_sha256="b" * 64, code_commit="commit", case_manifest_sha256="c" * 64,
                score_call_ids=["score-1"], choice_call_ids=[],
                score_request_sha256={"score-1": "d" * 64}, choice_request_sha256={},
                choice_cost_manifest_sha256={}, profile=profile)
            parent = load_manifest(manifest_path, parent["manifest_sha256"])
            ledger = open_ledger(parent)
            reserve_attempt(parent, ledger, phase="score", call_id="score-1",
                            request_sha256="d" * 64, request_body="score")
            finish_attempt(parent, ledger, call_id="score-1", status="completed",
                           elapsed_seconds=7198, input_tokens=1)
            old = (datetime.now(timezone.utc) - timedelta(hours=9)).isoformat()
            ledger["created_at_utc"] = old
            ledger["phase_started_at_utc"]["initial:score"] = old
            ledger["attempts"][0]["started_at_utc"] = old
            ledger["results"][0]["elapsed_seconds"] = 7198
            from tools.memory_eval.run_manifest import atomic_save_ledger
            atomic_save_ledger(parent, ledger)
            choice_path = root / "choice.json"
            choice = freeze_run_manifest(
                manifest_path=choice_path, ledger_path=ledger_path, experiment_id="phase-budget",
                approved_jit_sha256="e" * 64, code_commit="commit", case_manifest_sha256="c" * 64,
                score_call_ids=[], choice_call_ids=["choice-1"], score_request_sha256={},
                choice_request_sha256={"choice-1": "f" * 64},
                choice_cost_manifest_sha256={"choice-1": "1" * 64}, profile=profile,
                amendment_id="choice-stage", parent_manifest_sha256=parent["manifest_sha256"])
            choice = load_manifest(choice_path, choice["manifest_sha256"])
            resumed = open_ledger(choice)
            timeout = reserve_attempt(choice, resumed, phase="choice", call_id="choice-1",
                                      request_sha256="f" * 64, request_body="choice")
            self.assertLessEqual(timeout, 2)
        self.assertIn("choice-stage:choice", resumed["phase_started_at_utc"])

    def test_new_score_stage_gets_fresh_wall_budget_after_idle_but_keeps_global_call_time(self):
        from datetime import datetime, timedelta, timezone
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            ledger_path = root / "ledger.json"
            profile = {"model": "d1:3b", "profile_sha256": "a" * 64}
            first_path = root / "first.json"
            first = freeze_run_manifest(
                manifest_path=first_path, ledger_path=ledger_path, experiment_id="stage-clock",
                approved_jit_sha256="b" * 64, code_commit="commit", case_manifest_sha256="c" * 64,
                score_call_ids=["score-old"], choice_call_ids=[],
                score_request_sha256={"score-old": "d" * 64}, choice_request_sha256={},
                choice_cost_manifest_sha256={}, profile=profile)
            first_data = json.loads(first_path.read_text(encoding="utf-8"))
            first_data.pop("stage_id")
            first_data.pop("stage_receipt")
            first_data.pop("stage_receipt_sha256")
            first_data.pop("manifest_sha256")
            first_data["manifest_sha256"] = sha256(first_data)
            first_path.write_text(json.dumps(first_data), encoding="utf-8")
            first = first_data
            first = load_manifest(first_path, first["manifest_sha256"])
            ledger = open_ledger(first)
            reserve_attempt(first, ledger, phase="score", call_id="score-old",
                            request_sha256="d" * 64, request_body="old score")
            finish_attempt(first, ledger, call_id="score-old", status="completed",
                           elapsed_seconds=7000, input_tokens=1)
            old = (datetime.now(timezone.utc) - timedelta(hours=9)).isoformat()
            ledger["phase_started_at_utc"]["score"] = old
            from tools.memory_eval.run_manifest import atomic_save_ledger
            atomic_save_ledger(first, ledger)
            next_path = root / "next.json"
            receipt = {"call_ids": ["score-new"], "request_sha256": ["f" * 64]}
            next_stage = freeze_run_manifest(
                manifest_path=next_path, ledger_path=ledger_path, experiment_id="stage-clock",
                approved_jit_sha256="e" * 64, code_commit="next-commit", case_manifest_sha256="c" * 64,
                score_call_ids=["score-new"], choice_call_ids=[],
                score_request_sha256={"score-new": "f" * 64}, choice_request_sha256={},
                choice_cost_manifest_sha256={}, profile=profile,
                amendment_id="score-order-stage", parent_manifest_sha256=first["manifest_sha256"],
                stage_receipt=receipt)
            next_stage = load_manifest(next_path, next_stage["manifest_sha256"])
            resumed = open_ledger(next_stage)
            timeout = reserve_attempt(next_stage, resumed, phase="score", call_id="score-new",
                                      request_sha256="f" * 64, request_body="new score")
            self.assertGreater(timeout, 150)
            self.assertLessEqual(timeout, 200)
            self.assertIn("score-order-stage:score", resumed["phase_started_at_utc"])
            self.assertEqual(resumed["attempts"][-1]["stage_id"], "score-order-stage")

    def test_score_map_requires_every_candidate_and_rejects_bool(self):
        fixture = case([record("a", 1), record("b", 2)])
        self.assertTrue(validate_score_map(fixture, {"m000": 1.0}))
        self.assertTrue(validate_score_map(fixture, {"m000": True, "m001": 2.0}))

    def test_score_request_hash_and_response_are_complete_and_typed(self):
        fixture = with_frozen_packet(case([record("b", 1), record("a", 2)]))
        batches = build_score_batches(fixture)
        self.assertEqual(batches[0]["candidate_ids"], ["m000", "m001"])
        self.assertEqual(len(batches[0]["request_sha256"]), 64)
        legend = {str(index): text for index, text in enumerate(SCORE_CRITERIA)}
        good = {"model": "d1:3b", "answers": {key: {
            "type": "score", "score": 1.5, "legend": legend,
            "probabilities": {"0": .1, "1": .2, "2": .6, "3": .1}, "confidence": .7}
            for key in batches[0]["candidate_ids"]}}
        self.assertEqual(parse_score_response(batches[0], good), {"m000": 1.5, "m001": 1.5})
        bad = {"answers": {"m000": good["answers"]["m000"]}}
        with self.assertRaises(CaseError):
            parse_score_response(batches[0], bad)
        for mutate in (lambda answer: answer.pop("legend"),
                       lambda answer: answer.update(legend={**legend, "0": "wrong"}),
                       lambda answer: answer.pop("confidence"),
                       lambda answer: answer.update(confidence=1.1)):
            malformed = {"answers": {key: dict(value) for key, value in good["answers"].items()}}
            for answer in malformed["answers"].values():
                mutate(answer)
            with self.assertRaises(CaseError):
                parse_score_response(batches[0], malformed)

    def test_score_request_shows_full_correction_component_but_scores_one_candidate(self):
        fixture = with_frozen_packet(case([record("report", 1),
                                           record("correction", 2, parent="report"),
                                           record("unrelated", 3)]))
        id_by_source = {source: candidate_id for candidate_id, source in candidate_ids(fixture).items()}
        requests = {}
        for batch in build_score_batches(fixture):
            requests.update(batch["request"]["questions"])
        contexts = {}
        for candidate_id, question in requests.items():
            encoded = question["instructions"][len(SCORE_INSTRUCTIONS):]
            contexts[candidate_id] = json.loads(encoded)
            self.assertEqual(contexts[candidate_id]["candidate_id_to_score"], candidate_id)
        root_id, child_id, unrelated_id = (id_by_source[f"syn:{name}"]
                                           for name in ("report", "correction", "unrelated"))
        expected_pair = {"report", "correction"}
        for candidate_id, own_name in ((root_id, "report"), (child_id, "correction")):
            context = contexts[candidate_id]
            self.assertEqual(context["candidate_memory"]["synthetic_source_id"], own_name)
            self.assertEqual({row["synthetic_source_id"] for row in context["linked_correction_context"]},
                             expected_pair)
        self.assertEqual(contexts[unrelated_id]["candidate_memory"]["synthetic_source_id"], "unrelated")
        self.assertEqual(contexts[unrelated_id]["linked_correction_context"], [])

    def test_score_rubric_order_pairs_are_exact_and_nonvacuous(self):
        fixture = with_frozen_packet(case([record("report", 1, seq=1),
                                           record("correction", 2, parent="report", seq=2),
                                           record("singleton", 3, seq=3),
                                           record("plain", 4, seq=4)]))
        baseline = build_score_batches(fixture)
        chronological = build_score_batches(fixture, rubric_id="correction-aware-v2",
                                             correction_context_order="chronological")
        reverse = build_score_batches(fixture, rubric_id="correction-aware-v2",
                                      correction_context_order="reverse_chronological")
        self.assertEqual(len(baseline), 1)
        self.assertEqual(len(chronological), 1)
        self.assertEqual(len(reverse), 1)
        self.assertEqual(normalize_score_order_batch(chronological[0]),
                         normalize_score_order_batch(reverse[0]))
        assert_score_order_pair(chronological, reverse)
        baseline_q = baseline[0]["request"]["questions"]
        c_q = chronological[0]["request"]["questions"]
        r_q = reverse[0]["request"]["questions"]
        self.assertEqual(set(c_q), set(baseline_q))
        self.assertEqual(c_q["m000"]["criteria"], CORRECTION_AWARE_SCORE_CRITERIA)
        contexts = [json.loads(q["instructions"].split("Candidate and linked context: ", 1)[-1])
                    for q in c_q.values()]
        singleton = next(item for item in contexts if item["candidate_memory"]["synthetic_source_id"] == "singleton")
        self.assertEqual(singleton["linked_correction_context"], [])
        self.assertNotEqual(c_q["m000"]["instructions"], r_q["m000"]["instructions"])
        interleaved = _interleave_score_order_batches(
            chronological, reverse, seed=20261212, expected_batches=1)
        repeated = _interleave_score_order_batches(
            chronological, reverse, seed=20261212, expected_batches=1)
        self.assertEqual(interleaved["receipt"], repeated["receipt"])
        self.assertEqual(len(interleaved["batches"]), 2)
        self.assertEqual({batch["correction_context_order"]
                          for batch in interleaved["batches"]},
                         {"chronological", "reverse_chronological"})
        with self.assertRaisesRegex(CaseError, "inventory"):
            interleave_score_order_batches(chronological, reverse)
        altered = json.loads(json.dumps(reverse[0]))
        altered["rubric_receipt"]["expected_legend"]["0"] = "wrong legend"
        with self.assertRaisesRegex(CaseError, "receipt"):
            validate_score_batch_rubric(altered)
        wrong_legend = {str(index): text for index, text in enumerate(SCORE_CRITERIA)}
        answer = {"type": "score", "score": 1.0,
                  "probabilities": {"0": .1, "1": .7, "2": .1, "3": .1},
                  "confidence": .8, "legend": wrong_legend}
        payload = {"answers": {key: dict(answer) for key in chronological[0]["candidate_ids"]}}
        with self.assertRaisesRegex(CaseError, "legend"):
            parse_score_response(chronological[0], payload)

    def test_score_order_pair_rejects_one_misordered_component_among_two(self):
        fixture = with_frozen_packet(case([record("old-a", 1, seq=1),
                                           record("new-a", 2, parent="old-a", seq=2),
                                           record("old-b", 3, seq=3),
                                           record("new-b", 4, parent="old-b", seq=4),
                                           record("singleton", 5, seq=5)]))
        chronological = build_score_batches(fixture, rubric_id="correction-aware-v2",
                                             correction_context_order="chronological")
        reverse = build_score_batches(fixture, rubric_id="correction-aware-v2",
                                      correction_context_order="reverse_chronological")
        mutated = json.loads(json.dumps(reverse[0]))
        for question in mutated["request"]["questions"].values():
            context = json.loads(question["instructions"].split(
                "Candidate and linked context: ", 1)[1])
            if context["candidate_memory"].get("synthetic_source_id") in {"old-a", "new-a"}:
                context["linked_correction_context"].reverse()
                marker = "Candidate and linked context: "
                question["instructions"] = question["instructions"].split(marker, 1)[0] + marker + json.dumps(
                        context, ensure_ascii=False, separators=(",", ":"))
        body = json.dumps(mutated["request"], ensure_ascii=False, separators=(",", ":"))
        mutated["request_json"] = body
        mutated["request_sha256"] = hashlib.sha256(body.encode("utf-8")).hexdigest()
        with self.assertRaisesRegex(CaseError, "exact reverse"):
            assert_score_order_pair(chronological, [mutated, *reverse[1:]])

        wrong_chronological = json.loads(json.dumps(chronological[0]))
        wrong_reverse = json.loads(json.dumps(reverse[0]))
        for batch in (wrong_chronological, wrong_reverse):
            for question in batch["request"]["questions"].values():
                context = json.loads(question["instructions"].split(
                    "Candidate and linked context: ", 1)[1])
                if context["candidate_memory"].get("synthetic_source_id") in {"old-a", "new-a"}:
                    context["linked_correction_context"].reverse()
                    marker = "Candidate and linked context: "
                    question["instructions"] = question["instructions"].split(marker, 1)[0] + marker + json.dumps(
                        context, ensure_ascii=False, separators=(",", ":"))
            body = json.dumps(batch["request"], ensure_ascii=False, separators=(",", ":"))
            batch["request_json"] = body
            batch["request_sha256"] = hashlib.sha256(body.encode("utf-8")).hexdigest()
        with self.assertRaisesRegex(CaseError, "total-key order"):
            assert_score_order_pair([wrong_chronological, *chronological[1:]],
                                    [wrong_reverse, *reverse[1:]])

    def test_correction_score_runner_requires_reconstructable_24_pair_receipt_before_network(self):
        fixture = with_frozen_packet(case([record("old", 1, seq=1),
                                           record("new", 2, parent="old", seq=2)]))
        chronological = build_score_batches(fixture, rubric_id="correction-aware-v2",
                                             correction_context_order="chronological")[0]
        reverse = build_score_batches(fixture, rubric_id="correction-aware-v2",
                                      correction_context_order="reverse_chronological")[0]
        chron_batches, reverse_batches = [], []
        for index in range(24):
            left, right = json.loads(json.dumps(chronological)), json.loads(json.dumps(reverse))
            left["call_id"] = f"family-v2-chronological-{index:02d}"
            right["call_id"] = f"family-v2-reverse_chronological-{index:02d}"
            chron_batches.append(left)
            reverse_batches.append(right)
        interleaved = _interleave_score_order_batches(
            chron_batches, reverse_batches, seed=20261212, expected_batches=24)
        batches = interleaved["batches"]
        manifest = {"stage_receipt": interleaved["receipt"],
                    "score_call_ids": [batch["call_id"] for batch in batches]}
        runner.validate_score_stage_receipt(batches, manifest)

        with self.assertRaisesRegex(CaseError, "requires a frozen interleaving receipt"):
            runner.validate_score_stage_receipt(batches, {"score_call_ids": manifest["score_call_ids"]})
        wrong_seed = json.loads(json.dumps(manifest))
        wrong_seed["stage_receipt"]["seed"] = 20261211
        with self.assertRaisesRegex(CaseError, "seed or scope"):
            runner.validate_score_stage_receipt(batches, wrong_seed)
        wrong_digest = json.loads(json.dumps(manifest))
        wrong_digest["stage_receipt"]["interleaving_sha256"] = "0" * 64
        with self.assertRaisesRegex(CaseError, "digest"):
            runner.validate_score_stage_receipt(batches, wrong_digest)
        non_interleaved = json.loads(json.dumps(manifest))
        non_interleaved["score_call_ids"][0], non_interleaved["score_call_ids"][1] = (
            non_interleaved["score_call_ids"][1], non_interleaved["score_call_ids"][0])
        with self.assertRaisesRegex(CaseError, "frozen 48-call receipt"):
            runner.validate_score_stage_receipt(batches, non_interleaved)

        corrupted = json.loads(json.dumps(batches))
        target_id = corrupted[0]["call_id"]
        binding = next(item for item in manifest["stage_receipt"]["pair_bindings"]
                       if target_id in item["interleaved_call_ids"])
        target_batch = next(item for item in corrupted if item["call_id"] == binding["reverse_chronological_call_id"])
        for question in target_batch["request"]["questions"].values():
            context = json.loads(question["instructions"].split("Candidate and linked context: ", 1)[1])
            context["linked_correction_context"].reverse()
            marker = "Candidate and linked context: "
            question["instructions"] = question["instructions"].split(marker, 1)[0] + marker + json.dumps(
                context, ensure_ascii=False, separators=(",", ":"))
        body = json.dumps(target_batch["request"], ensure_ascii=False, separators=(",", ":"))
        target_batch["request_json"] = body
        target_batch["request_sha256"] = hashlib.sha256(body.encode("utf-8")).hexdigest()
        corrupt_manifest = json.loads(json.dumps(manifest))
        hash_index = corrupt_manifest["stage_receipt"]["call_ids"].index(target_id)
        corrupt_manifest["stage_receipt"]["request_sha256"][hash_index] = target_batch["request_sha256"]
        unsigned = {key: value for key, value in corrupt_manifest["stage_receipt"].items()
                    if key != "interleaving_sha256"}
        corrupt_manifest["stage_receipt"]["interleaving_sha256"] = hashlib.sha256(
            canonical_json(unsigned).encode("utf-8")).hexdigest()
        with self.assertRaisesRegex(CaseError, "exact reverse"):
            runner.validate_score_stage_receipt(corrupted, corrupt_manifest)

        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            ids = manifest["score_call_ids"]
            request_hashes = {batch["call_id"]: batch["request_sha256"] for batch in batches}
            path = root / "run.json"
            frozen = freeze_run_manifest(
                manifest_path=path, ledger_path=root / "ledger.json", experiment_id="strict-stage",
                approved_jit_sha256="a" * 64, code_commit="commit", case_manifest_sha256="b" * 64,
                score_call_ids=ids, choice_call_ids=[], score_request_sha256=request_hashes,
                choice_request_sha256={}, choice_cost_manifest_sha256={}, profile={"model": "d1:3b"})
            with mock.patch.object(runner.httpx, "AsyncClient") as client:
                with self.assertRaisesRegex(CaseError, "requires a frozen interleaving receipt"):
                    asyncio.run(runner.run_score_batches(
                        batches, base_url="http://127.0.0.1:11434", manifest_path=path,
                        manifest_sha256=frozen["manifest_sha256"]))
                client.assert_not_called()
            self.assertFalse((root / "ledger.json").exists())

    def test_token_matched_control_uses_only_approved_neutral_observed_singletons(self):
        target_a = record("target-old", 1, parent=None)
        target_a.update({"subject_kind": "world", "subject_id": "target-fact", "predicate": "status",
                         "value": "open"})
        target_b = record("target-new", 2, parent="target-old")
        target_b.update({"subject_kind": "world", "subject_id": "target-fact",
                         "predicate": "status", "value": "closed"})
        controls = [record(f"control-{name}", n) for n, name in enumerate(("a", "b", "c", "d"), 3)]
        for index, row in enumerate(controls, 10):
            row.pop("synthetic_source_id")
            row["evidence_id"] = index
        fixture = with_frozen_packet(case([target_a, target_b, *controls]))
        sources = ["syn:target-old", "syn:target-new", *(f"obs:{index:012d}" for index in range(10, 14))]
        ids = {source: candidate_id for candidate_id, source in candidate_ids(fixture).items()}

        class MatchedOracle(FixtureCostOracle):
            def verify_binding(self, case_value, policy_id):
                super().verify_binding(case_value, policy_id)
                if policy_id != "R-v1":
                    raise CaseError("test cost fixture has an invalid policy")
            def cost(self, selected_ids):
                pair = set(selected_ids)
                values = {frozenset((ids["syn:target-old"], ids["syn:target-new"])): 100,
                          frozenset((ids["obs:000000000010"], ids["obs:000000000011"])): 96,
                          frozenset((ids["obs:000000000012"], ids["obs:000000000013"])): 104}
                return values.get(frozenset(pair), 10)

        oracle = MatchedOracle(fixture, "R-v1", {candidate_id: 10 for candidate_id in ids.values()})
        matched = find_token_matched_control_pair(
            fixture, ["syn:target-old", "syn:target-new"],
            approved_control_source_keys=sources[2:],
            independently_relevant_source_keys=[], cost_oracle=oracle, allow_test_costs=True)
        self.assertEqual(matched["selected_source_keys"], ["obs:000000000010", "obs:000000000011"])
        self.assertEqual(matched["relative_difference"], 0.04)
        self.assertEqual(matched["receipt"]["eligible_pairs_tested"], 6)
        with self.assertRaisesRegex(CaseError, "independently approved"):
            find_token_matched_control_pair(
                fixture, ["syn:target-old", "syn:target-new"],
                approved_control_source_keys=["obs:000000000010", "obs:000000000011"],
                independently_relevant_source_keys=["obs:000000000010", "obs:000000000011"],
                cost_oracle=oracle, allow_test_costs=True)

    def test_projection_keeps_full_understanding_common_while_selected_evidence_changes(self):
        old = record("old", 1)
        old.update({"subject_kind": "world", "subject_id": "route-a", "predicate": "status",
                    "value": "open"})
        new = record("new", 2, parent="old")
        new.update({"subject_kind": "world", "subject_id": "route-a", "predicate": "status",
                    "value": "closed"})
        fixture = with_frozen_packet(case([old, new]))
        ids = candidate_ids(fixture)
        source_by_id = ids
        empty = project_packet(fixture["frozen_packet"], owner_id=str(fixture["owner_id"]),
                               as_of=fixture["as_of"], full_ledger=fixture["owner_ledger"],
                               selected_source_keys=[])
        selected = project_packet(fixture["frozen_packet"], owner_id=str(fixture["owner_id"]),
                                  as_of=fixture["as_of"], full_ledger=fixture["owner_ledger"],
                                  selected_source_keys=[source_by_id["m000"], source_by_id["m001"]])
        self.assertNotEqual(empty["known_evidence"], selected["known_evidence"])
        self.assertEqual(empty["known_understanding"], selected["known_understanding"])

    def test_reserved_pair_is_skipped_as_a_whole_when_budget_too_small(self):
        fixture = case([record("report", 1), record("correction", 2, parent="report"), record("other", 3)])
        score_map = scoring(fixture, {"report": 1, "correction": 2, "other": 0})
        ids = {key: candidate_id for candidate_id, key in candidate_ids(fixture).items()}
        costs = {ids["syn:report"]: 800, ids["syn:correction"]: 800, ids["syn:other"]: 1}
        result = select_with_costs(fixture, "HR-v1", score_map, costs)
        self.assertEqual(result["selected_ids"], [ids["syn:other"]])
        self.assertEqual(result["reserve_ineligible"], "reserve_ineligible_over_budget")

    def test_package_import_has_no_django_or_environment_side_effect(self):
        repo = Path(__file__).resolve().parents[1]
        code = ("import os,sys; before=dict(os.environ); import tools.memory_eval, "
                "tools.memory_eval.contracts, tools.memory_eval.selectors; "
                "assert 'django' not in sys.modules; assert before == dict(os.environ)")
        result = subprocess.run([sys.executable, "-c", code], cwd=repo, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_projection_keeps_selected_ledger_separate_from_full_understanding(self):
        os.environ.setdefault("DJANGO_SECRET_KEY", "memory-eval-unit-test")
        os.environ.setdefault("DB_USER", "unused")
        os.environ.setdefault("DB_PASSWORD", "unused")
        os.environ.setdefault("DB_PORT", "3306")
        os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
        import django
        django.setup()
        from tools.memory_eval.packets import project_packet

        ledger = [
            {"evidence_id": 1, "run_id": "run", "owner_id": "owner", "subject_kind": "world",
             "subject_id": "room", "predicate": "status", "value": "closed", "kind": "reported",
             "source": "front-desk", "learned_at": 1, "effective_at": 1, "source_event_sequence": 1},
            {"evidence_id": 2, "run_id": "run", "owner_id": "owner", "subject_kind": "world",
             "subject_id": "room", "predicate": "status", "value": "open", "kind": "observed",
             "source": "direct-check", "learned_at": 2, "effective_at": 2, "source_event_sequence": 2,
             "correction_of_id": 1},
        ]
        packet = project_packet({}, owner_id="owner", as_of=2, full_ledger=ledger,
                                selected_source_keys=["obs:000000000002"])
        self.assertEqual(len(packet["known_evidence"]), 1)
        self.assertEqual(packet["known_evidence"][0]["value"], "open")
        self.assertEqual(len(packet["known_understanding"]), 1)
        self.assertEqual(packet["known_understanding"][0]["status"], "corrected")

        branch = [
            {"evidence_id": 11, "run_id": "run", "owner_id": "owner", "subject_kind": "world",
             "subject_id": "room", "predicate": "status", "value": "unknown", "kind": "reported",
             "source": "initial-report", "learned_at": 1, "effective_at": 1, "source_event_sequence": 11},
            {"evidence_id": 12, "run_id": "run", "owner_id": "owner", "subject_kind": "world",
             "subject_id": "room", "predicate": "status", "value": "open", "kind": "observed",
             "source": "direct-check-a", "learned_at": 2, "effective_at": 2, "source_event_sequence": 12,
             "correction_of_id": 11},
            {"evidence_id": 13, "run_id": "run", "owner_id": "owner", "subject_kind": "world",
             "subject_id": "room", "predicate": "status", "value": "closed", "kind": "observed",
             "source": "direct-check-b", "learned_at": 2, "effective_at": 2, "source_event_sequence": 13,
             "correction_of_id": 11},
        ]
        disputed = project_packet({}, owner_id="owner", as_of=2, full_ledger=branch,
                                  selected_source_keys=["obs:000000000012", "obs:000000000013"])
        self.assertEqual(disputed["known_understanding"][0]["status"], "disputed")
        with self.assertRaises(CaseError):
            project_packet({}, owner_id="owner", as_of=2,
                           full_ledger=[{**ledger[0], "owner_id": "third-party"}],
                           selected_source_keys=["obs:000000000001"])


class ExactTokenAdmissionTests(unittest.TestCase):
    def _request_json(self, state="short state"):
        return json.dumps({
            "model": "d1:3b",
            "state": state,
            "questions": {
                "m000": {"type": "score", "instructions": "Rate the memory.",
                         "criteria": ["not relevant", "relevant"]}
            },
        }, ensure_ascii=False, separators=(",", ":"))

    def test_exact_counts_admit_multibyte_request_when_byte_diagnostic_exceeds_ceiling(self):
        class OneTokenPerSegment:
            def encode(self, text, add_special_tokens=False):
                return type("Encoding", (), {"ids": [1] if text else []})()

        request_json = self._request_json("é" * 9_000)
        with mock.patch.object(context_admission, "_load_tokenizer_config", return_value=({}, [])):
            exact = context_admission._exact_score_packing_results(request_json, [], OneTokenPerSegment())
            byte_bounds = context_admission.d1_score_byte_bounds(request_json, [])
        self.assertGreater(byte_bounds[0]["request_utf8_byte_upper_bound"], 16_383)
        self.assertTrue(all(row["request_input_tokens"] <= 16_383
                            and row["largest_row_input_tokens"] <= 16_383 for row in exact))

    def test_exact_16384_row_is_rejected_for_row_limit_reason(self):
        packing = [{"set_size": 2, "largest_row_input_tokens": 16_384,
                    "request_input_tokens": 16_384}]
        with self.assertRaisesRegex(CaseError, "row exceeds"):
            context_admission._assert_exact_packing_limits("case-row", packing, 16_383)

    def test_exact_16384_request_sum_is_rejected_for_request_limit_reason(self):
        packing = [{"set_size": 2, "largest_row_input_tokens": 8_192,
                    "request_input_tokens": 16_384}]
        with self.assertRaisesRegex(CaseError, "request sum exceeds"):
            context_admission._assert_exact_packing_limits("case-sum", packing, 16_383)

    def test_legacy_byte_receipt_is_recognized_but_cannot_authorize_exact_admission(self):
        with self.assertRaisesRegex(CaseError, "legacy byte-bound receipt cannot authorize"):
            context_admission._validate_exact_receipt_version({
                "receipt_version": "ollama-d1-native-score-context-byte-upper-bound-v1",
                "admission_basis": "utf8_byte_upper_bound_not_exact_token_count",
                "all_admitted": True,
            })

    def test_ordered_request_set_digest_matches_independent_canonical_recomputation(self):
        batches = [
            {"call_id": "b", "request_json": '{"model":"d1:3b","state":"β"}'},
            {"call_id": "a", "request_json": '{"model":"d1:3b","state":"α"}'},
        ]
        expected_rows = [{"call_id": batch["call_id"],
                          "request_sha256": hashlib.sha256(batch["request_json"].encode("utf-8")).hexdigest()}
                         for batch in batches]
        independent = hashlib.sha256(json.dumps(
            expected_rows, sort_keys=True, ensure_ascii=False, separators=(",", ":")
        ).encode("utf-8")).hexdigest()
        self.assertEqual(score_request_set_sha256(batches), independent)
        self.assertNotEqual(score_request_set_sha256(batches), score_request_set_sha256(list(reversed(batches))))

    def test_invalid_endpoint_matrix_fails_before_manifest_or_ledger_access(self):
        invalid = [
            "http://127.0.0.1:11537", "https://127.0.0.1:11434", "http://localhost:11434",
            "http://127.0.0.2:11434", "http://user@127.0.0.1:11434",
            "http://127.0.0.1:11434/", "http://127.0.0.1:11434/path",
            "http://127.0.0.1:11434?x=1", "http://127.0.0.1:11434#fragment",
            "http://127.0.0.1:11435", "http://127.0.0.1:abc",
        ]
        self.assertEqual(runner._validate_local_endpoint("http://127.0.0.1:11434"),
                         "http://127.0.0.1:11434")
        with mock.patch.object(runner, "load_manifest") as load_manifest, \
                mock.patch.object(runner, "open_ledger") as open_ledger:
            for endpoint in invalid:
                with self.subTest(endpoint=endpoint), self.assertRaisesRegex(CaseError, "provider URL"):
                    asyncio.run(runner.run_score_batches(
                        [], base_url=endpoint, manifest_path="unreadable-manifest",
                        manifest_sha256="0" * 64))
            load_manifest.assert_not_called()
            open_ledger.assert_not_called()

    def test_direct_client_ignores_ambient_proxy_and_uses_loopback(self):
        async def exercise():
            seen = {"direct": 0, "proxy": 0}

            async def respond(reader, writer, which):
                try:
                    await reader.readuntil(b"\r\n\r\n")
                    seen[which] += 1
                    body = b"ok"
                    writer.write(b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\nConnection: close\r\n\r\nok")
                    await writer.drain()
                finally:
                    writer.close()
                    await writer.wait_closed()

            direct = await asyncio.start_server(lambda r, w: respond(r, w, "direct"), "127.0.0.1", 0)
            proxy = await asyncio.start_server(lambda r, w: respond(r, w, "proxy"), "127.0.0.1", 0)
            direct_port = direct.sockets[0].getsockname()[1]
            proxy_port = proxy.sockets[0].getsockname()[1]
            proxy_url = f"http://127.0.0.1:{proxy_port}"
            env = {"HTTP_PROXY": proxy_url, "http_proxy": proxy_url,
                   "HTTPS_PROXY": proxy_url, "https_proxy": proxy_url,
                   "ALL_PROXY": proxy_url, "all_proxy": proxy_url,
                   "NO_PROXY": "", "no_proxy": ""}
            try:
                with mock.patch.dict(os.environ, env):
                    async with runner._new_http_client(timeout=2) as client:
                        response = await client.get(f"http://127.0.0.1:{direct_port}/probe")
                self.assertEqual(response.status_code, 200)
                self.assertEqual(seen, {"direct": 1, "proxy": 0})
            finally:
                direct.close()
                proxy.close()
                await direct.wait_closed()
                await proxy.wait_closed()

        asyncio.run(exercise())

    def test_receipt_builder_and_validator_bind_raw_artifact_and_manifest_one_way(self):
        class OneTokenPerSegment:
            def encode(self, text, add_special_tokens=False):
                return type("Encoding", (), {"ids": [1] if text else []})()

        from tools.memory_eval.run_manifest import canonical_json
        from world.provider_catalog import SYSTEM_ONE_VERIFIED_PROFILE

        body = self._request_json("é" * 9_000)
        batch = {"call_id": "run5-score-01", "request_json": body,
                 "request_sha256": hashlib.sha256(body.encode("utf-8")).hexdigest()}
        config = {"model": {"type": "BPE"}, "normalizer": None,
                  "pre_tokenizer": {"type": "Sequence", "pretokenizers": []}, "added_tokens": []}
        profile = SYSTEM_ONE_VERIFIED_PROFILE.model_dump(mode="json")
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            artifact_path = root / "requests.json"
            artifact_path.write_text(json.dumps({"artifact_version": 1, "requests": [batch]},
                                                ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            receipt_path = root / "admission.json"
            with mock.patch.object(context_admission, "_load_tokenizer_config", return_value=(config, [])), \
                    mock.patch.object(context_admission, "_load_exact_tokenizer", return_value=OneTokenPerSegment()):
                written = context_admission.write_score_context_admission(
                    artifact_path, receipt_path, approved_jit_sha256="a" * 64)
                binding = written["manifest_binding"]
                manifest = freeze_run_manifest(
                    manifest_path=root / "manifest.json", ledger_path=root / "ledger.json",
                    experiment_id="exact-token-test", approved_jit_sha256="a" * 64,
                    code_commit="commit", case_manifest_sha256="b" * 64,
                    score_call_ids=[batch["call_id"]], choice_call_ids=[],
                    score_request_sha256={batch["call_id"]: batch["request_sha256"]},
                    choice_request_sha256={}, choice_cost_manifest_sha256={},
                    profile=profile, score_context_admission=binding)
                context_admission.validate_score_context_admission([batch], manifest)
                saved_receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
                self.assertNotIn("manifest_sha256", saved_receipt)

                artifact_path.write_text(artifact_path.read_text(encoding="utf-8") + " ", encoding="utf-8")
                with self.assertRaisesRegex(CaseError, "file hash mismatch"):
                    context_admission.validate_score_context_admission([batch], manifest)

            with tempfile.TemporaryDirectory() as legacy_dir:
                legacy = freeze_run_manifest(
                    manifest_path=Path(legacy_dir) / "manifest.json",
                    ledger_path=Path(legacy_dir) / "ledger.json", experiment_id="legacy",
                    approved_jit_sha256="a" * 64, code_commit="commit",
                    case_manifest_sha256="b" * 64, score_call_ids=[], choice_call_ids=[],
                    score_request_sha256={}, choice_request_sha256={},
                    choice_cost_manifest_sha256={}, profile=profile)
                self.assertNotIn("score_context_admission", legacy)
                unsigned = {key: value for key, value in legacy.items() if key != "manifest_sha256"}
                self.assertEqual(legacy["manifest_sha256"], sha256(unsigned))

    def test_exclusive_receipt_install_is_atomic_when_two_writers_race(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            target = Path(temp_dir) / "receipt.json"
            after_temp_created = threading.Barrier(2)
            before_legacy_replace = threading.Barrier(2)
            original_mkstemp = tempfile.mkstemp
            original_replace = os.replace
            succeeded = []
            errors = []

            def synchronized_mkstemp(*args, **kwargs):
                result = original_mkstemp(*args, **kwargs)
                after_temp_created.wait(timeout=5)
                return result

            def synchronized_replace(source, destination):
                before_legacy_replace.wait(timeout=5)
                return original_replace(source, destination)

            def write(value):
                try:
                    manifest_module._write_json_atomic(target, {"value": value}, exclusive=True)
                    succeeded.append(value)
                except Exception as error:
                    errors.append(error)

            with mock.patch.object(manifest_module.tempfile, "mkstemp", synchronized_mkstemp), \
                    mock.patch.object(manifest_module.os, "replace", synchronized_replace):
                writers = [threading.Thread(target=write, args=(value,)) for value in ("first", "second")]
                for writer in writers:
                    writer.start()
                for writer in writers:
                    writer.join(timeout=10)

            self.assertTrue(all(not writer.is_alive() for writer in writers))
            self.assertEqual(len(succeeded), 1)
            self.assertEqual(len(errors), 1)
            self.assertIsInstance(errors[0], CaseError)
            self.assertIn(json.loads(target.read_text(encoding="utf-8"))["value"], succeeded)


if __name__ == "__main__":
    unittest.main()

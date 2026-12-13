"""Production-tokenizer cost oracle bound to one frozen packet and policy."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

from .contracts import CaseError, candidate_ids, source_key, validate_score_case
from .packets import project_packet


def _canonical(value: Any) -> str:
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


def _sha(value: Any) -> str:
    return hashlib.sha256(_canonical(value).encode("utf-8")).hexdigest()


class TokenCostOracle:
    """Measures exact prompt deltas after production packet projection/building."""

    test_only = False

    def __init__(self, case: dict[str, Any], policy_id: str):
        self.packet = validate_score_case(case)
        self.case_packet_sha256 = _sha(case["frozen_packet"])
        self.owner_ledger_sha256 = _sha(case["owner_ledger"])
        self.policy_id = policy_id
        self.projection_mode = case.get("projection_mode", "production_full_ledger")
        if self.projection_mode != "production_full_ledger":
            raise CaseError("v1 token costs require production_full_ledger projection")
        self._case = case
        self._candidate_map = candidate_ids(case)
        self._candidate_pool_sha256 = _sha(sorted(case["candidates"], key=source_key))
        self._source_by_id = self._candidate_map.copy()
        self._candidate_id_by_source = {source: candidate_id
                                        for candidate_id, source in self._candidate_map.items()}
        from world.provider_catalog import SYSTEM_ONE_VERIFIED_PROFILE
        from world.systemone_context import count_prompt_tokens
        from .choice_requests import freeze_choice_request

        self._freeze_choice_request = freeze_choice_request
        self._count_prompt_tokens = count_prompt_tokens
        self._profile = SYSTEM_ONE_VERIFIED_PROFILE.model_dump(mode="json")
        source_paths = (
            Path(__file__),
            Path(__file__).with_name("packets.py"),
            Path(__file__).with_name("choice_requests.py"),
            Path(__file__).resolve().parents[2] / "world" / "decision.py",
            Path(__file__).resolve().parents[2] / "world" / "systemone_context.py",
        )
        self._calculation_sources = {
            path.relative_to(Path(__file__).resolve().parents[2]).as_posix():
            hashlib.sha256(path.read_bytes()).hexdigest()
            for path in source_paths
        }
        self._baseline_tokens = self._measure([])
        self._subset_deltas: dict[str, int] = {}
        self._subset_projection_hashes: dict[str, dict[str, str]] = {}
        self._single_item_deltas = {candidate_id: self.cost([candidate_id])
                                    for candidate_id in self._candidate_map}
        self._profile_sha256 = _sha(self._profile)

    def _measure(self, selected_ids: list[str]) -> int:
        source_keys = [self._source_by_id[item] for item in selected_ids]
        projected = project_packet(
            self._case["frozen_packet"], owner_id=str(self._case["owner_id"]),
            as_of=self._case["as_of"], full_ledger=self._case["owner_ledger"],
            selected_source_keys=source_keys,
        )
        from world.codex import DecisionPacket
        packet = DecisionPacket.model_validate(projected)
        frozen = self._freeze_choice_request(packet, self._profile["model"])
        return self._count_prompt_tokens(frozen["body"])

    def cost(self, selected_ids: list[str]) -> int:
        if len(set(selected_ids)) != len(selected_ids) or set(selected_ids) - set(self._candidate_map):
            raise CaseError("token cost requested for duplicate or unknown candidate IDs")
        ordered = list(selected_ids)
        key = _canonical(ordered)
        if key not in self._subset_deltas:
            delta = self._measure(ordered) - self._baseline_tokens
            if delta < 0:
                raise CaseError("selected packet token delta fell below the defined empty-evidence baseline")
            self._subset_deltas[key] = delta
            source_keys = [self._source_by_id[item] for item in ordered]
            projected = project_packet(
                self._case["frozen_packet"], owner_id=str(self._case["owner_id"]),
                as_of=self._case["as_of"], full_ledger=self._case["owner_ledger"],
                selected_source_keys=source_keys,
            )
            self._subset_projection_hashes[key] = {
                "known_evidence_sha256": _sha(projected["known_evidence"]),
                "known_understanding_sha256": _sha(projected["known_understanding"]),
            }
        return self._subset_deltas[key]

    def verify_binding(self, case: dict[str, Any], policy_id: str) -> None:
        if policy_id != self.policy_id or _sha(case.get("frozen_packet")) != self.case_packet_sha256:
            raise CaseError("token-cost manifest is bound to another packet or policy")
        if _sha(case.get("owner_ledger")) != self.owner_ledger_sha256:
            raise CaseError("token-cost manifest is bound to another owner ledger")
        if case.get("projection_mode", "production_full_ledger") != self.projection_mode:
            raise CaseError("token-cost manifest is bound to another projection mode")
        if set(candidate_ids(case)) != set(self._candidate_map):
            raise CaseError("token-cost manifest candidate universe changed")
        if _sha(sorted(case.get("candidates", []), key=source_key)) != self._candidate_pool_sha256:
            raise CaseError("token-cost manifest candidate pool content changed")

    def manifest(self) -> dict[str, Any]:
        tested_subsets = []
        for subset, delta in self._subset_deltas.items():
            ids = json.loads(subset)
            sources = [self._source_by_id[candidate_id] for candidate_id in ids]
            tested_subsets.append({
                "candidate_ids": ids,
                "source_keys": sources,
                "subset_sha256": _sha(sources),
                **self._subset_projection_hashes[subset],
                "incremental_prompt_tokens": delta,
            })
        body = {
            "artifact_version": 1,
            "policy_id": self.policy_id,
            "frozen_packet_sha256": self.case_packet_sha256,
            "owner_ledger_sha256": self.owner_ledger_sha256,
            "candidate_pool_sha256": self._candidate_pool_sha256,
            "projection_mode": self.projection_mode,
            "candidate_ids": list(self._candidate_map),
            "profile": self._profile,
            "profile_sha256": self._profile_sha256,
            "calculation_source_sha256": self._calculation_sources,
            "baseline": {"known_evidence": [], "known_understanding": "full eligible owner projection",
                         "prompt_tokens": self._baseline_tokens},
            "single_item_deltas": self._single_item_deltas,
            "tested_subsets": tested_subsets,
        }
        body["manifest_sha256"] = _sha(body)
        return body

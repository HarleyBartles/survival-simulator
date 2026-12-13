"""Canonical local Score request construction and response validation."""

from __future__ import annotations

import hashlib
import json
import math
import random
from typing import Any

from .contracts import CaseError, candidate_ids, correction_components, source_key, validate_case, validate_score_case


SCORE_INSTRUCTIONS = (
    "Rate the usefulness of exactly the identified owner-owned candidate memory for the frozen choice. "
    "Preserve perspective, source, time, uncertainty and explicit correction links; "
    "use linked correction records only to interpret that candidate's source, time, conflict or correction; "
    "do not score the linked group as one item, equate recency/word overlap with relevance, "
    "or infer preference from completion alone. Candidate and linked context: "
)
SCORE_CRITERIA = [
    "No information that could help understand this person's current decision or any offered option.",
    "Weak background or a duplicate that adds little beyond the packet.",
    "Useful information that could affect an offered option, expected result, relevant preference, constraint, alternative or correction.",
    "Critical information; losing it could materially misground the choice, especially direct experience, safety, conflict, correction or an otherwise unavailable alternative.",
]
CORRECTION_AWARE_SCORE_CRITERIA = [
    "This candidate does not help understand the person's current decision or any offered option.",
    "This candidate is weak background, duplicated, or a superseded claim with little current decision value.",
    "This candidate provides useful option context, preference, constraint, alternative, or correction relevant to the frozen choice.",
    "This candidate is critical because its current source-qualified claim or explicit correction could materially change the person's understanding of an offered option or expected result.",
]
CORRECTION_AWARE_SCORE_PREFIX = (
    "Judge only the identified candidate using the linked correction component as context. "
    "A later explicit correction is the person's latest reported or known claim for that fact, "
    "conditional on its source and time; it is not guaranteed objective truth. Score a superseded "
    "report for its current value separately from the correction. Preserve uncertainty and perspective. "
    "Constructed calibration example: an earlier report says an entrance is open and a later "
    "source-qualified correction says it is closed. For an offered action using that entrance, "
    "the later record may be critical; the superseded report may retain historical context but "
    "should not be treated as the current claim. This example is not a fact about any evaluated person. "
)
SCORE_RUBRICS = {
    "baseline-v1": {"instructions_prefix": SCORE_INSTRUCTIONS, "criteria": SCORE_CRITERIA,
                    "example": None},
    "correction-aware-v2": {"instructions_prefix": CORRECTION_AWARE_SCORE_PREFIX + SCORE_INSTRUCTIONS,
                             "criteria": CORRECTION_AWARE_SCORE_CRITERIA,
                             "example": "constructed entrance status report/correction"},
}


def canonical_json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), sort_keys=False)


def _context_order_key(record: dict[str, Any]) -> tuple[Any, ...]:
    sequence = record.get("source_event_sequence")
    return (record.get("learned_at", 0), record.get("effective_at", 0),
            0 if sequence is None else 1, 0 if sequence is None else sequence, source_key(record))


def _score_context_from_question(question: dict[str, Any], rubric_id: str) -> dict[str, Any]:
    prefix = SCORE_RUBRICS[rubric_id]["instructions_prefix"]
    instruction = question.get("instructions")
    if not isinstance(instruction, str) or not instruction.startswith(prefix):
        raise CaseError("Score question instructions differ from its frozen rubric")
    try:
        context = json.loads(instruction[len(prefix):])
    except (TypeError, json.JSONDecodeError) as exc:
        raise CaseError("Score question context is malformed") from exc
    if not isinstance(context, dict):
        raise CaseError("Score question context must be an object")
    return context


def _rubric_receipt(rubric_id: str) -> dict[str, Any]:
    rubric = SCORE_RUBRICS[rubric_id]
    receipt = {"rubric_id": rubric_id, "criteria": list(rubric["criteria"]),
               "expected_legend": {str(i): text for i, text in enumerate(rubric["criteria"])},
               "instructions_prefix_sha256": hashlib.sha256(
                   rubric["instructions_prefix"].encode("utf-8")).hexdigest(),
               "example": rubric["example"]}
    receipt["receipt_sha256"] = hashlib.sha256(canonical_json(receipt).encode("utf-8")).hexdigest()
    return receipt


def validate_score_batch_rubric(batch: dict[str, Any]) -> None:
    rubric_id = batch.get("rubric_id")
    if rubric_id not in SCORE_RUBRICS:
        raise CaseError("Score batch has an unknown rubric ID")
    expected_receipt = _rubric_receipt(rubric_id)
    receipt = batch.get("rubric_receipt")
    if receipt != expected_receipt:
        raise CaseError("Score batch rubric receipt is missing, altered or swapped")
    request_json = batch.get("request_json")
    if (not isinstance(request_json, str)
            or hashlib.sha256(request_json.encode("utf-8")).hexdigest() != batch.get("request_sha256")):
        raise CaseError("Score batch request hash is invalid")
    try:
        request = json.loads(request_json)
    except json.JSONDecodeError as exc:
        raise CaseError("Score batch request JSON is invalid") from exc
    if request != batch.get("request") or request.get("model") != "d1:3b":
        raise CaseError("Score batch receipt differs from its frozen request")
    questions = request.get("questions")
    if not isinstance(questions, dict) or list(questions) != batch.get("candidate_ids"):
        raise CaseError("Score batch questions differ from its candidate ID receipt")
    for question in questions.values():
        if question.get("type") != "score" or question.get("criteria") != expected_receipt["criteria"]:
            raise CaseError("Score question criteria differ from its frozen rubric")
        _score_context_from_question(question, rubric_id)


def normalize_score_order_batch(batch: dict[str, Any]) -> str:
    """Return request JSON with only linked-component order canonicalized."""
    validate_score_batch_rubric(batch)
    request = json.loads(batch["request_json"])
    rubric_id = batch["rubric_id"]
    prefix = SCORE_RUBRICS[rubric_id]["instructions_prefix"]
    for question in request["questions"].values():
        context = _score_context_from_question(question, rubric_id)
        linked = context.get("linked_correction_context", [])
        context["linked_correction_context"] = sorted(linked, key=canonical_json)
        question["instructions"] = prefix + canonical_json(context)
    return canonical_json(request)


def assert_score_order_pair(chronological: list[dict[str, Any]],
                            reverse_chronological: list[dict[str, Any]]) -> None:
    if len(chronological) != len(reverse_chronological) or not chronological:
        raise CaseError("paired Score orderings have different batch counts")
    changed_component = False
    for first, second in zip(chronological, reverse_chronological):
        validate_score_batch_rubric(first)
        validate_score_batch_rubric(second)
        if (first["rubric_id"] != "correction-aware-v2"
                or second["rubric_id"] != "correction-aware-v2"
                or first.get("correction_context_order") != "chronological"
                or second.get("correction_context_order") != "reverse_chronological"
                or first["candidate_ids"] != second["candidate_ids"]
                or first["request"]["state"] != second["request"]["state"]
                or list(first["request"]["questions"]) != list(second["request"]["questions"])):
            raise CaseError("paired Score orderings differ beyond component ordering")
        if normalize_score_order_batch(first) != normalize_score_order_batch(second):
            raise CaseError("paired Score request bodies differ beyond component ordering")
        for candidate_id in first["candidate_ids"]:
            a = _score_context_from_question(first["request"]["questions"][candidate_id], first["rubric_id"])
            b = _score_context_from_question(second["request"]["questions"][candidate_id], second["rubric_id"])
            if a["candidate_id_to_score"] != b["candidate_id_to_score"] or a["candidate_memory"] != b["candidate_memory"]:
                raise CaseError("paired Score candidate identity or memory changed")
            linked_a, linked_b = a["linked_correction_context"], b["linked_correction_context"]
            if linked_a != sorted(linked_a, key=_context_order_key):
                raise CaseError("chronological Score context differs from the frozen total-key order")
            if linked_b != list(reversed(linked_a)):
                raise CaseError("reverse Score context is not the exact reverse of chronological context")
            if len(linked_a) > 1:
                changed_component |= linked_a != linked_b
    if not changed_component:
        raise CaseError("paired Score requests contain no reordered multi-record component")


def _interleave_score_order_batches(chronological: list[dict[str, Any]],
                                    reverse_chronological: list[dict[str, Any]], *,
                                    seed: int, expected_batches: int) -> dict[str, Any]:
    if seed != 20261212:
        raise CaseError("Score order interleaving seed is frozen at 20261212")
    assert_score_order_pair(chronological, reverse_chronological)
    if (len(chronological) != expected_batches
            or len(reverse_chronological) != expected_batches):
        raise CaseError("Score order inventory differs from its frozen per-order batch count")
    rng = random.Random(seed)
    pair_order = list(range(len(chronological)))
    rng.shuffle(pair_order)
    interleaved = []
    pair_bindings = []
    for index in pair_order:
        chronological_batch = chronological[index]
        reverse_batch = reverse_chronological[index]
        pair = [chronological_batch, reverse_batch]
        if rng.randrange(2):
            pair.reverse()
        interleaved.extend(pair)
        pair_bindings.append({
            "pair_index": index,
            "chronological_call_id": chronological_batch["call_id"],
            "reverse_chronological_call_id": reverse_batch["call_id"],
            "interleaved_call_ids": [batch["call_id"] for batch in pair],
        })
    receipt = {
        "seed": seed,
        "expected_batches_per_order": expected_batches,
        "method": "shuffle paired batch indices, then seeded random order within each pair",
        "pair_bindings": pair_bindings,
        "call_ids": [batch["call_id"] for batch in interleaved],
        "request_sha256": [batch["request_sha256"] for batch in interleaved],
    }
    if (len(receipt["call_ids"]) != expected_batches * 2
            or len(set(receipt["call_ids"])) != len(receipt["call_ids"])):
        raise CaseError("interleaved Score order call IDs are duplicated or incomplete")
    receipt["interleaving_sha256"] = hashlib.sha256(
        canonical_json(receipt).encode("utf-8")).hexdigest()
    return {"batches": interleaved, "receipt": receipt}


def interleave_score_order_batches(chronological: list[dict[str, Any]],
                                   reverse_chronological: list[dict[str, Any]]) -> dict[str, Any]:
    """Freeze the approved 24-pair stage order using the fixed seed."""
    return _interleave_score_order_batches(chronological, reverse_chronological,
                                           seed=20261212, expected_batches=24)


def build_score_batches(case: dict[str, Any], batch_size: int = 4, *,
                        rubric_id: str = "baseline-v1",
                        correction_context_order: str = "chronological") -> list[dict[str, Any]]:
    if batch_size != 4:
        raise CaseError("Score request batch size is frozen at four")
    if rubric_id not in SCORE_RUBRICS:
        raise CaseError("unknown Score rubric ID")
    if correction_context_order not in {"chronological", "reverse_chronological"}:
        raise CaseError("unknown correction context order")
    if rubric_id == "baseline-v1" and correction_context_order != "chronological":
        raise CaseError("baseline-v1 Score request order is frozen")
    errors = validate_case(case)
    if errors:
        raise CaseError("; ".join(errors))
    packet = validate_score_case(case)
    state = {
        "decision_situation": "Frozen personal choice at the original simulation time.",
        "as_of_time": packet.simulation_time,
        "person": packet.person.model_dump(mode="json"),
        "offered_options": [option.model_dump(mode="json") for option in packet.options],
        "candidate_ids_in_order": list(candidate_ids(case)),
    }
    records = case["candidates"]
    id_map = candidate_ids(case)
    by_source = {}
    for record in records:
        by_source[source_key(record)] = record
    component_by_source = {}
    for component in correction_components(case):
        for record in component:
            component_by_source[source_key(record)] = component
    ordered = [(candidate_id, by_source[source]) for candidate_id, source in id_map.items()]
    batches = []
    for start in range(0, len(ordered), batch_size):
        chunk = ordered[start:start + batch_size]
        questions = {}
        for candidate_id, memory in chunk:
            component = component_by_source.get(source_key(memory), [memory])
            if rubric_id == "correction-aware-v2":
                component = sorted(component, key=_context_order_key)
                if correction_context_order == "reverse_chronological":
                    component = list(reversed(component))
            context = {"candidate_id_to_score": candidate_id,
                       "candidate_memory": memory,
                       "linked_correction_context": component if len(component) > 1 else []}
            rubric = SCORE_RUBRICS[rubric_id]
            questions[candidate_id] = {
                "type": "score",
                "instructions": rubric["instructions_prefix"] + canonical_json(context),
                "criteria": rubric["criteria"],
            }
        request = {"model": "d1:3b", "state": canonical_json(state), "questions": questions}
        body = canonical_json(request)
        batches.append({
            "call_id": (f"{case['family_id']}-score-{len(batches) + 1:02d}" if rubric_id == "baseline-v1" else
                        f"{case['family_id']}-{rubric_id}-{correction_context_order}-{len(batches) + 1:02d}"),
            "candidate_ids": list(questions),
            "request": request,
            "request_json": body,
            "request_sha256": hashlib.sha256(body.encode("utf-8")).hexdigest(),
            "request_bytes": len(body.encode("utf-8")),
            "rubric_id": rubric_id,
            "correction_context_order": correction_context_order,
            "rubric_receipt": _rubric_receipt(rubric_id),
        })
    for batch in batches:
        validate_score_batch_rubric(batch)
    return batches


def parse_score_response(batch: dict[str, Any], payload: dict[str, Any]) -> dict[str, float]:
    validate_score_batch_rubric(batch)
    answers = payload.get("answers") if isinstance(payload, dict) else None
    if not isinstance(answers, dict) or set(answers) != set(batch["candidate_ids"]):
        raise CaseError("Score response IDs do not exactly match the frozen request")
    scores = {}
    for candidate_id, answer in answers.items():
        if not isinstance(answer, dict) or answer.get("type") != "score":
            raise CaseError(f"{candidate_id} did not return a Score answer")
        value = answer.get("score")
        probabilities = answer.get("probabilities")
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or not 0 <= value <= 3:
            raise CaseError(f"{candidate_id} score is outside [0,3]")
        if not isinstance(probabilities, dict) or set(probabilities) != {"0", "1", "2", "3"}:
            raise CaseError(f"{candidate_id} probability vector must contain levels 0 through 3")
        probs = list(probabilities.values())
        if any(isinstance(p, bool) or not isinstance(p, (int, float)) or not math.isfinite(p) or p < 0
               for p in probs) or abs(sum(probs) - 1.0) > 1e-6:
            raise CaseError(f"{candidate_id} probability vector is invalid")
        expected_legend = batch["rubric_receipt"]["expected_legend"]
        if answer.get("legend") != expected_legend:
            raise CaseError(f"{candidate_id} legend differs from the frozen rubric")
        confidence = answer.get("confidence")
        if (isinstance(confidence, bool) or not isinstance(confidence, (int, float))
                or not math.isfinite(confidence) or not 0 <= confidence <= 1):
            raise CaseError(f"{candidate_id} confidence must be finite and in [0,1]")
        scores[candidate_id] = float(value)
    return scores

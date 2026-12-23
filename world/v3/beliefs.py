"""Persist optional narrator beliefs only when their owner's choice is applied."""
from decimal import Decimal
import hashlib
import json

from world.models import ProviderSubmission, V3PersonBelief


def persist_applied_scene_beliefs(choice):
    saved = choice.presentation or {}
    narration, source = saved.get("narration"), saved.get("input")
    submission_id = saved.get("submission_id")
    if (saved.get("state") != "ready" or saved.get("source") != "qwen"
            or not isinstance(narration, dict) or not isinstance(source, dict)
            or not submission_id):
        return []
    from world.v3.presentation import _packet_digest

    if (saved.get("packet_digest") != _packet_digest(choice.packet)
            or saved.get("input_digest") != _packet_digest(source)
            or saved.get("owner_person_id") != choice.person_id):
        return []
    valid_sources = {item["id"] for item in source.get("source_references", [])
                     if isinstance(item, dict) and isinstance(item.get("id"), str)}
    submission = ProviderSubmission.objects.select_for_update().filter(
        pk=submission_id, task=ProviderSubmission.Task.PERSON_PRESENTATION,
        status=ProviderSubmission.Status.ANSWERED,
        invocation__v3_choice_request=choice,
    ).first()
    if submission is None:
        return []
    digest = hashlib.sha256(json.dumps(
        source, sort_keys=True, separators=(",", ":"), ensure_ascii=False,
    ).encode("utf-8")).hexdigest()
    created = []
    active = {str(item.pk): item for item in V3PersonBelief.objects.select_for_update().filter(
        run=choice.run, owner=choice.person, status=V3PersonBelief.Status.ACTIVE,
    )}
    active_claims = {" ".join(item.claim.split()).casefold() for item in active.values()}
    revised_ids = set()
    for belief_id in narration.get("retractions", []):
        prior = active.get(belief_id)
        if prior:
            prior.status = V3PersonBelief.Status.RETRACTED
            prior.save(update_fields=["status"])
    for ordinal, proposal in enumerate(narration.get("beliefs", [])[:2], start=1):
        if not isinstance(proposal, dict):
            continue
        sources = proposal.get("source_ids")
        revision_id = proposal.get("revision_of")
        if (not isinstance(sources, list) or not sources or len(sources) > 4
                or len(set(sources)) != len(sources) or not set(sources) <= valid_sources):
            continue
        prior = active.get(revision_id) if revision_id else None
        if revision_id and (prior is None or revision_id in revised_ids):
            continue
        normalized_claim = " ".join(proposal["claim"].split()).casefold()
        if normalized_claim in active_claims:
            continue
        belief = V3PersonBelief(
            run=choice.run, owner=choice.person, origin_choice=choice,
            origin_submission=submission, ordinal=ordinal,
            claim=proposal["claim"], uncertainty=Decimal(str(proposal["uncertainty"])),
            source_ids=sources, source_input_digest=digest,
            model_code=submission.model_code, prompt_version=saved.get("version", ""),
            simulation_time=choice.packet["simulation_time"], revision_of=prior,
        )
        belief.full_clean()
        if prior:
            prior.status = V3PersonBelief.Status.SUPERSEDED
            prior.save(update_fields=["status"])
            active_claims.discard(" ".join(prior.claim.split()).casefold())
            revised_ids.add(revision_id)
        belief.save()
        created.append(belief)
        active_claims.add(normalized_claim)
    return created

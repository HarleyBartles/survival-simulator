"""Durable corrections to a person's world evidence."""

from world.knowledge.contracts import ClaimPredicate, EvidenceSubjectKind
from world.models import Evidence


def record_correction(*, run, owner, event, corrects, value, kind, source,
                      learned_at, effective_at):
    """Append a same-owner correction while retaining the superseded evidence."""
    if owner.run_id != run.pk or event.run_id != run.pk or corrects.run_id != run.pk:
        raise ValueError("Evidence corrections must remain inside one run")
    if corrects.owner_id != owner.pk:
        raise ValueError("Evidence corrections must remain inside one person's knowledge")
    if (corrects.subject_kind != EvidenceSubjectKind.WORLD.value
            or corrects.predicate != ClaimPredicate.STATUS.value):
        raise ValueError("This simulation only supports corrections to declared world status claims")
    if event.simulation_time != learned_at:
        raise ValueError("Corrective evidence must be learned when its source event occurs")
    return Evidence.objects.create(
        run=run, owner=owner, event=event, corrects=corrects,
        subject_kind=corrects.subject_kind, subject_code=corrects.subject_code,
        predicate=corrects.predicate, value=value, kind=kind, source=source,
        learned_at=learned_at, effective_at=effective_at,
    )

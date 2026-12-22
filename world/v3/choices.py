"""Frozen owner-scoped D1 choice persistence for v3 Runs."""

from asgiref.sync import async_to_sync
from django.db import transaction
import inspect

from world.codex import DecisionPacket
from world.decision import DecisionError, provider_for
from world.models import Run, V3ChoiceRequest


async def _choose(provider, packet):
    result = provider.choose(packet)
    if inspect.isawaitable(result):
        result = await result
    return result


@transaction.atomic
def freeze_choice(run_id: int, person_id: int, packet_data: dict) -> V3ChoiceRequest:
    run = Run.objects.select_for_update().get(pk=run_id)
    if run.execution_version != Run.ExecutionVersion.V3:
        raise DecisionError("wrong_execution_version", "v3 choices require a v3 Run")
    person = run.people.filter(pk=person_id).first()
    if person is None:
        raise DecisionError("unknown_person", "Choice owner does not belong to this Run")
    packet = DecisionPacket.model_validate(packet_data)
    if packet.person.id != person.code or packet.simulation_time != run.simulation_time:
        raise DecisionError("stale_choice_packet", "Choice packet owner or simulation time is stale")
    return V3ChoiceRequest.objects.create(
        run=run, person=person, source_revision=run.revision,
        packet=packet.model_dump(mode="json"),
    )


def resolve_frozen_choice(choice_id: int) -> V3ChoiceRequest:
    """Call the configured D1 provider outside SQL, then fence the answer save."""
    choice = V3ChoiceRequest.objects.select_related("run").get(pk=choice_id)
    if choice.status != V3ChoiceRequest.Status.FROZEN:
        raise DecisionError("choice_not_frozen", "Choice request is not awaiting a provider")
    packet = DecisionPacket.model_validate(choice.packet)
    answer, evidence = async_to_sync(_choose)(provider_for(choice.run.provider), packet)
    stale = False
    with transaction.atomic():
        run = Run.objects.select_for_update().get(pk=choice.run_id)
        current = V3ChoiceRequest.objects.select_for_update().get(pk=choice_id)
        if (run.execution_version != Run.ExecutionVersion.V3
                or run.revision != current.source_revision
                or current.status != V3ChoiceRequest.Status.FROZEN):
            current.status = V3ChoiceRequest.Status.STALE
            current.save(update_fields=["status"])
            stale = True
        else:
            current.status = V3ChoiceRequest.Status.ANSWERED
            current.answer = {
                "answer": answer.model_dump(mode="json"),
                "provider_evidence": evidence,
            }
            current.save(update_fields=["status", "answer"])
    if stale:
        raise DecisionError("stale_choice_answer", "Run changed while D1 was resolving the choice")
    return current

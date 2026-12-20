"""Persist event-time physical exposure candidates within the caller transaction."""

from django.db.models import Max

from world.codex import ActivityEventName, ActivityFailureReason, PersonHistoryEventName
from world.decision import DecisionError
from world.engine import (
    PHYSICAL_EXPOSURE_CONTRACT_VERSION,
    PHYSICAL_EXPOSURE_CONTRACT_VERSION_KEY,
    PHYSICAL_EXPOSURE_RECIPIENTS_KEY,
)
from world.models import PhysicalExposureCandidate


def is_supported_locked_crossing_candidate_event(item):
    base_match = (
        item.get("kind") == ActivityEventName.FAILED.value
        and item.get("reason_code") == ActivityFailureReason.PHYSICAL_DOOR_LOCKED.value
    )
    if not base_match:
        return False
    endpoints = {item.get("from_location_code"), item.get("to_location_code")}
    if (item.get("door_id") == "restaurant-entrance:corridor-f0:restaurant"
            and endpoints == {"corridor-f0", "restaurant"}):
        return item.get("location_id") == item.get("from_location_code")
    return (
        item.get("door_id") == "connection-door:lobby:reception"
        and endpoints == {"lobby", "reception"}
        and item.get("location_id") == item.get("from_location_code")
    )


def persist_physical_exposure_candidates(
        run, result, source_sequences_by_event_index, people_by_code, locations_by_code,
        source_simulation_time, source_sequence_cursor, *,
        decision_error_cls=DecisionError,
        candidate_model=PhysicalExposureCandidate,
        contract_version=PHYSICAL_EXPOSURE_CONTRACT_VERSION,
        contract_version_key=PHYSICAL_EXPOSURE_CONTRACT_VERSION_KEY,
        recipients_key=PHYSICAL_EXPOSURE_RECIPIENTS_KEY,
        supported_locked_crossing_event=is_supported_locked_crossing_candidate_event):
    result_contract_version = result.get(contract_version_key, 1)
    if (type(result_contract_version) is not int
            or result_contract_version not in (1, contract_version)):
        raise decision_error_cls("physical_candidate_contract_version_invalid",
                                 "Physical candidate metadata uses an unsupported contract version")
    if recipients_key not in result:
        if result_contract_version != 1:
            raise decision_error_cls("physical_candidate_metadata_missing",
                                     "A versioned physical candidate result must include its metadata list")
        # A completed pre-feature AdvanceProviderWork result has no event-time
        # recipient set. Preserve its engine outcomes, but break any certified
        # candidate interval rather than inferring from final mutable state.
        run.physical_candidate_contract_version = None
        run.physical_candidate_coverage_from = None
        run.physical_candidate_coverage_from_sequence = None
        run.physical_candidate_coverage_through = None
        run.physical_candidate_coverage_through_sequence = None
        run.save(update_fields=[
            "physical_candidate_contract_version", "physical_candidate_coverage_from",
            "physical_candidate_coverage_from_sequence", "physical_candidate_coverage_through",
            "physical_candidate_coverage_through_sequence",
        ])
        return

    entries = result[recipients_key]
    engine_events = result.get("events")
    if not isinstance(entries, list) or not isinstance(engine_events, list):
        raise decision_error_cls("physical_candidate_metadata_invalid",
                                 "Physical candidate metadata must be an event-indexed list")
    recipients_by_event_index = {}
    for entry in entries:
        if not isinstance(entry, dict):
            raise decision_error_cls("physical_candidate_metadata_invalid",
                                     "Physical candidate metadata entry must be an object")
        event_index = entry.get("event_index")
        recipient_codes = entry.get("recipient_codes")
        if (type(event_index) is not int or event_index < 0 or event_index >= len(engine_events)
                or event_index in recipients_by_event_index
                or not isinstance(recipient_codes, list)
                or any(not isinstance(code, str) for code in recipient_codes)
                or recipient_codes != sorted(set(recipient_codes))):
            raise decision_error_cls(
                "physical_candidate_metadata_invalid",
                "Physical candidate metadata has an invalid or duplicate event association",
            )
        recipients_by_event_index[event_index] = recipient_codes

    expected_source_indices = {
        index for index, item in enumerate(engine_events)
        if item.get("kind") == PersonHistoryEventName.ARRIVED.value
        or (result_contract_version == contract_version
            and supported_locked_crossing_event(item))
    }
    if set(recipients_by_event_index) != expected_source_indices:
        raise decision_error_cls("physical_candidate_metadata_incomplete",
                                 "Every supported physical candidate source must have event-time metadata")

    persisted_sequence_by_index = {}
    for index in expected_source_indices:
        if index not in source_sequences_by_event_index:
            raise decision_error_cls("physical_candidate_source_event_missing",
                                     "Every physical candidate source must be persisted")
        persisted_sequence_by_index[index] = source_sequences_by_event_index[index]

    source_events = {
        event.sequence: event for event in run.events.filter(
            sequence__in=persisted_sequence_by_index.values(),
        ).select_related("person", "location")
    }
    for event_index in sorted(expected_source_indices):
        item = engine_events[event_index]
        source_sequence = persisted_sequence_by_index[event_index]
        source_event = source_events.get(source_sequence)
        actor = people_by_code.get(item.get("person_id"))
        location = locations_by_code.get(item.get("location_id"))
        common_mismatch = (
            source_event is None or actor is None or location is None
            or source_event.run_id != run.pk
            or source_event.person_id != actor.pk
            or actor.code not in source_event.actors
            or source_event.location_id != location.pk
            or source_event.simulation_time != item.get("time")
        )
        is_arrival = item.get("kind") == PersonHistoryEventName.ARRIVED.value
        if is_arrival:
            source_mismatch = common_mismatch or source_event.kind != PersonHistoryEventName.ARRIVED.value
        else:
            source_mismatch = (
                common_mismatch or not supported_locked_crossing_event(item)
                or source_event.kind != ActivityEventName.FAILED.value
                or source_event.payload.get("reason_code") != ActivityFailureReason.PHYSICAL_DOOR_LOCKED.value
                or source_event.payload.get("door_id") != item.get("door_id")
                or source_event.payload.get("from_location_code") != item.get("from_location_code")
                or source_event.payload.get("to_location_code") != item.get("to_location_code")
                or source_event.causal_event_sequence is None
            )
        if source_mismatch:
            raise decision_error_cls(
                "physical_candidate_source_event_mismatch",
                "Physical candidate metadata must match its exact supported persisted source event",
            )
        for recipient_code in recipients_by_event_index[event_index]:
            recipient = people_by_code.get(recipient_code)
            if (recipient is None or recipient.run_id != run.pk or recipient.pk == actor.pk
                    or recipient.code in source_event.actors):
                raise decision_error_cls(
                    "physical_candidate_recipient_invalid",
                    "A physical candidate recipient must be another person in the same run",
                )
            candidate, _ = candidate_model.objects.get_or_create(
                run=run, source_event=source_event, recipient=recipient,
                defaults={"location": location, "candidate_at": source_event.simulation_time},
            )
            if (candidate.location_id != location.pk
                    or candidate.candidate_at != source_event.simulation_time):
                raise decision_error_cls(
                    "physical_candidate_replay_conflict",
                    "A replayed candidate conflicts with its original source facts",
                )

    last_sequence = run.events.aggregate(value=Max("sequence"))["value"] or 0
    if (run.physical_candidate_contract_version == result_contract_version
            and run.physical_candidate_coverage_through == source_simulation_time
            and run.physical_candidate_coverage_through_sequence == source_sequence_cursor):
        coverage_from = run.physical_candidate_coverage_from
        coverage_from_sequence = run.physical_candidate_coverage_from_sequence
    else:
        coverage_from = source_simulation_time
        coverage_from_sequence = source_sequence_cursor
    run.physical_candidate_contract_version = result_contract_version
    run.physical_candidate_coverage_from = coverage_from
    run.physical_candidate_coverage_from_sequence = coverage_from_sequence
    run.physical_candidate_coverage_through = result["simulation_time"]
    run.physical_candidate_coverage_through_sequence = last_sequence
    run.save(update_fields=[
        "physical_candidate_contract_version", "physical_candidate_coverage_from",
        "physical_candidate_coverage_from_sequence", "physical_candidate_coverage_through",
        "physical_candidate_coverage_through_sequence",
    ])


def finalize_physical_candidate_coverage_cursor(
        run, result, *, contract_version=PHYSICAL_EXPOSURE_CONTRACT_VERSION):
    if run.physical_candidate_contract_version not in (1, contract_version):
        return
    run.physical_candidate_coverage_through = result["simulation_time"]
    run.physical_candidate_coverage_through_sequence = (
        run.events.aggregate(value=Max("sequence"))["value"] or 0
    )
    run.save(update_fields=[
        "physical_candidate_coverage_through", "physical_candidate_coverage_through_sequence",
    ])

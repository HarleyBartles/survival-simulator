"""Materialize ordered RunRuntime engine events into causal WorldEvent rows."""

from dataclasses import dataclass

from django.db.models import Max

from world.codex import (
    ActivityEventName, ActivityFailureReason, MealServiceEventName, NoticeAudience,
    NoticeBoardId, NoticeEventName, PersonHistoryEventName, PressureDeferralEventName,
    ReceptionServiceEventName, RoomVisitEventName, ScenarioEventName,
    StaffAccommodationEventName, StaffScheduleEventName, StaffTaskOfferExpiryOutcomeName,
    StaffWorkEventName, StaffWorkName, STAFF_WORK_DEFINITIONS,
)
from world.decision import DecisionError
from world.engine import (
    PHYSICAL_EXPOSURE_CONTRACT_VERSION, PHYSICAL_EXPOSURE_CONTRACT_VERSION_KEY,
    PHYSICAL_EXPOSURE_RECIPIENTS_KEY,
)


@dataclass(frozen=True)
class AdvanceEventProjection:
    """Ordered event rows and indexes consumed by later SQL projection phases."""

    next_event_sequence: int
    boundary_first_event_sequence: int
    affected: set
    independently_affected: set
    break_opened: set
    break_closed: set
    open_activity_meal_wait_reviews: set
    event_rows: list
    available_event_sequences: dict
    task_causal_event_sequences: dict
    category_offer_event_sequences: dict
    room_offer_expiry_sequences: dict
    candidate_source_sequences: dict
    scenario_event_sequences: dict
    blocked_attempt_sources: dict


def materialize_advance_events(
    current_run,
    result,
    *,
    people_by_code,
    locations_by_code,
    activities,
    activity_states_before_advance,
    tasks,
    work_offers,
    activity_model,
    staff_task_response_model,
    offer_cooldown_model,
    event_model,
    eligible_staff_codes,
    latest_restaurant_entrance_sign_event,
):
    """Build event projections inside the caller-owned Run transaction."""
    next_event_sequence = (current_run.events.aggregate(value=Max("sequence"))["value"] or 0) + 1
    boundary_first_event_sequence = next_event_sequence
    affected = set()
    break_opened = set()
    break_closed = set()
    open_activity_meal_wait_reviews = set()
    independently_affected = set()
    event_rows = []
    available_event_sequences = {}
    task_causal_event_sequences = {}
    category_offer_event_sequences = {}
    room_offer_expiry_sequences = {}
    candidate_contract_version = result.get(PHYSICAL_EXPOSURE_CONTRACT_VERSION_KEY, 1)
    if (type(candidate_contract_version) is not int
            or candidate_contract_version not in (1, PHYSICAL_EXPOSURE_CONTRACT_VERSION)):
        raise DecisionError("physical_candidate_contract_version_invalid",
                            "Physical candidate metadata uses an unsupported contract version")
    candidate_metadata_entries = result.get(PHYSICAL_EXPOSURE_RECIPIENTS_KEY, [])
    candidate_event_indices = {
        entry.get("event_index") for entry in candidate_metadata_entries if isinstance(entry, dict)
    } if isinstance(candidate_metadata_entries, list) else set()
    candidate_source_sequences = {}
    scenario_event_sequences = {}
    blocked_attempt_sources = {}
    prior_entrance_sign = latest_restaurant_entrance_sign_event(current_run)
    entrance_sign_version = (
        prior_entrance_sign.payload.get("sign_version", 0)
        if prior_entrance_sign is not None else 0
    )
    for engine_event_index, item in enumerate(result["events"]):
        if item.get("_skip_persist"):
            if engine_event_index in candidate_event_indices:
                raise DecisionError("physical_candidate_source_event_skipped",
                                    "A physical candidate source event cannot be skipped from persistence")
            continue
        person = people_by_code.get(item.get("person_id"))
        if item["kind"] in (ActivityEventName.COMPLETED.value, ActivityEventName.INTERRUPTED.value,
                             ActivityEventName.FAILED.value,
                             "pressure_threshold_reached", "intention_completed",
                             PressureDeferralEventName.REVIEW_DUE.value,
                             StaffWorkEventName.COMPLETED.value, StaffWorkEventName.PAUSED.value,
                             StaffWorkEventName.REVIEW_DUE.value,
                              StaffWorkEventName.CATEGORY_OFFER_EXPIRED.value,
                              StaffWorkEventName.OFFER_EXPIRED.value,
                              RoomVisitEventName.DEADLINE_REACHED.value,
                              MealServiceEventName.SEAT_WAIT_EXPIRED.value,
                              ReceptionServiceEventName.REQUEST_ARRIVED.value):
            if person is not None:
                affected.add(person.code)
                independently_affected.add(person.code)
        if item["kind"] == MealServiceEventName.SEAT_QUEUE_JOINED.value and person is not None:
            affected.add(person.code)
            independently_affected.add(person.code)
            open_activity_meal_wait_reviews.add(person.code)
        if item["kind"] == MealServiceEventName.ORDER_READY.value:
            for person_code in {item.get("person_id"), item.get("cook_person_id")} - {None}:
                affected.add(person_code)
                independently_affected.add(person_code)
        if (item["kind"] in (StaffScheduleEventName.SHIFT_STARTED.value,
                              StaffScheduleEventName.SHIFT_ENDED.value,
                              StaffScheduleEventName.BREAK_CLOSED.value)
                and person is not None):
            affected.add(person.code)
            independently_affected.add(person.code)
            if item["kind"] == StaffScheduleEventName.BREAK_CLOSED.value:
                break_closed.add(person.code)
        elif item["kind"] == StaffScheduleEventName.BREAK_OPENED.value and person is not None:
            break_opened.add(person.code)
        if item["kind"] in (StaffWorkEventName.AVAILABLE.value,
                             StaffWorkEventName.OFFER_EXPIRED.value,
                             StaffWorkEventName.CATEGORY_OFFER_EXPIRED.value):
            affected.update(item.get("actor_ids", []))
            independently_affected.update(item.get("actor_ids", []))
        task = tasks.get(item.get("task_id"))
        if (item["kind"] == StaffWorkEventName.OFFER_EXPIRED.value
                and item.get("outcome") == StaffTaskOfferExpiryOutcomeName.RETURNED_TO_AVAILABLE.value
                and task is not None):
            definition = STAFF_WORK_DEFINITIONS[StaffWorkName(task.template_code)]
            review_at = min(current_run.simulation_time + definition.review_interval_seconds,
                            task.expires_at)
            for person_code in (item.get("offered_by_person_id"),
                                item.get("offered_to_person_id")):
                participant = people_by_code.get(person_code)
                if participant is not None and review_at > current_run.simulation_time:
                    staff_task_response_model.objects.update_or_create(
                        task=task, person=participant,
                        defaults={"deferred_until": review_at,
                                  "causal_decision_id": (item.get("causal_decision_id")
                                                         or item.get("offer_decision_id"))},
                    )
            eligible_codes = eligible_staff_codes(current_run, definition)
            affected.update(eligible_codes)
            independently_affected.update(eligible_codes)
        activity_key = item.get("activity_id")
        activity = activities.get(activity_key)
        if activity is None and activity_key is not None:
            try:
                activity = activities.get(int(activity_key))
            except (TypeError, ValueError):
                activity = None
        location = locations_by_code.get(item.get("location_id"))
        event_person = people_by_code.get(item.get("person_id"))
        typed_person_event = item["kind"] in {
            PersonHistoryEventName.INITIALIZED.value,
            PersonHistoryEventName.DEPARTED.value,
            PersonHistoryEventName.ARRIVED.value,
            ActivityEventName.STARTED.value,
            ActivityEventName.RESUMED.value,
            ActivityEventName.STATE_CHANGED.value,
        }
        typed_activity_event = item["kind"] in {
            ActivityEventName.STARTED.value,
            ActivityEventName.RESUMED.value,
            ActivityEventName.STATE_CHANGED.value,
            ActivityEventName.COMPLETED.value,
            ActivityEventName.INTERRUPTED.value,
            ActivityEventName.FAILED.value,
            ActivityEventName.CANCELLED.value,
        }
        if typed_person_event and event_person is None:
            raise DecisionError(
                "history_event_missing_person",
                "A typed person history event must reference its run person",
            )
        if (typed_activity_event
                and (activity is None or event_person is None
                     or activity.run_id != current_run.pk
                     or activity.person_id != event_person.pk)):
            raise DecisionError(
                "history_event_activity_identity_mismatch",
                "A typed activity event must identify its persisted owner and activity",
            )
        actor_codes = item.get("actor_ids") or ([person.code] if person else [])
        if item["kind"] == MealServiceEventName.ORDER_READY.value:
            actor_codes = sorted({item.get("person_id"), item.get("cook_person_id")} - {None})
        primary_sequence = next_event_sequence
        if engine_event_index in candidate_event_indices:
            # Preserve the established locked-door causal validation below.
            # Exact source-kind and metadata membership are validated by
            # _persist_physical_exposure_candidates after existing causal
            # checks have had the chance to report their domain failure.
            candidate_source_sequences[engine_event_index] = primary_sequence
        primary_event_row = event_model(
            run=current_run, sequence=next_event_sequence, simulation_time=item["time"], kind=item["kind"],
            person=event_person if typed_person_event or activity is not None else None,
            activity_pk=activity.pk if activity is not None else None,
            actors=actor_codes, location=location,
            causal_event_sequence=item.get("causal_event_sequence"),
                     causal_decision_id=(item.get("causal_decision_id") or item.get("offer_decision_id")
                                or (activity.causal_decision_id if activity else None)),
            payload={key: value for key, value in item.items()
                     if key not in ("kind", "time", "person_id", "actor_ids", "location_id",
                                    "causal_event_sequence", "offer_decision_id", "notice_result",
                                    "notice_read_result", "lock_source_sequence",
                                    "lock_source_event_key")},
        )
        event_rows.append(primary_event_row)
        if item.get("event_key"):
            scenario_event_sequences[item["event_key"]] = primary_sequence
        if item["kind"] in (
                ScenarioEventName.RESTAURANT_ENTRANCE_SECURED.value,
                ScenarioEventName.RESTAURANT_ENTRANCE_REOPENED.value):
            closed = item["kind"] == ScenarioEventName.RESTAURANT_ENTRANCE_SECURED.value
            entrance_sign_version += 1
            event_rows.append(event_model(
                run=current_run, sequence=primary_sequence + 1,
                simulation_time=item["time"],
                kind=(NoticeEventName.RESTAURANT_ENTRANCE_SIGN_POSTED.value
                      if prior_entrance_sign is None
                      else NoticeEventName.RESTAURANT_ENTRANCE_SIGN_UPDATED.value),
                actors=[], location=locations_by_code["corridor-f0"],
                causal_event_sequence=primary_sequence,
                payload={
                    "semantic_operation_key": f"restaurant-entrance-sign:{item['event_key']}",
                    "board_id": NoticeBoardId.RESTAURANT_ENTRANCE.value,
                    "audience": NoticeAudience.PUBLIC.value,
                    "sign_id": "restaurant-entrance-sign",
                    "sign_version": entrance_sign_version,
                    "door_state": "closed" if closed else "open",
                    "text": ("Restaurant entrance closed" if closed
                             else "Restaurant entrance open"),
                },
            ))
            next_event_sequence += 1
            prior_entrance_sign = True
        if (item["kind"] == ActivityEventName.FAILED.value
                and item.get("reason_code") == ActivityFailureReason.PHYSICAL_DOOR_LOCKED.value):
            blocked_attempt_sources[primary_sequence] = {
                "source_sequence": item.get("lock_source_sequence"),
                "source_event_key": item.get("lock_source_event_key"),
                "door_id": item.get("door_id"),
                "from_location_code": item.get("from_location_code"),
                "to_location_code": item.get("to_location_code"),
            }
        if (item["kind"] == StaffWorkEventName.COMPLETED.value
                and activity is not None
                and activity.status == activity_model.Status.COMPLETE):
            before_activity = activity_states_before_advance.get(activity.pk, {})
            event_rows.append(event_model(
                run=current_run, person=activity.person, activity_pk=activity.pk,
                sequence=primary_sequence + 1, simulation_time=item["time"],
                kind=ActivityEventName.COMPLETED.value, actors=[activity.person.code],
                location=location, causal_event_sequence=primary_sequence,
                causal_decision_id=(item.get("causal_decision_id")
                                    or (activity.causal_decision_id if activity else None)),
                payload={"activity_id": activity.pk,
                         "from_status": before_activity.get("status", activity_model.Status.RUNNING),
                         "to_status": activity_model.Status.COMPLETE,
                         "from_stage": before_activity.get("stage", activity.stage),
                         "to_stage": activity.stage,
                         "from_wait_reason": before_activity.get("wait_reason", ""),
                         "to_wait_reason": activity.wait_reason,
                         "activity_code": activity.activity_code,
                         "activity_kind": activity.kind},
            ))
            next_event_sequence += 1
        if item["kind"] == StaffWorkEventName.AVAILABLE.value:
            available_event_sequences[item["task_id"]] = next_event_sequence
        elif item["kind"] == StaffAccommodationEventName.ROOM_EXPIRED.value:
            source_sequence = item.get("causal_event_sequence")
            if type(source_sequence) is not int or source_sequence <= 0:
                raise DecisionError("invalid_staff_room_expiry",
                                    "A room expiry must link to its delivery event")
            room_offer_expiry_sequences[source_sequence] = next_event_sequence
        elif item["kind"] == ScenarioEventName.HEAD_CHEF_REPORTED_FOOD_STOCKOUT.value:
            recipient_code = item.get("recipient_code")
            affected.add(recipient_code)
            independently_affected.add(recipient_code)
        elif item["kind"] == StaffWorkEventName.OFFER_EXPIRED.value:
            task_causal_event_sequences[item["task_id"]] = next_event_sequence
            if (item.get("outcome") == StaffTaskOfferExpiryOutcomeName.RETURNED_TO_AVAILABLE.value
                    and task is not None):
                deferred_codes = set(task.responses.filter(
                    deferred_until__gt=current_run.simulation_time,
                ).values_list("person__code", flat=True))
                eligible_codes = [code for code in eligible_staff_codes(current_run, definition)
                                  if code not in deferred_codes]
                reopened_sequence = next_event_sequence + 1
                event_rows.append(event_model(
                    run=current_run, sequence=reopened_sequence,
                    simulation_time=item["time"], kind=StaffWorkEventName.AVAILABLE.value,
                    actors=eligible_codes, location=location,
                    causal_event_sequence=next_event_sequence,
                    causal_decision_id=(item.get("causal_decision_id")
                                        or item.get("offer_decision_id")),
                    payload={"task_id": task.code, "task_code": task.template_code,
                             "released_after_offer_expiry": True},
                ))
                task_causal_event_sequences[item["task_id"]] = reopened_sequence
                next_event_sequence += 1
        elif item["kind"] == StaffWorkEventName.CATEGORY_OFFER_EXPIRED.value:
            category_offer_event_sequences[item["category_offer_id"]] = next_event_sequence
            category_offer = work_offers[item["category_offer_id"]]
            definition = STAFF_WORK_DEFINITIONS[StaffWorkName(category_offer.template_code)]
            cooldown_until = min(
                item["time"] + definition.review_interval_seconds,
                max((tasks[task_code].expires_at for task_code in category_offer.candidate_task_codes
                     if task_code in tasks), default=item["time"]),
            )
            if cooldown_until > item["time"]:
                for participant in (category_offer.offered_by, category_offer.offered_to):
                    offer_cooldown_model.objects.update_or_create(
                        run=current_run, person=participant, template_code=category_offer.template_code,
                        defaults={"deferred_until": cooldown_until,
                                  "causal_decision_id": category_offer.causal_decision_id,
                                  "source_offer": category_offer},
                    )
                    affected.add(participant.code)
                    independently_affected.add(participant.code)
        next_event_sequence += 1

    return AdvanceEventProjection(
        next_event_sequence=next_event_sequence,
        boundary_first_event_sequence=boundary_first_event_sequence,
        affected=affected,
        independently_affected=independently_affected,
        break_opened=break_opened,
        break_closed=break_closed,
        open_activity_meal_wait_reviews=open_activity_meal_wait_reviews,
        event_rows=event_rows,
        available_event_sequences=available_event_sequences,
        task_causal_event_sequences=task_causal_event_sequences,
        category_offer_event_sequences=category_offer_event_sequences,
        room_offer_expiry_sequences=room_offer_expiry_sequences,
        candidate_source_sequences=candidate_source_sequences,
        scenario_event_sequences=scenario_event_sequences,
        blocked_attempt_sources=blocked_attempt_sources,
    )

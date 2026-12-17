"""Deterministic eligibility and person-understanding projections."""

import json
from itertools import combinations, product
from hashlib import sha256

from world.codex import (ACTIVITY_DEFINITIONS, CODEX, CONDITION_DEFINITIONS, CONTRACT_ID,
                         DEFAULT_MEAL_PREPARATION_SECONDS, DEFAULT_MEAL_SLOT_CAPACITY,
                         CONTRACT_VERSION, PREVIOUS_CONTRACT_VERSION,
                         INTENTION_DEFINITIONS, INTENTION_FOR_PRESSURE,
                         IntentionChoiceOption, DecisionEnvelope, DecisionPhaseName,
                         NOTICE_CLAIM_BUNDLES, NOTICE_INTENT_LABELS,
                         PRESSURE_DEFINITIONS, SETTING_DEFINITIONS, STAFF_WORK_DEFINITIONS,
                         meal_window_at, meal_service_windows_for, next_meal_opening_after,
                         PRESSURE_DEFERRAL_POLICY, PressureDeferralOption, PressureDeferralState,
                         pressure_deferral_review_interval,
                         LIVE_START,
                         TRAIT_DEFINITIONS, ActivityInterruptionContext, ActivityName,
                         ActivityWaitReasonName, IntentionName, MealSeatWaitContext, MealSeatWaitOption,
                         NoticeReadOption, NoticeReadReasonName, MealWindowName,
                         RestaurantEntranceSignReadOption,
                         NoticeBoardId, NoticeBoardAssignment, NoticeDistributionMode,
                         NoticeDistributionOption,
                         StaffNoticeCheckOption, NoticeBoardLocationFact,
                         ReceptionServiceWaitContext, ReceptionServiceWaitOption,
                         StaffRoomOfferContext, StaffRoomOfferOption, StaffRoomOfferActionName,
                         StaffRoomReleaseOption,
                         StaffRoomCoallocationOption,
                         StaffRoomTimeSharingContext, StaffRoomTimeSharingOption,
                         StaffRoomTimeSharingRequestOption,
                         StaffAccommodationRequestOption, next_staff_shift_start,
                         SECONDS_PER_DAY, STAFF_SCHEDULE_DEFINITIONS, STAFF_SHIFT_DEFINITIONS,
                         StaffScheduleName,
                         ReceptionServiceWaitActionName,
                         PartyMealActionName, PartyMealInvitationStatusName,
                         PartyMealProposalContext, PartyMealProposalOption,
                         PartyMealResponseOption, PartyMealCancellationOption,
                         activity_is_interruptible,
                         DecisionOption, PreServiceMealWaitOption, SettingName,
                          DecisionPacket, PersonState, RoomVisitAccessActionName, WaterRouteLeg,
                         RoomVisitAccessOption, StaffJobName, StaffWorkActionName,
                          StaffWorkCommitmentName,
                          RoomVisitResponseActionName, RoomVisitResponseOption, StaffWorkName,
                          StaffTaskOfferActionName, StaffTaskOfferOption, StaffWorkOption,
                          StaffWorkOfferStatusName,
                          StaffWorkStatusName, StaffDutyStateName,
                         PressureName,
                         ReceptionInquiryNeedContext, ReceptionInquiryOption,
                         ReceptionInquiryStatusName, ReceptionQuestionName,
                         staff_work_fits_shift, staff_work_fits_shift_and_break)
from world.knowledge import (CLAIM_POLICIES, ClaimPredicate, ClaimResolution, EvidencePredicate,
                             EvidenceCitation, EvidenceRecord,
                             KnownEvidence, KnownUnderstanding, UnderstandingStatus,
                             NoticeInterpretationProjection, NoticeObservationProjection)
from world.room_use import personal_room_use_allowed
from world.decision_composition import (
    ActionAdapter, ActionDefinition as DomainActionDefinition, CandidateContext,
    DomainCatalog, IntentionDefinition as DomainIntentionDefinition,
    LocationServiceDefinition, NeedDefinition, ThingDefinition,
    local_activity_option_provider,
)


def _pressure_intention_provider(need_code):
    def provide(context):
        need = DOMAIN_CATALOG.needs[need_code]
        source = need.source_key.rsplit(".", 1)[-1]
        value = context.owner_state.needs.get(source, 0)
        deferral = context.owner_state.pressure_deferrals.get(source)
        if (value < need.threshold
                or (deferral is not None and deferral.review_at is not None
                    and deferral.review_at > context.simulation_time)):
            return ()
        return need.candidate_intentions
    return provide


def _water_offering_provider(context):
    return context.water_source_contexts


def _registered_local_activity_options(activity_name):
    """Reuse ordinary activity rules while deriving a registered local action."""
    action_code = f"activity:{activity_name.value}"

    def provide(context, offerings):
        activity_definition = ACTIVITY_DEFINITIONS[activity_name]
        if (context.values.get("active_role_work_obligation", False)
                and not activity_definition.may_precede_due_work):
            return ()
        if (context.values.get("current_activity") is not None
                and not context.values.get("current_activity_interruptible", False)):
            return ()
        local_offerings = tuple(
            offering for offering in offerings
            if getattr(offering, "location_code", None)
            == getattr(context.owner_state, "location_id", None)
            and action_code in getattr(offering, "action_codes", ())
        )
        if not local_offerings:
            return ()
        # Keep pressure, deferral, role, setting, known/reachable access and
        # interruption policy in the existing activity option builder. The
        # generic provider then limits those candidates to this action's
        # typed local service offering at the owner's current location.
        candidates = build_options(
            context.owner_state,
            list(context.visible_locations),
            reachable_location_codes=context.reachable_location_codes,
            simulation_time=context.simulation_time,
            current_activity=context.values.get("current_activity"),
        )
        options_by_id = {
            option.id: option for option in candidates
            if isinstance(option, DecisionOption)
            and option.activity_code == activity_name.value
            and option.target_location_id is None
        }
        provider = local_activity_option_provider(
            action_code,
            lambda _candidate_context, offering: options_by_id.get(
                f"{activity_name.value}:{offering.location_code}"
            ),
        )
        return tuple(option for option in provider(context, local_offerings) if option is not None)

    return provide


def _water_source_option_provider(context, offerings):
    person = context.owner_state
    thirst = PressureName.THIRST
    if (person.needs.get(thirst.value, 0) < PRESSURE_DEFINITIONS[thirst].offers_at
            or person.pressure_deferrals.get(thirst) is not None):
        return ()
    activity = ACTIVITY_DEFINITIONS[ActivityName.TRAVEL_TO_WATER_SOURCE]
    current_activity = context.values.get("current_activity")
    interruption = (ActivityInterruptionContext.model_validate(current_activity)
                    if current_activity is not None else None)
    if interruption is not None and not context.values.get("current_activity_interruptible", False):
        return ()
    if (context.values.get("active_role_work_obligation", False)
            and not activity.may_precede_due_work):
        return ()

    locations = {item["id"]: item for item in context.visible_locations}
    options = []
    drink = ACTIVITY_DEFINITIONS[ActivityName.DRINK_WATER]
    for source in offerings:
        target_code = source["location_id"]
        target = locations.get(target_code)
        if (target is None or target_code == person.location_id
                or target_code not in person.known_location_codes
                or target_code not in context.reachable_location_codes
                or ActivityName.DRINK_WATER.value not in target.get("activities", [])
                or person.role not in target.get("access_roles", ["guest", "staff"])
                or not personal_room_use_allowed(
                    role=person.role, party_code=person.party_code,
                    location=target, personal_room_code=person.personal_room_code)
                or (person.role == "guest" and target.get("party_code")
                    and target["party_code"] != person.party_code)
                or (person.role == "staff" and target.get("sleeping_capacity") is not None)):
            continue
        setting = SettingName(target.get("setting"))
        if not any(item.role == person.role and setting in item.settings
                   for item in drink.eligible_contexts):
            continue
        route = source["route"]
        route_seconds = sum(leg["travel_seconds"] for leg in route)
        if (not route or route[-1]["destination_location_id"] != target_code
                or route[0]["origin_location_id"] != person.location_id or route_seconds <= 0):
            continue
        options.append(DecisionOption(
            id=f"travel-to-water:{target_code}:{source['evidence_id']}",
            kind="travel_to_water", target_location_id=target_code,
            activity_code=ActivityName.TRAVEL_TO_WATER_SOURCE.value,
            interrupts_activity=interruption, intention_code=IntentionName.GET_WATER,
            setting=setting.value,
            water_source_evidence_id=source["evidence_id"],
            water_source_event_sequence=source["event_sequence"],
            water_route=[WaterRouteLeg.model_validate(leg) for leg in route],
            reason=(f"Your thirst pressure is {person.needs[thirst.value]:.2f}; you personally experienced "
                    f"water at {target['name']}, know the location, and can reach and access it. "
                    "Travel will not reduce thirst; you will decide again there."),
            label=f"Travel to {target['name']} for water",
            estimated_duration_seconds=route_seconds,
        ))
    return tuple(options)


def _active_role_work_obligation(person, staff_tasks, simulation_time, staff_break_windows=None):
    staff_profile = person.staff_profile
    return bool(
        person.role == "staff" and staff_profile is not None
        and staff_profile.duty_state == StaffDutyStateName.ON_SHIFT
        and any(
            task.get("status") == StaffWorkStatusName.AVAILABLE.value
            and task.get("owner_person_id") is None
            and StaffJobName(staff_profile.job_code) in STAFF_WORK_DEFINITIONS[
                StaffWorkName(task["template_code"])
            ].eligible_jobs
            and staff_profile.schedule_code is not None
            and staff_work_fits_shift(
                staff_profile.schedule_code, simulation_time,
                task.get("travel_seconds", 0),
                task.get("service_seconds",
                         STAFF_WORK_DEFINITIONS[StaffWorkName(task["template_code"])].duration_seconds),
                staff_break_windows,
            )
            for task in staff_tasks or []
        )
    )


def _water_source_option_eligible(option, context, offerings):
    if not isinstance(option, DecisionOption) or option.kind != "travel_to_water":
        return False
    source = next((item for item in offerings
                   if item["evidence_id"] == option.water_source_evidence_id
                   and item["event_sequence"] == option.water_source_event_sequence
                   and item["location_id"] == option.target_location_id), None)
    return (source is not None and source["route"] == [
        leg.model_dump(mode="json") for leg in option.water_route
    ])


def _build_domain_catalog():
    catalog = DomainCatalog()
    action_codes_by_intention = {code.value: [] for code in INTENTION_DEFINITIONS}
    activity_action_codes = {}
    for activity_name, definition in ACTIVITY_DEFINITIONS.items():
        parent = INTENTION_FOR_PRESSURE[definition.pressure].value
        code = f"activity:{activity_name.value}"
        parents = [parent]
        if activity_name == ActivityName.DRINK_WATER:
            parents.append(IntentionName.QUENCH_THIRST.value)
        activity_action_codes[activity_name] = code
        for parent_code in parents:
            action_codes_by_intention[parent_code].append(code)
        required_things = {
            ActivityName.EAT: ("food",),
            ActivityName.DRINK_WATER: ("water",),
            ActivityName.TRAVEL_TO_WATER_SOURCE: ("water",),
            ActivityName.SLEEP: ("bed",),
            ActivityName.READ: ("book",),
            ActivityName.WATCH_TV: ("television",),
        }.get(activity_name, ())
        service_codes = {
            ActivityName.EAT: ("restaurant_meal",),
            ActivityName.DRINK_WATER: ("drinking_water",),
            ActivityName.TRAVEL_TO_WATER_SOURCE: ("known_water_source",),
            ActivityName.SLEEP: ("sleeping_place",),
            ActivityName.READ: ("reading",),
            ActivityName.WATCH_TV: ("television",),
        }.get(activity_name, ())
        catalog.register_action(DomainActionDefinition(
            code=code, intention_codes=tuple(parents), payload_key="DecisionOption",
            eligibility_key=("water_source_travel_eligibility"
                             if activity_name == ActivityName.TRAVEL_TO_WATER_SOURCE
                             else "registered_activity_eligibility"),
            apply_key="activity_action_handler",
            completion_key="activity_completion_policy", thing_codes=required_things,
            service_codes=service_codes,
            option_provider_key=("water_source_travel_options"
                                 if activity_name == ActivityName.TRAVEL_TO_WATER_SOURCE else
                                 "registered_drink_water_options"
                                 if activity_name == ActivityName.DRINK_WATER else None),
        ))
    direct_adapters = (
        (PressureDeferralOption, "pressure_deferral", IntentionName.DEFER_PRESSURE),
        (MealSeatWaitOption, "meal_seat_wait", IntentionName.HANDLE_MEAL_WAIT),
        (NoticeReadOption, "notice_read", IntentionName.HANDLE_NOTICE),
        (RestaurantEntranceSignReadOption, "restaurant_entrance_sign_read",
         IntentionName.HANDLE_NOTICE),
        (NoticeDistributionOption, "notice_distribution", IntentionName.HANDLE_NOTICE),
        (StaffNoticeCheckOption, "staff_notice_check", IntentionName.HANDLE_NOTICE),
        (StaffWorkOption, "staff_work", IntentionName.DO_WORK),
        (StaffTaskOfferOption, "staff_task_offer", IntentionName.RESPOND_TO_TASK),
        (RoomVisitResponseOption, "room_visit_response", IntentionName.HANDLE_ROOM_VISIT),
        (RoomVisitAccessOption, "room_visit_access", IntentionName.HANDLE_ROOM_VISIT),
        (PartyMealProposalOption, "party_meal_proposal", IntentionName.COORDINATE_PARTY_MEAL),
        (PartyMealResponseOption, "party_meal_response", IntentionName.COORDINATE_PARTY_MEAL),
        (PartyMealCancellationOption, "party_meal_cancellation", IntentionName.COORDINATE_PARTY_MEAL),
        (ReceptionInquiryOption, "reception_inquiry", IntentionName.SEEK_RECEPTION_SERVICE),
        (ReceptionServiceWaitOption, "reception_service_wait", IntentionName.SEEK_RECEPTION_SERVICE),
        (StaffRoomOfferOption, "staff_room_offer", IntentionName.ARRANGE_STAFF_ACCOMMODATION),
        (StaffRoomReleaseOption, "staff_room_release", IntentionName.ARRANGE_STAFF_ACCOMMODATION),
        (StaffRoomCoallocationOption, "staff_room_coallocation", IntentionName.ARRANGE_STAFF_ACCOMMODATION),
        (StaffAccommodationRequestOption, "staff_accommodation_request",
         IntentionName.ARRANGE_STAFF_ACCOMMODATION),
        (StaffRoomTimeSharingOption, "staff_room_time_sharing",
         IntentionName.ARRANGE_STAFF_ACCOMMODATION),
        (StaffRoomTimeSharingRequestOption, "staff_room_time_sharing_request",
         IntentionName.ARRANGE_STAFF_ACCOMMODATION),
    )
    for payload_type, code, parent in direct_adapters:
        parent_code = parent.value
        action_codes_by_intention[parent_code].append(code)
        parent_codes = ((parent_code, IntentionName.REST.value)
                        if payload_type in (StaffAccommodationRequestOption, StaffRoomOfferOption)
                        else (parent_code,))
        catalog.register_action(DomainActionDefinition(
            code=code, intention_codes=parent_codes, payload_key=payload_type.__name__,
            eligibility_key=f"{code}_eligibility", apply_key=None,
            completion_key=f"{code}_completion", application_mode="compatibility",
        ))
        if IntentionName.REST.value in parent_codes and parent_code != IntentionName.REST.value:
            action_codes_by_intention[IntentionName.REST.value].append(code)
        catalog.register_adapter(ActionAdapter(payload_type, lambda _item, _context, value=code: value,
                                               lambda _item, _context, value=parent_code: value))
    for pressure, intention in INTENTION_FOR_PRESSURE.items():
        catalog.register_need(NeedDefinition(
            code=pressure.value, source_key=f"PersonState.needs.{pressure.value}",
            threshold=PRESSURE_DEFINITIONS[pressure].offers_at,
            candidate_intentions=(intention.value,),
            candidate_provider_key=f"pressure_candidates:{pressure.value}",
        ))
    for code, definition in INTENTION_DEFINITIONS.items():
        catalog.register_intention(DomainIntentionDefinition(
            code=code.value, label=definition.label, desired_outcome=definition.meaning,
            need_codes=(definition.pressure.value,) if definition.pressure is not None else (),
            action_codes=tuple(sorted(set(action_codes_by_intention[code.value]))),
            continuation_key=f"{code.value}_continuation",
        ))
        def continue_until_outcome(code=code):
            def completed(context):
                person = context["person"]
                definition = INTENTION_DEFINITIONS[code]
                if definition.pressure is None:
                    return True
                pressure = definition.pressure.value
                return person["needs"].get(
                    pressure, 0,
                ) < PRESSURE_DEFINITIONS[definition.pressure].offers_at
            return completed
        catalog.register_handler(f"{code.value}_continuation", continue_until_outcome())
    catalog.register_handler(
        "activity_completion_policy",
        lambda context: context["activity"].get("activity_code")
        != ActivityName.TRAVEL_TO_WATER_SOURCE.value,
    )
    things = (
        ThingDefinition("food", "Food offered through a typed meal service."),
        ThingDefinition("water", "Non-alcoholic drinking water at a typed offering."),
        ThingDefinition("bed", "A sleeping place that the owner is permitted to use."),
        ThingDefinition("book", "A reading capability only where a typed activity is offered."),
        ThingDefinition("television", "A television capability only where a typed activity is offered."),
    )
    for thing in things:
        catalog.register_thing(thing)
    for code, things_used, actions_used, offering in (
        ("restaurant_meal", ("food",), (activity_action_codes[ActivityName.EAT],), "meal_service"),
        ("drinking_water", ("water",),
         (activity_action_codes[ActivityName.DRINK_WATER],), "Location.activities"),
        ("known_water_source", ("water",),
         (activity_action_codes[ActivityName.TRAVEL_TO_WATER_SOURCE],),
         "OwnerSourceLinkedWaterEvidence"),
        ("sleeping_place", ("bed",), (activity_action_codes[ActivityName.SLEEP],), "Location.activities"),
        ("reading", ("book",), (activity_action_codes[ActivityName.READ],), "Location.activities"),
        ("television", ("television",), (activity_action_codes[ActivityName.WATCH_TV],),
         "Location.activities"),
    ):
        catalog.register_service(LocationServiceDefinition(
            code, things_used, actions_used, offering,
            "water_source_offerings" if code == "known_water_source" else None,
        ))
    for pressure in PRESSURE_DEFINITIONS:
        catalog.register_handler(f"pressure_candidates:{pressure.value}",
                                 _pressure_intention_provider(pressure.value))
    catalog.register_handler("water_source_offerings", _water_offering_provider)
    catalog.register_handler("water_source_travel_options", _water_source_option_provider)
    catalog.register_handler("registered_drink_water_options",
                             _registered_local_activity_options(ActivityName.DRINK_WATER))
    catalog.register_handler("registered_activity_eligibility", lambda _payload, _context, _offerings: True)
    catalog.register_handler("water_source_travel_eligibility", _water_source_option_eligible)
    catalog.register_adapter(ActionAdapter(
        DecisionOption, lambda item, _context: f"activity:{item.activity_code}",
        lambda item, _context: item.intention_code.value,
    ))
    # DomainCatalog dispatches by exact payload type, so the typed wait subclass
    # needs an adapter to its already-registered activity action.
    catalog.register_adapter(ActionAdapter(
        PreServiceMealWaitOption, lambda item, _context: f"activity:{item.activity_code}",
        lambda item, _context: item.intention_code.value,
    ))
    catalog.validate()
    return catalog


DOMAIN_CATALOG = _build_domain_catalog()


def project_knowledge(owner_id, evidence, as_of):
    """Return this person's evidence available by a simulation-time boundary."""
    records = [EvidenceRecord.model_validate(item.model_dump() if hasattr(item, "model_dump") else item)
               for item in evidence]
    records = [item for item in records if item.owner_id == owner_id and item.learned_at <= as_of
               and item.predicate != EvidencePredicate.NOTICE_OBSERVATION.value]
    records.sort(key=lambda item: (item.learned_at, item.source, item.subject_id, item.predicate))
    return [KnownEvidence.model_validate(item.model_dump(exclude={
        "owner_id", "evidence_id", "correction_of_id"
    }))
            for item in records[-30:]]


def project_understanding(owner_id, evidence, as_of):
    """Summarize declared current claims without hiding conflicting sources."""
    records = [EvidenceRecord.model_validate(item.model_dump() if hasattr(item, "model_dump") else item)
               for item in evidence]
    records = [item for item in records if item.owner_id == owner_id and item.learned_at <= as_of]
    records.sort(key=lambda item: (item.learned_at, item.source, item.subject_id,
                                   item.predicate, item.evidence_id or 0))
    superseded = {item.correction_of_id for item in records
                  if item.correction_of_id is not None}
    active = [item for item in records if item.evidence_id not in superseded]

    latest_effective = {}
    for item in active:
        try:
            predicate = ClaimPredicate(item.predicate)
        except ValueError:
            continue
        policy = CLAIM_POLICIES.get((item.subject_kind, predicate))
        if policy is None or policy.resolution != ClaimResolution.LATEST_EFFECTIVE_TIME:
            continue
        key = (item.subject_kind, item.subject_id, predicate)
        latest_effective[key] = max(latest_effective.get(key, item.effective_at), item.effective_at)

    groups = {}
    for item in active:
        try:
            predicate = ClaimPredicate(item.predicate)
        except ValueError:
            continue
        policy = CLAIM_POLICIES.get((item.subject_kind, predicate))
        if policy is None or policy.resolution != ClaimResolution.LATEST_EFFECTIVE_TIME:
            continue
        fact_key = (item.subject_kind, item.subject_id, predicate)
        if item.effective_at == latest_effective.get(fact_key):
            key = (*fact_key, item.effective_at)
            groups.setdefault(key, []).append(item)

    claims = []
    for (subject_kind, subject_id, predicate, effective_at), sources in sorted(
            groups.items(), key=lambda group: (group[0][3], group[0][0].value,
                                                group[0][1], group[0][2].value)):
        distinct_values = {json_value(item.value) for item in sources}
        status = (UnderstandingStatus.DISPUTED if len(distinct_values) > 1 else
                  UnderstandingStatus.CORRECTED if any(item.correction_of_id for item in sources) else
                  UnderstandingStatus.CONSISTENT)
        value = sources[0].value if len(distinct_values) == 1 else None
        claims.append(KnownUnderstanding(
            subject_kind=subject_kind, subject_id=subject_id, predicate=predicate,
            effective_at=effective_at, status=status, value=value,
            evidence=[EvidenceCitation(
                value=item.value, kind=item.kind, source=item.source, learned_at=item.learned_at,
                effective_at=item.effective_at, source_event_sequence=item.source_event_sequence,
                corrects_event_sequence=item.corrects_event_sequence,
            ) for item in sources],
        ))
    return claims


def json_value(value):
    """Return a stable representation for JSON scalar or structured claim values."""
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def activity_duration_seconds(activity_name, person, simulation_time, run_seed=0):
    """Freeze a ranged duration from a stable key without advancing shared RNG state."""
    definition = ACTIVITY_DEFINITIONS[activity_name]
    if definition.duration_min_seconds is None:
        return definition.duration_seconds
    key = f"live-activity-duration-v1:{run_seed}:{person.id}:{simulation_time}:{activity_name.value}"
    sample = int.from_bytes(sha256(key.encode("utf-8")).digest()[:8], "big")
    return definition.duration_min_seconds + sample % (
        definition.duration_max_seconds - definition.duration_min_seconds + 1
    )


def _interval_overlap_seconds(start, end, interval_start, interval_end):
    """Return the length of intersection between two half-open intervals."""
    return max(0, min(end, interval_end) - max(start, interval_start))


def _staff_break_interval_for_shift(schedule_code, shift_start, *, break_start=None, break_end=None):
    """Place the frozen daily break interval on the calendar date inside this shift."""
    schedule_name = StaffScheduleName(schedule_code)
    schedule = STAFF_SCHEDULE_DEFINITIONS[schedule_name]
    shift = STAFF_SHIFT_DEFINITIONS[schedule.shift]
    break_start = schedule.break_start_seconds if break_start is None else break_start
    break_end = schedule.break_end_seconds if break_end is None else break_end
    shift_day_start = shift_start - shift.start_seconds
    break_day_start = shift_day_start
    if break_start < shift.start_seconds:
        break_day_start += SECONDS_PER_DAY
    return break_day_start + break_start, break_day_start + break_end


def _scheduled_work_overlap_seconds(sleep_start, sleep_end, shift_start, shift_end,
                                    break_start, break_end):
    """Return sleep/shift overlap excluding the scheduled break interval."""
    shift_overlap = _interval_overlap_seconds(sleep_start, sleep_end, shift_start, shift_end)
    break_overlap = _interval_overlap_seconds(
        max(sleep_start, shift_start), min(sleep_end, shift_end), break_start, break_end,
    )
    return max(0, shift_overlap - break_overlap)


def _value(item, key):
    return getattr(item, key) if hasattr(item, key) else item[key]


def _notice_distribution_options(source_report_event_sequence):
    if source_report_event_sequence is None:
        return []
    boards = list(NoticeBoardId)
    bundles = list(NOTICE_CLAIM_BUNDLES)
    configurations = [(NoticeDistributionMode.NONE, ())]
    for size in range(1, len(boards) + 1):
        for selected in combinations(boards, size):
            for claim_bundle in bundles:
                configurations.append((NoticeDistributionMode.MIRROR,
                                       tuple((board, claim_bundle) for board in selected)))
            if size > 1:
                for assigned in product(bundles, repeat=size):
                    if len(set(assigned)) == 1:
                        continue
                    configurations.append((NoticeDistributionMode.PER_BOARD,
                                           tuple(zip(selected, assigned, strict=True))))
    options = []
    for mode, config in configurations:
        assignments = [NoticeBoardAssignment(board_id=board, claim_bundle_id=bundle)
                       for board, bundle in config]
        descriptor = ",".join(f"{board.value}={bundle.value}" for board, bundle in config) or "none"
        option_id = f"notice-distribution:{source_report_event_sequence}:{mode.value}:{descriptor}"
        options.append(NoticeDistributionOption(
            id=option_id, kind="notice_distribution",
            source_report_event_sequence=source_report_event_sequence,
            mode=mode, board_assignments=assignments,
            reason=("Choose whether to post the exact Head Chef report claims on the listed boards. "
                    "The boards have fixed audiences and locations; wording uses only approved claims."),
            label=("Do not post a notice" if not config else
                   f"Post {mode.value.replace('_', ' ')} notice on "
                   + ", ".join(board.value.replace("-", " ") for board, _ in config)),
        ))
    return options


def build_options(person: PersonState, locations: list[dict], *, reachable_location_codes,
                  simulation_time=LIVE_START, staff_tasks=None, direct_reports=None,
                  staff_work_offers=None,
                  room_visit_requests=None, room_visit_access=None, include_pressure_deferral=True,
                  meal_windows=None, staff_break_windows=None,
                  pre_service_meal_wait_lead_seconds=0, route_duration_estimates=None,
                  current_activity=None, meal_seat_wait=None, notice_read_reason=None,
                  reception_inquiry_need=None, reception_service_wait=None, staff_room_offer=None,
                  staff_room_coallocation_enabled=False,
                  staff_room_coallocation=None, staff_room_coallocation_outcomes=None,
                  staff_room_time_sharing_enabled=False, staff_room_time_sharing=None,
                  staff_accommodation_policy_known=False,
                  run_seed=0,
                  party_meal_proposal=None, party_meal_invitations=None,
                  cancellable_party_meal_plans=None,
                  notice_distribution_report_sequence=None,
                  notice_read_posted_event_sequence=None,
                  restaurant_sign_event_sequence=None,
                  restaurant_sign_already_read=False,
                  staff_notice_check_available=False,
                  ) -> list[PreServiceMealWaitOption | DecisionOption | StaffWorkOption | StaffTaskOfferOption |
                            RoomVisitResponseOption | RoomVisitAccessOption | MealSeatWaitOption |
                            NoticeReadOption | RestaurantEntranceSignReadOption |
                            NoticeDistributionOption | StaffNoticeCheckOption | ReceptionInquiryOption | PartyMealProposalOption |
                            PartyMealResponseOption | PartyMealCancellationOption |
                            StaffRoomOfferOption | StaffRoomCoallocationOption |
                            StaffAccommodationRequestOption | StaffRoomTimeSharingOption |
                            StaffRoomTimeSharingRequestOption]:
    """Match pressures to catalogued activities in accessible, reachable spaces."""
    options = []
    route_duration_estimates = route_duration_estimates or {}
    if (person.role == "staff" and person.staff_profile is not None
            and person.staff_profile.job_code == StaffJobName.HOTEL_MANAGER.value):
        options.extend(_notice_distribution_options(notice_distribution_report_sequence))
    interruption = (ActivityInterruptionContext.model_validate(current_activity)
                    if current_activity is not None else None)
    current_activity_interruptible = bool(interruption and activity_is_interruptible(
        interruption.activity_code, interruption.status, interruption.wait_reason,
    ))
    seat_wait = MealSeatWaitContext.model_validate(meal_seat_wait) if meal_seat_wait else None
    inquiry_need = (ReceptionInquiryNeedContext.model_validate(reception_inquiry_need)
                    if reception_inquiry_need is not None else None)
    reception = next((location for location in locations if location["id"] == "reception"), None)
    can_start_inquiry = person.activity_id is None or current_activity_interruptible
    if (staff_room_time_sharing_enabled and person.role == "staff"
            and person.staff_profile is not None
            and person.staff_profile.duty_state == StaffDutyStateName.OFF_SHIFT
            and person.needs.get(PressureName.FATIGUE.value, 0)
            >= PRESSURE_DEFINITIONS[PressureName.FATIGUE].offers_at
            and person.personal_room_code is None and staff_accommodation_policy_known
            and "reception" in person.known_location_codes
            and "reception" in reachable_location_codes and reception is not None
            and "staff" in reception.get("access_roles", []) and can_start_inquiry):
        interval_end = next_staff_shift_start(person.staff_profile.schedule_code, simulation_time)
        if interval_end > simulation_time:
            options.append(StaffRoomTimeSharingRequestOption(
                id=f"staff-room-time-share-request:{person.id}:{simulation_time}",
                kind="staff_room_time_sharing_request", target_location_name=reception["name"],
                interval_start_at=simulation_time, interval_end_at=interval_end,
                interrupts_activity=interruption,
                reason=("You are off shift, meet the sleep threshold, have no personal staff room, know "
                        "the accommodation policy, and can reach reception. Reception will ask an existing "
                        "holder privately; agreeing only permits a later explicit handover, and the requested "
                        "window ends when your next shift begins."),
                label="Ask reception about time-sharing a staff sleeping place",
            ))
    if (person.role == "staff" and person.staff_profile is not None
            and person.staff_profile.duty_state == StaffDutyStateName.OFF_SHIFT
            and person.needs.get(PressureName.FATIGUE.value, 0)
            >= PRESSURE_DEFINITIONS[PressureName.FATIGUE].offers_at
            and person.personal_room_code is None and staff_accommodation_policy_known
            and staff_room_offer is None
            and "reception" in person.known_location_codes
            and "reception" in reachable_location_codes and reception is not None
            and "staff" in reception.get("access_roles", []) and can_start_inquiry):
        options.append(StaffAccommodationRequestOption(
            id=f"staff-accommodation-request:{person.id}:{simulation_time}",
            kind="staff_accommodation_request", target_location_name=reception["name"],
            interrupts_activity=interruption,
            reason=("You are off shift, your fatigue meets the sleep threshold, you have no personal room, "
                    "you know reception arranges staff accommodation, and you can reach the desk. "
                    + ("If no private designated room is available, reception may ask each current holder "
                       "privately; sharing requires unanimous consent, lasts for the run, and each holder can "
                       "release only their own grant."
                       if staff_room_coallocation_enabled else "")),
            label=("Ask reception about a private staff room or possible shared place"
                   if staff_room_coallocation_enabled else "Ask reception about staff accommodation"),
            estimated_duration_seconds=0,
        ))
    offer_context = (StaffRoomOfferContext.model_validate(staff_room_offer)
                     if staff_room_offer is not None else None)
    if (offer_context is not None and person.role == "staff"
            and offer_context.owner_id == person.id):
        options.extend((
            StaffRoomOfferOption(
                id=f"staff-room-offer:{offer_context.offer_id}:accept", kind="staff_room_offer",
                offer_id=offer_context.offer_id, action=StaffRoomOfferActionName.ACCEPT,
                room_code=offer_context.room_code,
                reason="Reception offered this room to you. Accepting grants your personal use only if it remains available.",
                label="Accept the offered staff room", estimated_duration_seconds=0,
            ),
            StaffRoomOfferOption(
                id=f"staff-room-offer:{offer_context.offer_id}:decline", kind="staff_room_offer",
                offer_id=offer_context.offer_id, action=StaffRoomOfferActionName.DECLINE,
                room_code=offer_context.room_code,
                reason="You may decline this room and keep your current accommodation.",
                label="Decline the offered staff room", estimated_duration_seconds=0,
            ),
        ))
    if staff_room_coallocation is not None and staff_room_coallocation.get("owner_id") == person.id:
        options.extend((
            StaffRoomCoallocationOption(
                id=f"room-share:{staff_room_coallocation['request_id']}:accept",
                kind="staff_room_coallocation", request_id=staff_room_coallocation["request_id"],
                action="accept", reason=(f"{staff_room_coallocation['requester_name']} asks to join your own "
                                         "allocated staff bedroom. Your grant lasts for the run, and you may "
                                         "release only your own."),
                label="Accept the shared staff room",
            ),
            StaffRoomCoallocationOption(
                id=f"room-share:{staff_room_coallocation['request_id']}:decline",
                kind="staff_room_coallocation", request_id=staff_room_coallocation["request_id"],
                action="decline", reason=("You may decline without changing your allocation; your response "
                                           "stays private from the requester."),
                label="Decline the shared staff room",
            ),
        ))
    for time_share in staff_room_time_sharing or []:
        if time_share.get("owner_id") != person.id:
            continue
        context = StaffRoomTimeSharingContext.model_validate(time_share)
        if context.phase == "holder_consent":
            options.extend((
                StaffRoomTimeSharingOption(
                    id=f"time-share:{context.request_id}:holder-accept", kind="staff_room_time_sharing",
                    request_id=context.request_id, action="holder_accept",
                    sleeping_place_generation=time_share["generation"],
                    allocation_event_sequence=time_share["allocation_event_sequence"],
                    reason=(f"{context.requester_name} asks to use your sleeping place during the "
                            f"off-duty interval ending at {context.interval_end_at}. Accepting only "
                            "allows them to consider the terms; it does not transfer your room."),
                    label="Consider the private time-sharing request"),
                StaffRoomTimeSharingOption(
                    id=f"time-share:{context.request_id}:holder-decline", kind="staff_room_time_sharing",
                    request_id=context.request_id, action="holder_decline",
                    sleeping_place_generation=time_share["generation"],
                    allocation_event_sequence=time_share["allocation_event_sequence"],
                    reason="Declining keeps your existing room permission unchanged.",
                    label="Decline the private time-sharing request"),
            ))
        elif context.phase == "requester_consent":
            options.extend((
                StaffRoomTimeSharingOption(
                    id=f"time-share:{context.request_id}:requester-accept", kind="staff_room_time_sharing",
                    request_id=context.request_id, action="requester_accept",
                    sleeping_place_generation=time_share["generation"],
                    allocation_event_sequence=time_share["allocation_event_sequence"],
                    reason="These anonymous terms describe a possible future handover, not current room access.",
                    label="Accept the anonymous time-sharing terms"),
                StaffRoomTimeSharingOption(
                    id=f"time-share:{context.request_id}:requester-decline", kind="staff_room_time_sharing",
                    request_id=context.request_id, action="requester_decline",
                    sleeping_place_generation=time_share["generation"],
                    allocation_event_sequence=time_share["allocation_event_sequence"],
                    reason="Declining ends this proposal without changing the holder's room permission.",
                    label="Decline the anonymous time-sharing terms"),
            ))
        elif context.phase == "holder_handover":
            options.append(StaffRoomTimeSharingOption(
                id=f"time-share:{context.request_id}:handover", kind="staff_room_time_sharing",
                request_id=context.request_id, action="handover",
                sleeping_place_generation=time_share["generation"],
                allocation_event_sequence=time_share["allocation_event_sequence"],
                reason="Both people agreed. You are awake and outside; handing over now changes room permission.",
                label="Hand over the staff sleeping place"))
        elif context.phase == "successor_release":
            options.append(StaffRoomTimeSharingOption(
                id=f"time-share:{context.request_id}:release", kind="staff_room_time_sharing",
                request_id=context.request_id, action="release",
                sleeping_place_generation=time_share["generation"],
                allocation_event_sequence=time_share["allocation_event_sequence"],
                reason="You are the current successor, awake and outside. Release the temporary room grant now.",
                label="Release the temporary staff sleeping place"))
        if context.phase in {"holder_consent", "requester_consent", "holder_handover",
                             "holder_waiting", "requester_waiting", "requester_handover"}:
            options.append(StaffRoomTimeSharingOption(
                id=f"time-share:{context.request_id}:cancel", kind="staff_room_time_sharing",
                request_id=context.request_id, action="cancel",
                sleeping_place_generation=time_share["generation"],
                allocation_event_sequence=time_share["allocation_event_sequence"],
                reason="Cancel the pending agreement without transferring room permission.",
                label="Cancel the time-sharing proposal"))
    has_temporary_room_release = any(item.get("owner_id") == person.id
                                     and item.get("phase") == "successor_release"
                                     for item in staff_room_time_sharing or [])
    if (not has_temporary_room_release
            and person.role == "staff" and person.staff_profile is not None
            and person.personal_room_code is not None
            and person.personal_room_allocation_event_sequence is not None
            and not person.is_asleep
            and person.location_id != person.personal_room_code
            and person.needs.get(PressureName.FATIGUE.value, 0)
            < PRESSURE_DEFINITIONS[PressureName.FATIGUE].offers_at):
        options.append(StaffRoomReleaseOption(
            id=f"staff-room-release:{person.id}:{simulation_time}",
            kind="staff_room_release", room_code=person.personal_room_code,
            allocation_event_sequence=person.personal_room_allocation_event_sequence,
            reason=("You are awake and outside your personal staff room, and your fatigue is below the sleep "
                    "threshold. You can keep it reserved or release it; getting a room again later requires "
                    "another reception request."),
            label="Release your staff room", estimated_duration_seconds=0,
        ))
    if (inquiry_need is not None and person.role == "guest"
            and inquiry_need.owner_id == person.id
            and inquiry_need.status == ReceptionInquiryStatusName.OPEN
            and "reception" in person.known_location_codes
            and "reception" in reachable_location_codes
            and reception is not None
            and "guest" in reception.get("access_roles", [])
            and can_start_inquiry):
        question = ReceptionQuestionName(inquiry_need.question_code)
        question_labels = {
            ReceptionQuestionName.ROAD_STATUS: "the latest road report",
        }
        options.append(ReceptionInquiryOption(
            id=f"reception-inquiry:{inquiry_need.id}", kind="reception_inquiry",
            inquiry_id=inquiry_need.id, question_code=question,
            target_location_name=reception["name"], reason=inquiry_need.reason,
            interrupts_activity=interruption,
            label=f"Ask at reception for {question_labels[question]}",
            estimated_duration_seconds=0,
        ))
    if reception_service_wait is not None:
        wait_context = ReceptionServiceWaitContext.model_validate(reception_service_wait)
        wait_for_role = ((person.role == "guest"
                          and wait_context.question_code == ReceptionQuestionName.ROAD_STATUS)
                         or (person.role == "staff"
                             and wait_context.question_code in (ReceptionQuestionName.STAFF_ACCOMMODATION,
                                                                ReceptionQuestionName.STAFF_ROOM_TIME_SHARING)))
        if (wait_for_role and wait_context.owner_id == person.id
                and wait_context.deadline_at > simulation_time
                and "reception" in person.known_location_codes
                and "reception" in reachable_location_codes):
            busy_text = ("The desk appeared busy or unattended when you arrived. "
                         if wait_context.observed_busy
                         else "The desk appeared available when you arrived. ")
            reason = (f"{busy_text}{wait_context.observed_queue_ahead} people were ahead at arrival; "
                      f"your wait deadline is simulated second {wait_context.deadline_at}.")
            wait_options = [
                ReceptionServiceWaitOption(
                    id=f"reception-service:{wait_context.request_id}:wait",
                    kind="reception_service_wait", request_id=wait_context.request_id,
                    action=ReceptionServiceWaitActionName.WAIT, reason=reason,
                    label="Wait for the receptionist", estimated_duration_seconds=0,
                ),
                ReceptionServiceWaitOption(
                    id=f"reception-service:{wait_context.request_id}:leave",
                    kind="reception_service_wait", request_id=wait_context.request_id,
                    action=ReceptionServiceWaitActionName.LEAVE, reason=reason,
                    label="Leave the reception queue", estimated_duration_seconds=0,
                ),
            ]
            options.extend(wait_options)
    if seat_wait is not None:
        options.append(MealSeatWaitOption(
            id=f"meal-seat-wait:{seat_wait.activity_id}:continue",
            kind="meal_seat_wait", activity_id=seat_wait.activity_id,
            action="continue_waiting", people_ahead=seat_wait.people_ahead,
            deadline_at=seat_wait.deadline_at,
            reason=(f"You are waiting for a meal seat. {seat_wait.people_ahead} people are ahead of you. "
                    f"Your patience gives you until simulated second {seat_wait.deadline_at} to wait."),
            label="Keep waiting for a meal seat", estimated_duration_seconds=0,
        ))
    active_role_work_obligation = _active_role_work_obligation(
        person, staff_tasks, simulation_time, staff_break_windows,
    )
    for location in sorted(locations, key=lambda item: item["id"]):
        try:
            setting_name = SettingName(location.get("setting"))
            if setting_name not in SETTING_DEFINITIONS:
                raise ValueError(setting_name.value)
        except ValueError as error:
            raise ValueError(f"Location {location['id']} uses undeclared setting {location.get('setting')!r}") from error
        declared_activities = []
        for activity_code in sorted(set(location.get("activities", []))):
            try:
                activity_name = ActivityName(activity_code)
                if activity_name not in ACTIVITY_DEFINITIONS:
                    raise ValueError(activity_code)
                declared_activities.append((activity_code, activity_name))
            except ValueError as error:
                raise ValueError(f"Location {location['id']} offers undeclared activity {activity_code!r}") from error
        if location["id"] not in person.known_location_codes:
            continue
        if location["id"] not in reachable_location_codes:
            continue
        if person.role not in location.get("access_roles", ["guest", "staff"]):
            continue
        if not personal_room_use_allowed(role=person.role, party_code=person.party_code,
                                         location=location, personal_room_code=person.personal_room_code):
            continue
        if (person.role == "guest" and location.get("party_code")
                and location["party_code"] != person.party_code):
            continue
        for activity_code, activity_name in declared_activities:
            if (person.role == "staff" and location.get("sleeping_capacity") is not None
                    and activity_name != ActivityName.SLEEP):
                continue
            if (interruption is not None and interruption.activity_code == ActivityName.EAT
                    and interruption.wait_reason == ActivityWaitReasonName.SEATING
                    and activity_name == ActivityName.EAT):
                continue
            definition = ACTIVITY_DEFINITIONS[activity_name]
            if activity_name == ActivityName.SLEEP and (
                    location.get("sleeping_capacity") is None
                    or (person.role == "staff" and (
                        person.staff_profile is None
                        or person.staff_profile.duty_state != StaffDutyStateName.OFF_SHIFT
                        or person.personal_room_code != location["id"]
                    ))):
                continue
            if active_role_work_obligation and not definition.may_precede_due_work:
                continue
            meal_service = definition.meal_service
            service_window = None
            service_location_code = None
            pre_service_opening_at = None
            route_duration_estimate = None
            if meal_service is not None:
                if person.role == "guest":
                    service_window = meal_window_at(simulation_time, meal_windows)
                    service_location_code = meal_service.guest_location_code
                    if service_window is None:
                        next_opening = next_meal_opening_after(simulation_time, meal_windows)
                        if (activity_name != ActivityName.EAT or next_opening is None
                                or pre_service_meal_wait_lead_seconds == 0
                                or next_opening[0] - simulation_time > pre_service_meal_wait_lead_seconds):
                            continue
                        pre_service_opening_at, service_window = next_opening
                        route_duration_estimate = route_duration_estimates.get(service_location_code)
                        if route_duration_estimate is None:
                            continue
                else:
                    profile = person.staff_profile
                    if (profile is None or not meal_service.requires_staff_break
                            or profile.duty_state != StaffDutyStateName.BREAK_AVAILABLE):
                        continue
                    service_window = meal_service.staff_window
                    service_location_code = meal_service.staff_location_code
                if location["id"] != service_location_code:
                    continue
            if (person.role == "staff" and person.staff_profile is not None
                    and definition.requires_staff_break_in_staff_space
                    and setting_name == SettingName.STAFF_ONLY
                    and person.staff_profile.duty_state == StaffDutyStateName.ON_SHIFT):
                continue
            if not any(eligibility.role == person.role and setting_name in eligibility.settings
                       for eligibility in definition.eligible_contexts):
                continue
            if pre_service_opening_at is not None:
                pressure_name = definition.pressure
                deferral = person.pressure_deferrals.get(pressure_name)
                if deferral is not None and deferral.review_at is not None and deferral.review_at > simulation_time:
                    continue
                threshold = PRESSURE_DEFINITIONS[pressure_name].offers_at
                pressure = person.needs.get(pressure_name)
                if pressure is None or not threshold <= pressure <= 1:
                    continue
                intention_name = INTENTION_FOR_PRESSURE[pressure_name]
                setting = setting_name.value
                options.append(PreServiceMealWaitOption(
                    id=(f"pre-service-meal-wait:{service_window.value}:"
                        f"{pre_service_opening_at}"),
                    kind="pre_service_meal_wait", target_location_id=service_location_code,
                    service_window=service_window, service_location_code=service_location_code,
                    activity_code=ActivityName.PRE_SERVICE_MEAL_WAIT.value,
                    interrupts_activity=interruption, intention_code=intention_name,
                    setting=setting,
                    reason=(f"{pressure_name.value} pressure is {pressure:.2f}, meeting threshold "
                            f"{threshold:.2f}; the check-in meal schedule shows {service_window.value} "
                            f"opening at simulated second {pre_service_opening_at}, within the configured "
                            f"{pre_service_meal_wait_lead_seconds}-second look-ahead. The restaurant route "
                            f"estimate is {route_duration_estimate} seconds. Choosing this travels and waits "
                            "until opening; it does not place an order or reserve a seat."),
                    label=f"Travel to the restaurant and wait for {service_window.value} service to open",
                    estimated_duration_seconds=0,
                    opening_at=pre_service_opening_at,
                    route_duration_estimate_seconds=route_duration_estimate,
                ))
                continue
            same_location = location["id"] == person.location_id
            if definition.local_only and not same_location:
                continue
            pressure_name = definition.pressure
            deferral = person.pressure_deferrals.get(pressure_name)
            if deferral is not None and deferral.review_at is not None and deferral.review_at > simulation_time:
                continue
            intention_name = INTENTION_FOR_PRESSURE.get(pressure_name)
            if intention_name is None:
                raise ValueError(f"No intention is declared for pressure {pressure_name.value!r}")
            intention = INTENTION_DEFINITIONS[intention_name]
            threshold = PRESSURE_DEFINITIONS[pressure_name].offers_at
            pressure = person.needs.get(pressure_name)
            if pressure is None or not threshold <= pressure <= 1:
                continue
            if same_location:
                label = definition.local_label
                option_kind = activity_name.value
                target = None
            else:
                label = definition.remote_label.format(location=location["name"])
                option_kind = "go_to_activity"
                target = location["id"]
            setting = setting_name.value
            setting_definition = SETTING_DEFINITIONS[setting_name]
            label = f"{label} ({setting_definition.meaning})"
            continuing = (interruption is not None and current_activity_interruptible
                          and interruption.activity_code == activity_name
                          and same_location)
            if continuing:
                option_kind = "continue"
            interrupts_activity = interruption if interruption is not None and not continuing else None
            interruption_reason = (f" Selecting this interrupts your current {interruption.activity_code.value} "
                                   f"activity and preserves {interruption.remaining_seconds} seconds remaining."
                                   if interrupts_activity is not None else "")
            meal_reason = ""
            if service_window is not None:
                window = meal_service_windows_for(
                    person, meal_windows, staff_break_windows,
                ).get(service_window)
                if window is None:
                    raise ValueError(f"No meal service window is defined for {service_window.value!r}")
                if service_window == MealWindowName.STAFF_BREAK:
                    meal_reason = f"; this is the {window.label.lower()}"
                else:
                    meal_reason = (f"; the {window.label.lower()} window is open until "
                                   f"{window.end_seconds // 3600:02}:"
                                   f"{window.end_seconds % 3600 // 60:02}")
            staff_sleep = activity_name == ActivityName.SLEEP and person.role == "staff"
            if staff_sleep:
                durations = range(
                    definition.duration_min_seconds,
                    definition.duration_max_seconds + 1,
                    3_600,
                )
                next_shift_at = next_staff_shift_start(
                    person.staff_profile.schedule_code, simulation_time,
                )
                shift = STAFF_SHIFT_DEFINITIONS[
                    STAFF_SCHEDULE_DEFINITIONS[person.staff_profile.schedule_code].shift
                ]
                shift_duration = (shift.end_seconds - shift.start_seconds) % SECONDS_PER_DAY
                next_shift_end_at = next_shift_at + shift_duration
                next_break_start_at, next_break_end_at = _staff_break_interval_for_shift(
                    person.staff_profile.schedule_code,
                    next_shift_at,
                    break_start=person.staff_profile.break_start_seconds,
                    break_end=person.staff_profile.break_end_seconds,
                )
            else:
                durations = (activity_duration_seconds(activity_name, person, simulation_time, run_seed),)
                next_shift_at = None
                next_shift_end_at = None
                next_break_start_at = None
                next_break_end_at = None
            for exact_duration in durations:
                projected_end = simulation_time + exact_duration
                sleep_context = ""
                option_id = (f"continue:{interruption.activity_id}" if continuing else
                             f"{activity_name.value}:{target or location['id']}")
                option_label = label
                if staff_sleep:
                    overlap = _scheduled_work_overlap_seconds(
                        simulation_time, projected_end, next_shift_at, next_shift_end_at,
                        next_break_start_at, next_break_end_at,
                    )
                    option_id = f"{option_id}:duration:{exact_duration}"
                    option_label = f"Sleep for {exact_duration // 3_600} hours ({setting_definition.meaning})"
                    sleep_context = (
                        f"; you are off shift; your next scheduled shift runs from simulated second "
                        f"{next_shift_at} to {next_shift_end_at}; the scheduled break is from simulated second "
                        f"{next_break_start_at} to {next_break_end_at}; this sleep ends at simulated second "
                        f"{projected_end}; scheduled-work overlap excluding the break is {overlap} seconds"
                    )
                elif activity_name == ActivityName.SLEEP:
                    sleep_context = (
                        f"; sleep duration is {exact_duration // 3600} hours, sampled from the defined "
                        f"{definition.duration_min_seconds // 3600}- to "
                        f"{definition.duration_max_seconds // 3600}-hour range"
                    )
                options.append(DecisionOption(
                    id=option_id,
                    kind=option_kind,
                    target_location_id=target,
                    service_window=service_window,
                    service_location_code=service_location_code,
                    activity_code=activity_name.value,
                    interrupts_activity=interrupts_activity,
                    intention_code=intention_name,
                    setting=setting,
                    reason=(f"{pressure_name.value} pressure is {pressure:.2f}, meeting threshold {threshold:.2f}; "
                            f"{activity_name.value} is offered in the {setting} setting at {location['name']}, "
                            f"which this person knows and can reach and access; it pursues "
                            f"{intention.label.lower()}"
                            + meal_reason
                            + interruption_reason
                            + sleep_context),
                    label=option_label,
                    estimated_duration_seconds=exact_duration,
                ))
    if (person.role == "guest" and notice_read_reason is not None
            and notice_read_posted_event_sequence is not None
            and (interruption is None or current_activity_interruptible)):
        board = next((location for location in locations if location["id"] == "reception"), None)
        if (board is not None and board["id"] in reachable_location_codes
                and board["id"] in person.known_location_codes
                and "guest" in board.get("access_roles", ["guest", "staff"])):
            reason_code = NoticeReadReasonName(notice_read_reason)
            labels = {
                NoticeReadReasonName.BREAKFAST_STATUS_UNCERTAIN: (
                    "You are hungry and do not know whether breakfast service is operating."
                ),
                NoticeReadReasonName.SERVICE_CAUSE_OR_REOPENING_UNCERTAIN: (
                    "You experienced unavailable meal service and do not know its cause or when it may resume."
                ),
            }
            options.append(NoticeReadOption(
                id=(f"notice-read:{person.id}:{simulation_time}:"
                    f"{notice_read_posted_event_sequence}"), kind="notice_read",
                board_id="reception-information-board", target_location_id="reception",
                posted_event_sequence=notice_read_posted_event_sequence,
                reason_code=reason_code,
                interrupts_activity=interruption if interruption is not None else None,
                reason=labels[reason_code], label="Check the reception information board",
            ))
    if (person.role in {"guest", "staff"} and person.location_id == "corridor-f0"
            and restaurant_sign_event_sequence is not None and current_activity is None
            and not restaurant_sign_already_read):
        options.append(RestaurantEntranceSignReadOption(
            id=f"restaurant-sign-read:{person.id}:{simulation_time}:{restaurant_sign_event_sequence}",
            kind="restaurant_entrance_sign_read",
            sign_event_sequence=restaurant_sign_event_sequence,
            reason="You are at the restaurant entrance and can choose to read its posted sign.",
            label="Read the restaurant entrance sign",
        ))
    staff_board = next((location for location in locations if location["id"] == "staff-room"), None)
    if (person.role == "staff" and staff_notice_check_available and staff_board is not None
            and "staff-room" in reachable_location_codes and person.location_id != "staff-room"
            and "staff" in staff_board.get("access_roles", ["guest", "staff"])
            and (person.activity_id is None or current_activity_interruptible)
            and not person.is_asleep):
        options.append(StaffNoticeCheckOption(
            id=f"staff-notice-check:{person.id}:{simulation_time}",
            kind="staff_notice_check", target_location_id="staff-room",
            interrupts_activity=interruption,
            reason="A staff notice is available at the staffroom board, which you can check in person.",
        ))
    task_options = []
    room_cleaning_candidates = []
    if person.role == "staff" and person.staff_profile is not None:
        locations_by_code = {location["id"]: location for location in locations}
        owns_paused_task = any(
            task["status"] == StaffWorkStatusName.PAUSED.value
            and task.get("owner_person_id") == person.id
            for task in staff_tasks or []
        )
        for task in sorted(staff_tasks or [], key=lambda item: item["code"]):
            task_code = StaffWorkName(task["template_code"])
            definition = STAFF_WORK_DEFINITIONS[task_code]
            if person.staff_profile.job_code not in definition.eligible_jobs:
                continue
            target = locations_by_code.get(task["target_location_id"])
            if (target is None or task["target_location_id"] not in reachable_location_codes
                    or task["target_location_id"] not in person.known_location_codes
                    or person.role not in target.get("access_roles", ["guest", "staff"])):
                continue
            status = StaffWorkStatusName(task["status"])
            owner_id = task.get("owner_person_id")
            actions = []
            task_service_seconds = task.get("service_seconds", definition.duration_seconds)
            task_travel_seconds = task.get("travel_seconds", 0)
            reception_deadline = task.get("reception_deadline_at")
            if (reception_deadline is not None
                    and simulation_time + task_travel_seconds >= reception_deadline):
                continue
            duty_state = person.staff_profile.duty_state
            task_fits_shift = (
                duty_state == StaffDutyStateName.ON_SHIFT
                and person.staff_profile.schedule_code is not None
                and (staff_work_fits_shift_and_break if task_code == StaffWorkName.RECEPTION_SERVICE
                     else staff_work_fits_shift)(
                         person.staff_profile.schedule_code, simulation_time,
                         task_travel_seconds, task_service_seconds)
            )
            can_volunteer = (
                duty_state == StaffDutyStateName.OFF_SHIFT
                and definition.allow_off_shift_volunteer
                and task.get("expires_at", simulation_time) > simulation_time
            )
            can_fit_shift = task_fits_shift or can_volunteer
            can_interrupt = interruption is None or current_activity_interruptible
            if (status == StaffWorkStatusName.AVAILABLE and owner_id is None and not owns_paused_task
                    and can_fit_shift and can_interrupt):
                actions = [StaffWorkActionName.ACCEPT]
            elif status == StaffWorkStatusName.PAUSED and owner_id == person.id:
                actions = ([StaffWorkActionName.RESUME] if can_fit_shift else [])
                actions.append(StaffWorkActionName.RELEASE)
                if not options:
                    actions.append(StaffWorkActionName.DEFER)
            elif (status == StaffWorkStatusName.OFFERED
                  and task.get("offered_to_person_id") == person.id
                  and task.get("offer_expires_at") is not None
                  and task["offer_expires_at"] > 0):
                actions = ([StaffTaskOfferActionName.DECLINE] if owns_paused_task or not can_fit_shift
                           or interruption is not None else
                           [StaffTaskOfferActionName.ACCEPT, StaffTaskOfferActionName.DECLINE])
            task_actions = [
                (action, intent)
                for action in actions
                for intent in (tuple(NOTICE_INTENT_LABELS)
                               if task_code == StaffWorkName.GUEST_NOTICE_POSTING
                               and action == StaffWorkActionName.ACCEPT else (None,))
            ]
            if (task_code == StaffWorkName.GUEST_ROOM_CLEANING
                    and status == StaffWorkStatusName.AVAILABLE and owner_id is None
                    and actions == [StaffWorkActionName.ACCEPT]):
                room_cleaning_candidates.append((task, task_travel_seconds + task_service_seconds))
                continue
            for action, communication_intent in task_actions:
                if isinstance(action, StaffTaskOfferActionName):
                    target_location_name = task["target_location_name"]
                    commitment = (
                        StaffWorkCommitmentName.VOLUNTARY if action == StaffTaskOfferActionName.ACCEPT
                        and can_volunteer else
                        StaffWorkCommitmentName.SHIFT_DUTY if action == StaffTaskOfferActionName.ACCEPT
                        else None
                    )
                    commitment_reason = (
                        " This is voluntary off-shift help and does not count toward scheduled coverage."
                        if commitment == StaffWorkCommitmentName.VOLUNTARY else ""
                    )
                    action_label = (
                        "Accept voluntary help" if commitment == StaffWorkCommitmentName.VOLUNTARY
                        else action.value.title()
                    )
                    task_options.append(StaffTaskOfferOption(
                        id=f"task-offer:{task['code']}:{action.value}", kind="staff_task_offer",
                        action=action, task_id=task["code"], task_code=task_code,
                        task_status=status, commitment=commitment,
                        owner_person_id=None, target_person_id=person.id,
                        target_location_id=task["target_location_id"],
                        target_location_name=target_location_name,
                        offered_by_person_id=task.get("offered_by_person_id"),
                        offer_expires_at=task.get("offer_expires_at"),
                        reason=(f"Your direct supervisor offered this {definition.meaning} task at "
                                f"{target_location_name}; the offer expires at simulated second "
                                f"{task['offer_expires_at']}.{commitment_reason}"),
                        label=f"{action_label}: {definition.meaning} at {target_location_name}",
                        estimated_duration_seconds=task_travel_seconds + task_service_seconds,
                    ))
                    continue
                duty_reason = (
                    " You are on shift and this suitable work is currently due, so it takes priority over leisure."
                    if active_role_work_obligation and action == StaffWorkActionName.ACCEPT else ""
                )
                meal_demand = task.get("meal_demand")
                demand_reason = (
                    f" There are {meal_demand['pending_orders']} unassigned meal orders and "
                    f"{meal_demand['orders_in_preparation']} already in preparation; this cook has "
                    f"{meal_demand['free_slots']} of {meal_demand['slot_capacity']} slots free. "
                    f"Each order takes {meal_demand['preparation_seconds']} simulated seconds, and the oldest "
                    f"unassigned order has waited {meal_demand['oldest_wait_seconds']} seconds."
                    if meal_demand else ""
                )
                intent_suffix = f":{communication_intent.value}" if communication_intent else ""
                intent_text = (f" Selected claims: {', '.join(
                    claim.value for claim in NOTICE_CLAIM_BUNDLES[communication_intent])}."
                    if communication_intent else "")
                base_label = {StaffWorkActionName.ACCEPT: (
                                  f"Volunteer: {definition.meaning}" if can_volunteer
                                  else f"Accept: {definition.meaning}"),
                              StaffWorkActionName.RESUME: f"Resume: {definition.meaning}",
                              StaffWorkActionName.RELEASE: f"Release: {definition.meaning}",
                              StaffWorkActionName.DEFER: f"Defer: {definition.meaning}"}[action]
                if communication_intent is not None:
                    base_label += f" ({NOTICE_INTENT_LABELS[communication_intent]})"
                task_options.append(StaffWorkOption(
                    id=f"task:{task['code']}:{action.value}{intent_suffix}", kind="task", action=action,
                    task_id=task["code"], task_code=task_code, task_status=status,
                    communication_intent=communication_intent,
                    owner_person_id=owner_id,
                    commitment=(StaffWorkCommitmentName.SHIFT_DUTY
                                if action == StaffWorkActionName.ACCEPT
                                and duty_state == StaffDutyStateName.ON_SHIFT else
                                StaffWorkCommitmentName.VOLUNTARY
                                if action == StaffWorkActionName.ACCEPT and can_volunteer else None),
                    meal_demand=meal_demand,
                    remaining_shift_seconds=(person.staff_profile.remaining_shift_seconds
                                             if person.staff_profile.duty_state == StaffDutyStateName.ON_SHIFT
                                             else None),
                    interrupts_activity=(interruption if action == StaffWorkActionName.ACCEPT
                                         and interruption is not None else None),
                    reason=(f"{definition.meaning} This task is {status.value}, targets the "
                            f"{task['target_location_id']}, and is eligible for the {task_code.value} job group."
                            + demand_reason
                            + (" Accepting is voluntary and does not count toward scheduled coverage."
                               if action == StaffWorkActionName.ACCEPT and can_volunteer else "")
                            + duty_reason
                            + intent_text
                            + (f" Accepting it interrupts your current {interruption.activity_code.value} "
                               f"activity and preserves {interruption.remaining_seconds} seconds remaining."
                               if action == StaffWorkActionName.ACCEPT and interruption is not None else "")),
                    label=base_label,
                    estimated_duration_seconds=task_travel_seconds + task_service_seconds,
                ))
        if room_cleaning_candidates:
            candidate_ids = sorted(task["code"] for task, _ in room_cleaning_candidates)
            definition = STAFF_WORK_DEFINITIONS[StaffWorkName.GUEST_ROOM_CLEANING]
            on_shift = person.staff_profile.duty_state == StaffDutyStateName.ON_SHIFT
            can_volunteer = (person.staff_profile.duty_state == StaffDutyStateName.OFF_SHIFT
                             and definition.allow_off_shift_volunteer)
            commitment = (StaffWorkCommitmentName.SHIFT_DUTY if on_shift else
                          StaffWorkCommitmentName.VOLUNTARY if can_volunteer else None)
            if commitment is not None:
                task_options.append(StaffWorkOption(
                    id=f"task-category:{StaffWorkName.GUEST_ROOM_CLEANING.value}:accept",
                    kind="task", action=StaffWorkActionName.ACCEPT, task_id=None,
                    candidate_task_ids=candidate_ids,
                    task_code=StaffWorkName.GUEST_ROOM_CLEANING,
                    task_status=StaffWorkStatusName.AVAILABLE, owner_person_id=None,
                    commitment=commitment,
                    remaining_shift_seconds=(person.staff_profile.remaining_shift_seconds
                                             if on_shift else None),
                    interrupts_activity=(interruption if interruption is not None else None),
                    reason=(f"{len(candidate_ids)} room-cleaning tasks are due, reachable and eligible for "
                            "your housekeeping role. The engine will assign a concrete room after acceptance."
                            + (" Accepting is voluntary and does not count toward scheduled coverage."
                               if can_volunteer else "")
                            + (f" Accepting interrupts your current {interruption.activity_code.value} activity "
                               f"and preserves {interruption.remaining_seconds} seconds remaining."
                               if interruption is not None else "")),
                    label=("Volunteer: clean an eligible guest room" if can_volunteer
                           else "Accept: clean an eligible guest room"),
                    estimated_duration_seconds=max(seconds for _, seconds in room_cleaning_candidates),
                ))
        reports = sorted(direct_reports or [], key=lambda item: _value(item, "id"))
        category_offer_candidates = {}
        for task in sorted(staff_tasks or [], key=lambda item: item["code"]):
            if (task["status"] != StaffWorkStatusName.AVAILABLE.value
                    or task.get("owner_person_id") is not None):
                continue
            task_code = StaffWorkName(task["template_code"])
            definition = STAFF_WORK_DEFINITIONS[task_code]
            if person.staff_profile.duty_state == StaffDutyStateName.OFF_SHIFT:
                continue
            for report in reports:
                report_id = _value(report, "id")
                report_job = StaffJobName(_value(report, "job_code"))
                if (report_job not in definition.eligible_jobs or report_id == person.id
                        or ("eligible_task_codes" in report
                            and task["code"] not in report["eligible_task_codes"])):
                    continue
                if task_code == StaffWorkName.GUEST_ROOM_CLEANING:
                    if report.get("has_open_task", False):
                        continue
                    category_offer_candidates.setdefault((report_id, task_code), []).append(task)
                    continue
                target_location_name = task["target_location_name"]
                task_options.append(StaffTaskOfferOption(
                    id=f"task-offer:{task['code']}:offer:{report_id}", kind="staff_task_offer",
                    action=StaffTaskOfferActionName.OFFER, task_id=task["code"], task_code=task_code,
                    task_status=StaffWorkStatusName.AVAILABLE, owner_person_id=None,
                    target_person_id=report_id,
                    target_location_id=task["target_location_id"],
                    target_location_name=target_location_name,
                    reason=(f"{definition.meaning} This task is available at {target_location_name} and "
                            f"{_value(report, 'name')} is a direct report whose job is eligible for this work."),
                    label=f"Offer {definition.meaning} at {target_location_name} to {_value(report, 'name')}",
                    estimated_duration_seconds=report.get("report_estimates", {}).get(
                        task["code"], definition.duration_seconds),
                ))
        for (report_id, task_code), candidates in sorted(
                category_offer_candidates.items(), key=lambda item: (item[0][0], item[0][1].value)):
            report = next(item for item in reports if _value(item, "id") == report_id)
            candidate_ids = sorted(task["code"] for task in candidates)
            definition = STAFF_WORK_DEFINITIONS[task_code]
            estimates = report.get("report_estimates", {})
            task_options.append(StaffTaskOfferOption(
                id=f"task-category-offer:{task_code.value}:{report_id}", kind="staff_task_offer",
                action=StaffTaskOfferActionName.OFFER, task_id=None, candidate_task_ids=candidate_ids,
                task_code=task_code, task_status=StaffWorkStatusName.AVAILABLE,
                owner_person_id=None, target_person_id=report_id,
                reason=(f"{_value(report, 'name')} is your direct report and is eligible for "
                        f"{len(candidate_ids)} room-cleaning tasks. The housekeeper will receive a concrete "
                        "room only after accepting."),
                label=f"Offer room-cleaning work to {_value(report, 'name')}",
                estimated_duration_seconds=max(
                    (estimates.get(task_id, definition.duration_seconds) for task_id in candidate_ids),
                    default=definition.duration_seconds,
                ),
            ))
        for offer in sorted(staff_work_offers or [], key=lambda item: _value(item, "code")):
            if (_value(offer, "status") != StaffWorkOfferStatusName.PENDING.value
                    or _value(offer, "offered_to_person_id") != person.id
                    or _value(offer, "expires_at") <= simulation_time):
                continue
            task_code = StaffWorkName(_value(offer, "template_code"))
            definition = STAFF_WORK_DEFINITIONS[task_code]
            duty_state = person.staff_profile.duty_state
            commitment = (StaffWorkCommitmentName.SHIFT_DUTY
                          if duty_state == StaffDutyStateName.ON_SHIFT else
                          StaffWorkCommitmentName.VOLUNTARY
                          if duty_state == StaffDutyStateName.OFF_SHIFT
                          and definition.allow_off_shift_volunteer else None)
            can_interrupt = interruption is None or current_activity_interruptible
            already_owns_task = any(task.get("owner_person_id") == person.id
                                    for task in staff_tasks or [])
            actions = ([StaffTaskOfferActionName.ACCEPT, StaffTaskOfferActionName.DECLINE]
                       if commitment is not None and can_interrupt and not already_owns_task else
                       [StaffTaskOfferActionName.DECLINE])
            for action in actions:
                task_options.append(StaffTaskOfferOption(
                    id=f"work-offer:{_value(offer, 'code')}:{action.value}",
                    kind="staff_task_offer", action=action, task_id=None,
                    offer_id=_value(offer, "code"), task_code=task_code,
                    task_status=StaffWorkStatusName.OFFERED, owner_person_id=None,
                    target_person_id=person.id, offered_by_person_id=_value(offer, "offered_by_person_id"),
                    offer_expires_at=_value(offer, "expires_at"), commitment=(commitment
                                                                                if action == StaffTaskOfferActionName.ACCEPT
                                                                                else None),
                    reason=(f"Your direct supervisor offered room-cleaning work until simulated second "
                            f"{_value(offer, 'expires_at')}. The engine will choose an eligible room only "
                            "after you accept."),
                    label=("Accept room-cleaning offer" if action == StaffTaskOfferActionName.ACCEPT
                           else "Decline room-cleaning offer"),
                    estimated_duration_seconds=definition.duration_seconds,
                ))
    options.extend(task_options)
    if person.role == "guest":
        for visit in sorted(room_visit_requests or [], key=lambda item: item["request_id"]):
            purpose = StaffWorkName(visit["purpose"])
            purpose_text = STAFF_WORK_DEFINITIONS[purpose].meaning
            reason = ("Hotel housekeeping requests permission to enter this room. "
                      f"Stated purpose: {purpose_text}")
            for action, label in (
                (RoomVisitResponseActionName.ALLOW, "Allow the housekeeping visit"),
                (RoomVisitResponseActionName.REFUSE, "Refuse the housekeeping visit"),
                (RoomVisitResponseActionName.IGNORE, "Ignore the knock"),
            ):
                options.append(RoomVisitResponseOption(
                    id=f"room-visit:{visit['request_id']}:{action.value}",
                    kind="room_visit_response", request_id=visit["request_id"], action=action,
                    reason=reason, label=label, estimated_duration_seconds=0,
                ))
    if (person.role == "staff" and person.staff_profile
            and person.staff_profile.job_code == StaffJobName.HOUSEKEEPER):
        for visit in sorted(room_visit_access or [], key=lambda item: item["request_id"]):
            reason = ("The response window ended without permission to enter. "
                      "This does not say whether an occupant responded. "
                      "Room occupancy is still unknown until the housekeeper uses the work key.")
            for action, label in (
                (RoomVisitAccessActionName.USE_KEY, "Use the work key"),
                (RoomVisitAccessActionName.LEAVE, "Leave this room for now"),
            ):
                options.append(RoomVisitAccessOption(
                    id=f"room-visit:{visit['request_id']}:{action.value}",
                    kind="room_visit_access", request_id=visit["request_id"], action=action,
                    reason=reason, label=label, estimated_duration_seconds=0,
                ))
    if party_meal_proposal is not None and person.role == "guest":
        proposal = PartyMealProposalContext.model_validate(party_meal_proposal)
        options.append(PartyMealProposalOption(
            id=f"party-meal:propose:{proposal.service_window.value}:{proposal.opening_at}",
            kind="party_meal", action=PartyMealActionName.PROPOSE,
            service_window=proposal.service_window, opening_at=proposal.opening_at,
            invitee_ids=proposal.invitee_ids, roster_evidence_id=proposal.roster_evidence_id,
            schedule_evidence_id=proposal.schedule_evidence_id,
            reason=(f"You intend to coordinate a meal for {proposal.service_window.value}; "
                    "each invited person will decide privately, and acceptance will not choose their meal."),
            label=f"Invite your party to plan {proposal.service_window.value}",
            estimated_duration_seconds=0,
        ))
    if person.role == "guest":
        for invitation in party_meal_invitations or []:
            invitation_status = PartyMealInvitationStatusName(invitation["status"])
            response_actions = (
                ((PartyMealActionName.ACCEPT, "Accept the meal invitation"),
                 (PartyMealActionName.DECLINE, "Decline the meal invitation"))
                if invitation_status == PartyMealInvitationStatusName.PENDING else
                ((PartyMealActionName.WITHDRAW, "Withdraw from the meal plan"),)
                if invitation_status == PartyMealInvitationStatusName.ACCEPTED else ()
            )
            options.extend(PartyMealResponseOption(
                id=f"party-meal:invitation:{invitation['invitation_id']}:{action.value}",
                kind="party_meal", action=action, invitation_id=invitation["invitation_id"],
                reason=(f"{invitation['initiator_name']} invited you to plan {invitation['service_window']}. "
                        "This records company and timing only; your meal remains your choice."),
                label=label, estimated_duration_seconds=0,
            ) for action, label in response_actions)
        for plan in cancellable_party_meal_plans or []:
            options.append(PartyMealCancellationOption(
                id=f"party-meal:cancel:{plan['plan_id']}", kind="party_meal",
                action=PartyMealActionName.CANCEL, plan_id=plan["plan_id"],
                reason="Cancel your pending shared-meal plan before its service window opens.",
                label=f"Cancel your {plan['service_window']} meal plan",
                estimated_duration_seconds=0,
            ))
    if reception_service_wait is not None:
        if any(isinstance(option, ReceptionServiceWaitOption) for option in options):
            return [option for option in options if isinstance(option, ReceptionServiceWaitOption)]
    if include_pressure_deferral and len(options) == 1 and isinstance(options[0], DecisionOption):
        activity_option = options[0]
        activity = ACTIVITY_DEFINITIONS[ActivityName(activity_option.activity_code)]
        pressure = activity.pressure
        prior_deferral = person.pressure_deferrals.get(pressure, PressureDeferralState())
        review_interval = pressure_deferral_review_interval(prior_deferral.repeat_count)
        review_at = simulation_time + review_interval
        pressure_value = person.needs[pressure.value]
        options.append(PressureDeferralOption(
            id=f"pressure-deferral:{pressure.value}", kind="pressure_deferral",
            pressure=pressure, review_at=review_at, review_interval_seconds=review_interval,
            reason=(f"{pressure.value} pressure is {pressure_value:.2f}; meeting the offer threshold makes "
                    f"{activity_option.activity_code} available, but does not require it. You can keep your "
                    f"current activity and location and reconsider at simulated second {review_at}."),
            label=f"Defer {pressure.value} and reconsider in {review_interval // 60} minutes",
            estimated_duration_seconds=0,
        ))
    return options


def build_packet(request_id, simulation_time, person, locations, evidence, *,
                 reachable_location_codes, current_evidence=None, staff_tasks=None,
                 direct_reports=None, staff_work_offers=None, room_visit_requests=None,
                 room_visit_access=None,
                 current_activity=None, meal_seat_wait=None, notice_read_reason=None,
                 reception_inquiry_need=None, reception_service_wait=None, staff_room_offer=None, run_seed=0,
                 staff_room_coallocation=None, staff_room_coallocation_outcomes=None,
                 staff_room_coallocation_enabled=False,
                 staff_room_time_sharing_enabled=False, staff_room_time_sharing=None,
                 notice_interpretations=None,
                 notice_observations=None,
                 notice_distribution_report_sequence=None,
                 notice_read_posted_event_sequence=None,
                 restaurant_sign_event_sequence=None,
                 restaurant_sign_already_read=False,
                 staff_notice_check_available=False,
                 water_source_contexts=None,
                 party_meal_proposal=None, party_meal_invitations=None,
                 cancellable_party_meal_plans=None,
                 meal_slot_capacity=DEFAULT_MEAL_SLOT_CAPACITY,
                  meal_preparation_seconds=DEFAULT_MEAL_PREPARATION_SECONDS,
                  meal_windows=None, staff_break_windows=None,
                  pre_service_meal_wait_lead_seconds=0, route_duration_estimates=None,
                  decision_phase_enabled=False,
                 predecessor_boundary_sequence=None, candidate_context=None, domain_catalog=None,
                 composition=None):
    options = build_options(person, locations, reachable_location_codes=reachable_location_codes,
                            simulation_time=simulation_time,
                            staff_tasks=staff_tasks, direct_reports=direct_reports,
                            staff_work_offers=staff_work_offers,
                            room_visit_requests=room_visit_requests,
                            room_visit_access=room_visit_access, current_activity=current_activity,
                            meal_seat_wait=meal_seat_wait, notice_read_reason=notice_read_reason,
                            pre_service_meal_wait_lead_seconds=(
                                pre_service_meal_wait_lead_seconds if decision_phase_enabled else 0),
                            route_duration_estimates=route_duration_estimates,
                            notice_distribution_report_sequence=notice_distribution_report_sequence,
                            notice_read_posted_event_sequence=notice_read_posted_event_sequence,
                            restaurant_sign_event_sequence=restaurant_sign_event_sequence,
                            restaurant_sign_already_read=restaurant_sign_already_read,
                            staff_notice_check_available=staff_notice_check_available,
                            reception_inquiry_need=reception_inquiry_need,
                            reception_service_wait=reception_service_wait,
                            staff_room_offer=staff_room_offer,
                            staff_room_coallocation=staff_room_coallocation,
                            staff_room_coallocation_outcomes=staff_room_coallocation_outcomes,
                            staff_room_coallocation_enabled=staff_room_coallocation_enabled,
                            staff_room_time_sharing_enabled=staff_room_time_sharing_enabled,
                            staff_room_time_sharing=staff_room_time_sharing,
                             meal_windows=meal_windows,
                             staff_break_windows=staff_break_windows,
                            staff_accommodation_policy_known=any(
                                item.predicate == EvidencePredicate.STAFF_ACCOMMODATION_POLICY.value
                                and item.subject_id == "hotel" for item in evidence
                            ),
                            party_meal_proposal=party_meal_proposal,
                            party_meal_invitations=party_meal_invitations,
                            cancellable_party_meal_plans=cancellable_party_meal_plans,
                            run_seed=run_seed)
    if not options and not decision_phase_enabled:
        raise ValueError("a person without an eligible opportunity has no decision packet")
    catalog = domain_catalog or DOMAIN_CATALOG
    envelope = None
    if decision_phase_enabled:
        if candidate_context is None:
            candidate_context = CandidateContext(
                run_id="unpersisted", owner_id=person.id, simulation_time=simulation_time,
                base_revision=0, owner_state=person, visible_locations=tuple(locations),
                reachable_location_codes=frozenset(reachable_location_codes),
                owner_evidence=tuple(evidence),
                water_source_contexts=tuple(water_source_contexts or ()),
                values={"current_activity": current_activity},
            )
        composition = composition or catalog.derive(
            candidate_context, compatibility_options=options,
            active_intention=(person.intention.value if person.intention in catalog.intentions
                              else None),
        )
        if composition.phase == "intention":
            options = [IntentionChoiceOption(
                id=f"intention:{candidate.code}", kind="intention",
                intention_code=IntentionName(candidate.code), label=candidate.label,
                reason=(f"This outcome has {len(candidate.action_ids)} currently feasible action path(s). "
                        "Choose the goal first; its concrete actions will be offered in a fresh decision."),
                feasible_action_ids=list(candidate.action_ids),
            ) for candidate in composition.intentions]
            phase = DecisionPhaseName.INTENTION
        else:
            options = [candidate.payload for candidate in composition.actions]
            if not options:
                raise ValueError("active intention has no currently feasible action candidates")
            phase = DecisionPhaseName.ACTION
        envelope = DecisionEnvelope(
            phase=phase, active_intention=composition.active_intention,
            predecessor_boundary_sequence=predecessor_boundary_sequence,
            candidate_ids=[option.id for option in options],
            candidate_intentions={
                candidate.payload.id: candidate.intention_code
                for candidate in composition.actions
            } if phase == DecisionPhaseName.ACTION else {},
        )
    offered_reception_inquiry = any(isinstance(option, ReceptionInquiryOption) for option in options)
    offered_reception_wait = any(isinstance(option, ReceptionServiceWaitOption) for option in options)
    offered_report_ids = {
        option.target_person_id for option in options
        if isinstance(option, StaffTaskOfferOption) and option.action == StaffTaskOfferActionName.OFFER
    }
    offered_reports = [{"id": _value(report, "id"), "name": _value(report, "name"),
                        "job_code": _value(report, "job_code")} for report in (direct_reports or [])
                       if _value(report, "id") in offered_report_ids]
    phase_intentions = {option.intention_code for option in options
                        if hasattr(option, "intention_code")}
    if envelope is not None and envelope.active_intention is not None:
        phase_intentions.add(IntentionName(envelope.active_intention))
    packet = DecisionPacket(
        request_id=request_id,
        contract_id=CONTRACT_ID,
        # Validate the complete legacy action projection before composing the
        # versioned phase envelope and its owner-visible candidate set.
        contract_version=CONTRACT_VERSION if decision_phase_enabled else PREVIOUS_CONTRACT_VERSION,
        simulation_time=simulation_time,
        terms=CODEX,
        person=person,
        active_activity=(ActivityInterruptionContext.model_validate(current_activity)
                         if current_activity is not None else None),
        meal_seat_wait=(MealSeatWaitContext.model_validate(meal_seat_wait)
                        if meal_seat_wait is not None and (
                            not decision_phase_enabled
                            or any(isinstance(option, MealSeatWaitOption) for option in options)
                        ) else None),
        reception_inquiry_need=(ReceptionInquiryNeedContext.model_validate(reception_inquiry_need)
                                if offered_reception_inquiry else None),
        reception_service_wait=(ReceptionServiceWaitContext.model_validate(reception_service_wait)
                                if offered_reception_wait else None),
        staff_room_offer=(StaffRoomOfferContext.model_validate(staff_room_offer)
                          if any(isinstance(option, StaffRoomOfferOption) for option in options)
                          else None),
        staff_room_coallocation=staff_room_coallocation,
        staff_room_coallocation_outcomes=staff_room_coallocation_outcomes or [],
        staff_room_time_sharing=[StaffRoomTimeSharingContext.model_validate(item)
                                 for item in (staff_room_time_sharing or [])
                                 if item.get("owner_id") == person.id
                                 and any(isinstance(option, StaffRoomTimeSharingOption)
                                         and option.request_id == item.get("request_id")
                                         for option in options)],
        party_meal_invitations=party_meal_invitations or [],
        pressure_definitions=PRESSURE_DEFINITIONS,
        pressure_deferral_policy=PRESSURE_DEFERRAL_POLICY,
        meal_service_windows=meal_service_windows_for(person, meal_windows, staff_break_windows),
        trait_definitions=TRAIT_DEFINITIONS,
        meal_slot_capacity=meal_slot_capacity,
        meal_preparation_seconds=meal_preparation_seconds,
        pre_service_meal_wait_lead_seconds=pre_service_meal_wait_lead_seconds,
        condition_definitions=CONDITION_DEFINITIONS,
        intention_definitions={code: INTENTION_DEFINITIONS[code] for code in phase_intentions},
        activity_definitions={
            activity: ACTIVITY_DEFINITIONS[activity]
            for activity in ({ActivityName(option.activity_code) for option in options
                              if isinstance(option, DecisionOption)}
                             | ({ActivityInterruptionContext.model_validate(current_activity).activity_code}
                                if current_activity is not None else set()))
        },
        setting_definitions={SettingName(option.setting): SETTING_DEFINITIONS[SettingName(option.setting)]
                             for option in options if isinstance(option, DecisionOption)},
        staff_work_definitions={option.task_code: STAFF_WORK_DEFINITIONS[option.task_code]
                                for option in options if isinstance(option, (StaffWorkOption,
                                                                            StaffTaskOfferOption))},
        direct_reports=offered_reports,
        room_visit_requests=room_visit_requests or [],
        room_visit_access=room_visit_access or [],
        known_evidence=project_knowledge(person.id, evidence, as_of=simulation_time),
        known_understanding=project_understanding(
            person.id, evidence if current_evidence is None else current_evidence, as_of=simulation_time),
        notice_interpretations=(
            NoticeInterpretationProjection.model_validate(notice_interpretations or {})
            if person.role == "guest" else NoticeInterpretationProjection()
        ),
        notice_observations=NoticeObservationProjection.model_validate(notice_observations or {}),
        known_notice_board_locations=(
            [NoticeBoardLocationFact(board_id="staffroom-information-board", location_code="staff-room")]
            if person.role == "staff" else []
        ),
        options=options,
        decision_envelope=envelope,
    )
    if not decision_phase_enabled:
        return packet
    return packet

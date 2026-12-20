"""Owner-scoped source context for party-meal proposal choices."""

from world.codex import MealWindowName
from world.knowledge import EvidencePredicate, EvidenceSubjectKind
from world.models import Evidence, PartyMealPlan, Person
from world.run_schedule import run_schedule_for
from world.scenario_contract import SECONDS_PER_DAY


def party_meal_proposal_context(run, person, *, evidence_by_owner=None,
                                member_codes_by_party=None, existing_plan_keys=None):
    """Return only a next-window proposal supported by this owner's check-in evidence."""
    if (person.role != Person.Role.GUEST or not person.party_code
            or person.intention != "obtain_food"):
        return None
    if evidence_by_owner is None:
        records = Evidence.objects.filter(
            run=run, owner=person, subject_kind=EvidenceSubjectKind.WORLD.value,
            predicate__in=(EvidencePredicate.PARTY_ROSTER.value,
                           EvidencePredicate.MEAL_SERVICE_SCHEDULE.value),
            learned_at__lte=run.simulation_time,
        ).order_by("-learned_at", "-id")
        evidence = {}
        for record in records:
            key = (record.predicate, record.subject_code)
            evidence.setdefault(key, record)
    else:
        evidence = evidence_by_owner.get(person.pk, {})
    roster = evidence.get((EvidencePredicate.PARTY_ROSTER.value, person.party_code))
    schedule = evidence.get((EvidencePredicate.MEAL_SERVICE_SCHEDULE.value, "hotel"))
    if (roster is None or schedule is None
            or roster.source != "hotel_checkin_information"
            or schedule.source != "hotel_checkin_information"):
        return None
    member_codes = roster.value.get("member_codes") if isinstance(roster.value, dict) else None
    if (not isinstance(member_codes, list) or len(member_codes) not in (2, 3)
            or len(set(member_codes)) != len(member_codes) or person.code not in member_codes):
        return None
    if member_codes_by_party is None:
        actual_members = list(run.people.filter(
            role=Person.Role.GUEST, party_code=person.party_code, code__in=member_codes,
        ).order_by("code").values_list("code", flat=True))
    else:
        actual_members = [code for code in member_codes_by_party.get(person.party_code, [])
                          if code in member_codes]
    if sorted(member_codes) != actual_members:
        return None
    day_start = run.simulation_time - run.simulation_time % SECONDS_PER_DAY
    windows = []
    schedule_value = schedule.value if isinstance(schedule.value, dict) else {}
    resolved_schedule = run_schedule_for(run)
    for window_name, interval in resolved_schedule.meal_windows.items():
        if window_name == MealWindowName.STAFF_BREAK:
            continue
        published = schedule_value.get(window_name.value)
        if (not isinstance(published, dict)
                or published.get("opens_at_seconds") != interval.start_seconds
                or published.get("closes_at_seconds") != interval.end_seconds):
            continue
        opening_at = day_start + interval.start_seconds
        if opening_at <= run.simulation_time:
            opening_at += SECONDS_PER_DAY
        windows.append((opening_at, window_name))
    if not windows:
        return None
    opening_at, window_name = min(windows)
    plan_key = (person.party_code, window_name.value, opening_at)
    if (plan_key in existing_plan_keys if existing_plan_keys is not None else
            PartyMealPlan.objects.filter(
                run=run, party_code=person.party_code, service_window=window_name.value,
                opening_at=opening_at,
            ).exists()):
        return None
    return {"service_window": window_name, "opening_at": opening_at,
            "invitee_ids": [code for code in sorted(member_codes) if code != person.code],
            "roster_evidence_id": roster.pk, "schedule_evidence_id": schedule.pk}

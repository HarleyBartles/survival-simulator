"""Pure D1 option construction for reception inquiries and service waits."""

from collections.abc import Mapping, Set
from dataclasses import dataclass
from typing import Any

from world.codex import (
    ActivityInterruptionContext,
    PersonState,
    ReceptionInquiryNeedContext,
    ReceptionInquiryOption,
    ReceptionQuestionName,
    ReceptionServiceWaitContext,
    ReceptionServiceWaitOption,
    ReceptionServiceWaitActionName,
    ReceptionInquiryStatusName,
)


ReceptionDecisionOption = ReceptionInquiryOption | ReceptionServiceWaitOption


@dataclass(frozen=True)
class ReceptionDecisionOptionSet:
    """Ordered reception options and the valid queue pair that takes priority."""

    options: tuple[ReceptionDecisionOption, ...]
    priority_wait_options: tuple[ReceptionServiceWaitOption, ...]


def build_reception_decision_options(
    *,
    person: PersonState,
    reception_location: Mapping[str, Any] | None,
    reachable_location_codes: Set[str],
    simulation_time: int,
    inquiry_need: ReceptionInquiryNeedContext | None,
    service_wait: ReceptionServiceWaitContext | None,
    interruption: ActivityInterruptionContext | None,
    can_start_inquiry: bool,
) -> ReceptionDecisionOptionSet:
    """Build owner-scoped inquiry/wait alternatives from resolved boundary facts."""
    options: list[ReceptionDecisionOption] = []
    priority_wait_options: tuple[ReceptionServiceWaitOption, ...] = ()

    if (inquiry_need is not None and person.role == "guest"
            and inquiry_need.owner_id == person.id
            and inquiry_need.status == ReceptionInquiryStatusName.OPEN
            and "reception" in person.known_location_codes
            and "reception" in reachable_location_codes
            and reception_location is not None
            and "guest" in reception_location.get("access_roles", [])
            and can_start_inquiry):
        question = ReceptionQuestionName(inquiry_need.question_code)
        question_labels = {
            ReceptionQuestionName.ROAD_STATUS: "the latest road report",
        }
        options.append(ReceptionInquiryOption(
            id=f"reception-inquiry:{inquiry_need.id}", kind="reception_inquiry",
            inquiry_id=inquiry_need.id, question_code=question,
            target_location_name=reception_location["name"], reason=inquiry_need.reason,
            interrupts_activity=interruption,
            label=f"Ask at reception for {question_labels[question]}",
            estimated_duration_seconds=0,
        ))

    if service_wait is not None:
        wait_for_role = ((person.role == "guest"
                          and service_wait.question_code == ReceptionQuestionName.ROAD_STATUS)
                         or (person.role == "staff"
                             and service_wait.question_code in (
                                 ReceptionQuestionName.STAFF_ACCOMMODATION,
                                 ReceptionQuestionName.STAFF_ROOM_TIME_SHARING,
                             )))
        if (wait_for_role and service_wait.owner_id == person.id
                and service_wait.deadline_at > simulation_time
                and "reception" in person.known_location_codes
                and "reception" in reachable_location_codes):
            busy_text = ("The desk appeared busy or unattended when you arrived. "
                         if service_wait.observed_busy
                         else "The desk appeared available when you arrived. ")
            reason = (f"{busy_text}{service_wait.observed_queue_ahead} people were ahead at arrival; "
                      f"your wait deadline is simulated second {service_wait.deadline_at}.")
            priority_wait_options = (
                ReceptionServiceWaitOption(
                    id=f"reception-service:{service_wait.request_id}:wait",
                    kind="reception_service_wait", request_id=service_wait.request_id,
                    action=ReceptionServiceWaitActionName.WAIT, reason=reason,
                    label="Wait for the receptionist", estimated_duration_seconds=0,
                ),
                ReceptionServiceWaitOption(
                    id=f"reception-service:{service_wait.request_id}:leave",
                    kind="reception_service_wait", request_id=service_wait.request_id,
                    action=ReceptionServiceWaitActionName.LEAVE, reason=reason,
                    label="Leave the reception queue", estimated_duration_seconds=0,
                ),
            )
            options.extend(priority_wait_options)

    return ReceptionDecisionOptionSet(
        options=tuple(options), priority_wait_options=priority_wait_options,
    )

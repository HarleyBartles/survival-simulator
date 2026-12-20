"""Persist candidate notice exposure from pre-advance posts and arrivals."""

from world.codex import NoticeEventName
from world.models import NoticeExposureCandidate, Person


def record_notice_exposure_candidates(
        run, notice_watermark, notices_by_board, arrival_events, people_by_code, board_locations,
        *, candidate_model=NoticeExposureCandidate):
    for arrival in sorted(arrival_events, key=lambda event: (event.sequence, event.id)):
        if (arrival.run_id != run.id or arrival.kind != "person_arrived"
                or arrival.location_id is None):
            continue
        for person_code in sorted(set(arrival.actors)):
            recipient = people_by_code.get(person_code)
            if (recipient is None or recipient.run_id != run.id
                    or recipient.role != Person.Role.GUEST):
                continue
            for board_id, board_location in board_locations.items():
                notice = notices_by_board.get(board_id)
                if (notice is None or notice.run_id != run.id
                        or notice.sequence > notice_watermark
                        or notice.kind != NoticeEventName.POSTED.value
                        or notice.payload.get("board_id") != board_id
                        or notice.payload.get("audience") != "guests"
                        or arrival.location_id != board_location.id
                        or notice.sequence >= arrival.sequence):
                    continue
                candidate_model.objects.get_or_create(
                    run=run, recipient=recipient, board_id=board_id,
                    posted_notice_event=notice,
                    defaults={"arrival_event": arrival,
                              "candidate_at": arrival.simulation_time},
                )

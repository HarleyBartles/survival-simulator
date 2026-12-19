"""Finalize exposure recipients for same-time engine arrival phases."""

from collections import defaultdict

from world.codex import PersonHistoryEventName
from world.engine_event_ordering import stable_same_time_event_order


PHYSICAL_EXPOSURE_RECIPIENTS_KEY = "_physical_exposure_recipients_by_event_index"


def finalize_arrival_exposures(state, arrival_exposure_candidates, phase_time, phase_start):
    """Order one boundary's events and attach recipients to final-route arrivals."""
    if arrival_exposure_candidates:
        phase_indices = [index for index, event in enumerate(state["events"])
                         if event.get("time") == phase_time]
        local_index_by_global = {global_index: local_index
                                 for local_index, global_index in enumerate(phase_indices)}
        phase_events = [state["events"][index] for index in phase_indices]
        metadata_event_objects = [
            (metadata, state["events"][metadata["event_index"]])
            for metadata in state[PHYSICAL_EXPOSURE_RECIPIENTS_KEY]
            if metadata["event_index"] in local_index_by_global
        ]
        candidates_by_destination = defaultdict(list)
        for candidate in arrival_exposure_candidates:
            candidate["event_object"] = state["events"][candidate["event_index"]]
            candidates_by_destination[candidate["destination"]].append(candidate)
        arrival_priorities = []
        for candidates in candidates_by_destination.values():
            ordered_candidates = sorted(candidates, key=lambda item: (
                item["created_sequence"], str(item["activity_id"]),
            ))
            arrival_priorities.append([
                local_index_by_global[item["event_index"]]
                for item in ordered_candidates
            ])
        ordered_indices = stable_same_time_event_order(phase_events, arrival_priorities)
        ordered_events = [phase_events[index] for index in ordered_indices]
        for global_index, event in zip(phase_indices, ordered_events):
            state["events"][global_index] = event
        event_index_by_object = {id(event): global_index
                                 for global_index, event in zip(phase_indices, ordered_events)}
        for candidate in arrival_exposure_candidates:
            candidate["event_index"] = event_index_by_object[id(candidate["event_object"])]
            candidate.pop("event_object", None)
        for metadata, event in metadata_event_objects:
            metadata["event_index"] = event_index_by_object[id(event)]

    locations_at_start, in_flight_at_start = phase_start
    departures = defaultdict(list)
    for event_index, event in enumerate(state["events"]):
        if (event.get("kind") == PersonHistoryEventName.DEPARTED.value
                and event.get("time") == phase_time):
            departures[event.get("person_id")].append((
                event_index, event.get("from_location_code", event.get("location_id")),
            ))
    ordered = sorted(arrival_exposure_candidates, key=lambda item: (
        item["destination"], item["created_sequence"], str(item["activity_id"]),
    ))
    earlier_arrivals = defaultdict(list)
    for candidate in ordered:
        destination = candidate["destination"]
        arrival_index = candidate["event_index"]
        recipients = {
            person_id for person_id, location_id in locations_at_start.items()
            if location_id == destination and person_id != candidate["person_id"]
            and person_id not in in_flight_at_start
            and not any(departed_location == destination and departure_index < arrival_index
                        for departure_index, departed_location in departures.get(person_id, ()))
        }
        for earlier in earlier_arrivals[destination]:
            if earlier["person_id"] == candidate["person_id"]:
                continue
            left_before_arrival = any(
                departed_location == destination and departure_index < arrival_index
                for departure_index, departed_location in departures.get(earlier["person_id"], ())
            )
            if not left_before_arrival:
                recipients.add(earlier["person_id"])
        state[PHYSICAL_EXPOSURE_RECIPIENTS_KEY].append({
            "event_index": arrival_index,
            "recipient_codes": sorted(recipients),
        })
        if candidate["final_route_arrival"]:
            earlier_arrivals[destination].append(candidate)
    state[PHYSICAL_EXPOSURE_RECIPIENTS_KEY].sort(key=lambda item: item["event_index"])
    arrival_exposure_candidates.clear()

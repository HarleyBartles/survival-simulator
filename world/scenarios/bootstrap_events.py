"""Assemble scenario bootstrap event keys, order and unsaved event objects."""

from collections import defaultdict
from copy import deepcopy
from heapq import heappop, heappush

from world.models import WorldEvent
from world.scenarios.contracts import STORM_START_EVENT_KEY

_BOOTSTRAP_EVENT_REFERENCE_FIELDS = frozenset({
    "presence_cause_key", "request_id", "activity_started_key", "meal_request_key",
    "preparation_completion_key", "meal_request_keys", "preparation_request_keys",
    "last_meal_reference", "last_water_reference",
})


def _remap_bootstrap_event_references(value, key_map):
    if isinstance(value, dict):
        return {
            key: (_remap_bootstrap_event_key_reference(item, key_map)
                  if key in _BOOTSTRAP_EVENT_REFERENCE_FIELDS
                  else _remap_bootstrap_event_references(item, key_map))
            for key, item in value.items()
        }
    if isinstance(value, list):
        return [_remap_bootstrap_event_references(item, key_map) for item in value]
    return value


def _remap_bootstrap_event_key_reference(value, key_map):
    if value is None:
        return None
    if isinstance(value, list):
        return [_remap_bootstrap_event_key_reference(item, key_map) for item in value]
    if isinstance(value, str) and value in key_map.values():
        return value
    if not isinstance(value, str) or value not in key_map:
        raise ValueError(f"Bootstrap reference points to an unmapped event key: {value!r}")
    return key_map[value]


def _merge_capacity_study_bootstrap_lanes(guest_bootstrap, staff_bootstrap):
    if guest_bootstrap["simulation_time"] != staff_bootstrap["simulation_time"]:
        raise ValueError("Capacity-study bootstrap lanes must end at the same simulation time")

    lane_results = {"guest": guest_bootstrap, "staff": staff_bootstrap}
    lane_key_maps = {}
    lane_root_events = {}
    for lane, bootstrap in lane_results.items():
        events = bootstrap["events"]
        keys = [event["key"] for event in events]
        if len(keys) != len(set(keys)):
            raise ValueError(f"Capacity-study {lane} bootstrap event keys must be unique")
        roots = [event for event in events if event["key"] == STORM_START_EVENT_KEY]
        if len(roots) != 1:
            raise ValueError(f"Capacity-study {lane} bootstrap must contain one storm-start event")
        lane_root_events[lane] = roots[0]
        lane_key_maps[lane] = {
            key: (STORM_START_EVENT_KEY if key == STORM_START_EVENT_KEY
                  else f"capacity-study:{lane}:{key}")
            for key in keys
        }

    guest_root = {key: value for key, value in lane_root_events["guest"].items() if key != "key"}
    staff_root = {key: value for key, value in lane_root_events["staff"].items() if key != "key"}
    if guest_root != staff_root:
        raise ValueError("Capacity-study bootstrap lanes disagree on the shared storm-start event")

    guest_people = guest_bootstrap["people"]
    staff_people = staff_bootstrap["people"]
    if set(guest_people).intersection(staff_people):
        raise ValueError("Capacity-study guest and staff bootstrap person codes must be disjoint")
    people = {**guest_people, **staff_people}

    events = [deepcopy(lane_root_events["guest"])]
    for lane, bootstrap in lane_results.items():
        key_map = lane_key_maps[lane]
        for source in bootstrap["events"]:
            if source["key"] == STORM_START_EVENT_KEY:
                continue
            event = deepcopy(source)
            event["key"] = key_map[source["key"]]
            if event.get("causal_key") is not None:
                event["causal_key"] = _remap_bootstrap_event_key_reference(
                    event["causal_key"], key_map)
            event["payload"] = _remap_bootstrap_event_references(event["payload"], key_map)
            events.append(event)

    merged = {
        **guest_bootstrap,
        "people": people,
        "events": events,
    }
    return merged, lane_key_maps


def _event(run, spec, sequence_by_key, locations):
    payload = dict(spec["payload"])
    presence_cause_key = payload.pop("presence_cause_key", None)
    if presence_cause_key is not None:
        payload["presence_cause_event_sequence"] = sequence_by_key[presence_cause_key]
    for key_name, sequence_name in (
            ("request_id", "request_event_sequence"),
            ("activity_started_key", "activity_started_event_sequence"),
            ("meal_request_key", "meal_request_event_sequence"),
            ("preparation_completion_key", "preparation_completion_event_sequence")):
        event_key = payload.pop(key_name, None)
        if event_key is not None:
            payload[sequence_name] = sequence_by_key[event_key]
    for key_name, sequence_name in (
            ("meal_request_keys", "meal_request_event_sequences"),
            ("preparation_request_keys", "preparation_request_event_sequences")):
        event_keys = payload.pop(key_name, None)
        if event_keys is not None:
            payload[sequence_name] = [sequence_by_key[event_key] for event_key in event_keys]
    return WorldEvent(
        run=run,
        person=spec.get("person"),
        activity_pk=spec.get("activity_pk"),
        sequence=sequence_by_key[spec["key"]],
        simulation_time=spec["time"],
        kind=spec["kind"],
        actors=spec["actors"],
        location=locations.get(spec.get("location")),
        causal_event_sequence=sequence_by_key.get(spec.get("causal_key")),
        payload=payload,
    )


def _ordered_event_specs(event_specs):
    """Order events by time, preserving causal parents before same-time children."""
    by_key = {item["key"]: item for item in event_specs}
    if len(by_key) != len(event_specs):
        raise ValueError("Bootstrap event keys must be unique")
    for item in event_specs:
        causal_key = item.get("causal_key")
        if causal_key is not None and causal_key not in by_key:
            raise ValueError(f"Bootstrap event {item['key']!r} has unknown cause {causal_key!r}")

    by_time = defaultdict(list)
    for item in event_specs:
        by_time[item["time"]].append(item)

    ordered = []
    event_time = {item["key"]: item["time"] for item in event_specs}
    for item in event_specs:
        causal_key = item.get("causal_key")
        if causal_key is not None and event_time[causal_key] > item["time"]:
            raise ValueError(f"Bootstrap event {item['key']!r} precedes its cause {causal_key!r}")

    for time_at in sorted(by_time):
        group = by_time[time_at]
        group_keys = {item["key"] for item in group}
        remaining = {item["key"]: item for item in group}
        children = defaultdict(list)
        ready = []
        for item in group:
            causal_key = item.get("causal_key")
            if causal_key in group_keys:
                children[causal_key].append(item["key"])
            else:
                heappush(ready, (item.get("priority", 2), item["key"]))
        while ready:
            _, item_key = heappop(ready)
            item = remaining.pop(item_key)
            ordered.append(item)
            for child_key in children[item_key]:
                child = remaining[child_key]
                heappush(ready, (child.get("priority", 2), child_key))
        if remaining:
            raise ValueError(f"Bootstrap events at {time_at} contain a causal cycle")
    return ordered

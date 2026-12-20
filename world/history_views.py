from django.http import JsonResponse
from django.views.decorators.http import require_GET

from world.api.projections.person_state import reduce_person_state_events as reduce_person_state_events
from world.api.projections.person_state_at import _project_person_state_at
from world.api.projections.person_history import _person_history_page
from world.api.projections.runs import _run_event_history_page
from world.models import Person, Run


DEFAULT_EVENT_PAGE_SIZE = 50
MAX_EVENT_PAGE_SIZE = 100
DEFAULT_PERSON_HISTORY_PAGE_SIZE = 50
MAX_PERSON_HISTORY_PAGE_SIZE = 100




@require_GET
def person_state_at(request, run_id, person_code):
    try:
        at_time = _query_integer(request, "at", minimum=0)
        through_sequence = _query_integer(request, "through_sequence", minimum=1)
        if at_time is None:
            raise ValueError("at is required")
        if any(name not in {"at", "through_sequence"} for name in request.GET):
            raise ValueError("query contains an unsupported cursor")
    except ValueError as error:
        return JsonResponse({"error": "invalid_request", "message": str(error)}, status=400)

    run = Run.objects.filter(pk=run_id).first()
    if run is None:
        return JsonResponse({"error": "not_found"}, status=404)
    person = Person.objects.filter(run=run, code=person_code).only("id").first()
    if person is None:
        return JsonResponse({"error": "not_found"}, status=404)

    projection = _project_person_state_at(
        run=run,
        person=person,
        person_code=person_code,
        at_time=at_time,
        through_sequence=through_sequence,
    )
    if projection is None:
        return JsonResponse({"error": "invalid_request",
                             "message": "through_sequence must identify an event at at"}, status=400)
    return JsonResponse(projection)


def _query_integer(request, name, *, default=None, minimum, maximum=None):
    values = request.GET.getlist(name)
    if len(values) > 1:
        raise ValueError(f"{name} must be supplied once")
    if not values:
        if default is not None:
            return default
        return None
    raw = values[0]
    if not raw or not raw.isascii() or not raw.isdigit():
        raise ValueError(f"{name} must be a positive integer")
    value = int(raw)
    if value < minimum or (maximum is not None and value > maximum):
        if maximum is None:
            raise ValueError(f"{name} must be at least {minimum}")
        raise ValueError(f"{name} must be between {minimum} and {maximum}")
    return value


@require_GET
def run_event_history(request, run_id):
    try:
        limit = _query_integer(request, "limit", default=DEFAULT_EVENT_PAGE_SIZE,
                               minimum=1, maximum=MAX_EVENT_PAGE_SIZE)
        before_sequence = _query_integer(request, "before_sequence", minimum=1)
    except ValueError as error:
        return JsonResponse({"error": "invalid_request", "message": str(error)}, status=400)

    if not Run.objects.filter(pk=run_id).exists():
        return JsonResponse({"error": "not_found"}, status=404)

    page = _run_event_history_page(
        run_id=run_id,
        limit=limit,
        before_sequence=before_sequence,
    )
    return JsonResponse(page)


@require_GET
def person_history(request, run_id, person_code, stream):
    if stream not in {"decisions", "activities", "events"}:
        return JsonResponse({"error": "invalid_request", "message": "Unknown person history stream"},
                            status=400)
    try:
        limit = _query_integer(request, "limit", default=DEFAULT_PERSON_HISTORY_PAGE_SIZE,
                               minimum=1, maximum=MAX_PERSON_HISTORY_PAGE_SIZE)
        if stream == "decisions":
            before_id = _query_integer(request, "before_id", minimum=1)
            cursor = before_id
        elif stream == "activities":
            before_created_sequence = _query_integer(request, "before_created_sequence", minimum=1)
            before_id = _query_integer(request, "before_id", minimum=1)
            if (before_created_sequence is None) != (before_id is None):
                raise ValueError("activity cursors require both before_created_sequence and before_id")
            cursor = (before_created_sequence, before_id) if before_id is not None else None
        else:
            before_sequence = _query_integer(request, "before_sequence", minimum=1)
            cursor = before_sequence
        expected_cursor_names = {
            "decisions": {"before_id"},
            "activities": {"before_created_sequence", "before_id"},
            "events": {"before_sequence"},
        }[stream]
        allowed_names = expected_cursor_names | {"limit"}
        if any(name not in allowed_names for name in request.GET):
            raise ValueError("query contains a cursor that does not apply to this stream")
    except ValueError as error:
        return JsonResponse({"error": "invalid_request", "message": str(error)}, status=400)

    page = _person_history_page(
        run_id=run_id,
        person_code=person_code,
        stream=stream,
        limit=limit,
        cursor=cursor,
    )
    if page is None:
        return JsonResponse({"error": "not_found"}, status=404)
    return JsonResponse(page)

from django.http import JsonResponse
from django.views.decorators.http import require_http_methods

from world.codex import (ACTIVITY_DEFINITIONS, CODEX, CONDITION_DEFINITIONS, CONTRACT_ID,
                         CONTRACT_VERSION, INTENTION_DEFINITIONS, MEAL_SERVICE_WINDOWS,
                         PRESSURE_DEFINITIONS, PRESSURE_DEFERRAL_POLICY, SETTING_DEFINITIONS,
                         STAFF_JOB_DEFINITIONS, STAFF_JOB_FAMILY, STAFF_SCHEDULE_DEFINITIONS,
                         STAFF_SHIFT_DEFINITIONS, TRAIT_DEFINITIONS, StaffFamilyName,
                         serialize_catalog)


@require_http_methods(["GET"])
def codex(request):
    return JsonResponse({"contract_id": CONTRACT_ID, "contract_version": CONTRACT_VERSION,
                         "terms": CODEX, "pressures": serialize_catalog(PRESSURE_DEFINITIONS),
                         "pressure_deferral_policy": PRESSURE_DEFERRAL_POLICY.model_dump(mode="json"),
                         "traits": serialize_catalog(TRAIT_DEFINITIONS),
                         "conditions": serialize_catalog(CONDITION_DEFINITIONS),
                         "intentions": serialize_catalog(INTENTION_DEFINITIONS),
                         "activities": serialize_catalog(ACTIVITY_DEFINITIONS),
                         "meal_service_windows": serialize_catalog(MEAL_SERVICE_WINDOWS),
                         "staff_families": [family.value for family in StaffFamilyName],
                         "staff_job_families": {
                             job.value: family.value for job, family in STAFF_JOB_FAMILY.items()},
                         "staff_jobs": serialize_catalog(STAFF_JOB_DEFINITIONS),
                         "staff_shifts": serialize_catalog(STAFF_SHIFT_DEFINITIONS),
                         "staff_schedules": serialize_catalog(STAFF_SCHEDULE_DEFINITIONS),
                         "settings": serialize_catalog(SETTING_DEFINITIONS)})

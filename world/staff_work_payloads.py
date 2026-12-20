"""Staff task and category-offer payload mapping for Run projections."""

from world.codex import STAFF_WORK_DEFINITIONS, StaffWorkName


def _staff_task_payload(task):
    definition = STAFF_WORK_DEFINITIONS[StaffWorkName(task.template_code)]
    return {"id": task.code, "template_code": task.template_code, "meaning": definition.meaning,
            "status": task.status, "target_id": task.target.code, "target": task.target.name,
            "meal_service_location_id": (task.meal_service_location.code
                                          if task.meal_service_location_id else None),
            "meal_service_window": task.meal_service_window,
            "meal_window_open_at": task.meal_window_open_at,
            "meal_window_close_at": task.meal_window_close_at,
            "available_at": task.available_at, "expires_at": task.expires_at,
            "owner_id": task.owner.code if task.owner_id else None,
            "owner_name": task.owner.name if task.owner_id else None,
            "offered_by_id": task.offered_by.code if task.offered_by_id else None,
            "offered_by_name": task.offered_by.name if task.offered_by_id else None,
            "offered_to_id": task.offered_to.code if task.offered_to_id else None,
            "offered_to_name": task.offered_to.name if task.offered_to_id else None,
            "offer_expires_at": task.offer_expires_at,
            "review_at": task.review_at, "completed_at": task.completed_at}


def _staff_work_offer_payload(offer):
    definition = STAFF_WORK_DEFINITIONS[StaffWorkName(offer.template_code)]
    return {"id": offer.code, "template_code": offer.template_code,
            "meaning": definition.meaning, "status": "offered", "target_id": None, "target": None,
            "category_offer": True, "candidate_count": len(offer.candidate_task_codes),
            "offered_by_id": offer.offered_by.code, "offered_by_name": offer.offered_by.name,
            "offered_to_id": offer.offered_to.code, "offered_to_name": offer.offered_to.name,
            "offer_expires_at": offer.expires_at, "available_at": offer.created_at,
            "expires_at": offer.expires_at}

from django.test import SimpleTestCase

from world.codex import (
    MealPreparationStatusName,
    MealRequestStatusName,
    MealServiceEventName,
    MealWindowName,
)
from world.engine import advance_to_next_boundary


class KitchenPreparationRuntimeTests(SimpleTestCase):
    def test_paused_and_preparing_orders_advance_without_comparing_null_due_times(self):
        now = 18 * 3_600
        state = {
            "simulation_time": now,
            "people": [],
            "locations": [],
            "connections": [],
            "activities": [],
            "staff_tasks": [],
            "meal_requests": [{
                "activity_id": "eat-running", "status": MealRequestStatusName.PREPARING.value,
                "service_window": MealWindowName.DINNER.value,
                "service_location_code": "restaurant",
            }],
            "meal_preparations": [
                {"id": "paused-prep", "task_id": "paused-task", "activity_id": "eat-paused",
                 "person_id": "diner-paused", "location_id": "restaurant",
                 "cook_person_id": "cook-paused", "slot_number": 1,
                 "sequence": 1, "status": MealPreparationStatusName.PAUSED.value,
                 "due_at": None, "remaining_seconds": 300},
                {"id": "running-prep", "task_id": "running-task", "activity_id": "eat-running",
                 "person_id": "diner-running", "location_id": "restaurant",
                 "cook_person_id": "cook-running", "slot_number": 1,
                 "sequence": 2, "status": MealPreparationStatusName.PREPARING.value,
                 "due_at": now + 600, "remaining_seconds": 600},
            ],
        }

        result = advance_to_next_boundary(state)

        preparations = {item["id"]: item for item in result["meal_preparations"]}
        self.assertEqual(result["simulation_time"], now + 600)
        self.assertEqual(preparations["paused-prep"]["status"], MealPreparationStatusName.PAUSED.value)
        self.assertIsNone(preparations["paused-prep"]["due_at"])
        self.assertEqual(preparations["paused-prep"]["remaining_seconds"], 300)
        self.assertEqual(preparations["running-prep"]["status"], MealPreparationStatusName.FAILED.value,
                         (result["simulation_time"], result["events"], preparations["running-prep"]))
        self.assertEqual(result["meal_requests"][0]["status"], MealRequestStatusName.PENDING.value)
        burnt = [event for event in result["events"]
                 if event["kind"] == MealServiceEventName.PREPARATION_BURNT.value]
        self.assertEqual(len(burnt), 1)
        self.assertEqual(burnt[0]["activity_id"], "eat-running")

    def test_each_meal_order_finishes_on_its_own_prep_timer(self):
        state = {
            "simulation_time": 0,
            "people": [
                {"id": "cook", "role": "staff", "job_code": "cook",
                 "staff_schedule_code": "day_cook_early", "location_id": "kitchen",
                 "needs": {"hunger": 0, "thirst": 0, "fatigue": 0, "recreation": 0, "danger": 0}},
                *[{"id": f"diner-{index}", "role": "guest", "location_id": "restaurant",
                   "needs": {"hunger": 0.8, "thirst": 0, "fatigue": 0, "recreation": 0, "danger": 0}}
                  for index in (1, 2)],
            ],
            "locations": [
                {"id": "kitchen", "activities": [], "capacities": {}},
                {"id": "restaurant", "activities": ["eat"], "capacities": {"eat": 2}},
            ],
            "connections": [],
            "activities": [
                {"id": "cook-activity", "person_id": "cook", "activity_code": "kitchen_preparation",
                 "target_location_id": "kitchen", "staff_task_id": "cook-task", "route": [],
                 "route_index": 0, "stage": "service", "status": "running",
                 "remaining_seconds": 1800, "duration_seconds": 1800, "created_sequence": 1},
                *[{"id": f"eat-{index}", "person_id": f"diner-{index}", "activity_code": "eat",
                   "target_location_id": "restaurant", "route": [], "route_index": 0,
                   "stage": "service", "status": "waiting_resource", "wait_reason": "meal_preparation",
                   "remaining_seconds": 600, "duration_seconds": 600, "created_sequence": index + 1,
                   "service_window_code": "dinner", "resource_requested_at": 0}
                  for index in (1, 2)],
            ],
            "meal_requests": [
                {"activity_id": "eat-1", "status": "preparing", "service_window": "dinner",
                 "service_location_code": "restaurant"},
                {"activity_id": "eat-2", "status": "preparing", "service_window": "dinner",
                 "service_location_code": "restaurant"},
            ],
            "meal_preparations": [
                {"id": "prep-1", "task_id": "cook-task", "activity_id": "eat-1",
                 "cook_person_id": "cook", "person_id": "diner-1", "location_id": "restaurant",
                 "status": "preparing", "slot_number": 1, "remaining_seconds": 600,
                 "duration_seconds": 900},
                {"id": "prep-2", "task_id": "cook-task", "activity_id": "eat-2",
                 "cook_person_id": "cook", "person_id": "diner-2", "location_id": "restaurant",
                 "status": "preparing", "slot_number": 2, "remaining_seconds": 900,
                 "duration_seconds": 900},
            ],
            "staff_tasks": [{"id": "cook-task", "template_code": "kitchen_preparation",
                              "status": "claimed", "target_location_id": "kitchen",
                              "owner_person_id": "cook", "available_at": 0, "expires_at": 86400}],
        }

        result = advance_to_next_boundary(state)

        ready = [event for event in result["events"]
                 if event["kind"] == MealServiceEventName.ORDER_READY.value]
        self.assertEqual(result["simulation_time"], 600)
        self.assertEqual([(event["activity_id"], event["time"]) for event in ready], [("eat-1", 600)],
                         (result["simulation_time"], result["events"], result["meal_preparations"]))
        preparations = {item["id"]: item for item in result["meal_preparations"]}
        self.assertEqual(preparations["prep-1"]["status"], "complete")
        self.assertEqual(preparations["prep-2"]["remaining_seconds"], 300)
        activities = {item["id"]: item for item in result["activities"]}
        self.assertEqual(activities["cook-activity"]["status"], "running")
        self.assertEqual(activities["eat-1"]["status"], "running")
        self.assertEqual(activities["eat-2"]["status"], "waiting_resource")

    def test_same_second_kitchen_arrival_precedes_prep_finish(self):
        now = 0
        state = {
            "simulation_time": now, "people": [
                {"id": "cook", "role": "staff", "job_code": "cook",
                 "staff_schedule_code": "day_cook_early", "location_id": "corridor",
                 "needs": {"hunger": 0, "thirst": 0, "fatigue": 0,
                           "recreation": 0, "danger": 0}},
                {"id": "diner", "role": "guest", "location_id": "restaurant",
                 "needs": {"hunger": 0.8, "thirst": 0, "fatigue": 0,
                           "recreation": 0, "danger": 0}},
            ],
            "locations": [
                {"id": "corridor", "activities": [], "capacities": {}},
                {"id": "kitchen", "activities": [], "capacities": {}},
                {"id": "restaurant", "activities": ["eat"], "capacities": {"eat": 1}},
            ],
            "connections": [],
            "activities": [{
                "id": "cook-arrival", "person_id": "cook", "activity_code": "kitchen_preparation",
                "target_location_id": "kitchen", "staff_task_id": "cook-task",
                "route": [{"from": "corridor", "to": "kitchen", "seconds": 600}],
                "route_index": 0, "stage": "travel", "status": "running",
                "remaining_seconds": 600, "duration_seconds": 900, "created_sequence": 1,
            }],
            "meal_requests": [{"activity_id": "eat", "status": "preparing",
                               "service_window": "dinner", "service_location_code": "restaurant"}],
            "meal_preparations": [{
                "id": "prep", "sequence": 1, "task_id": "cook-task", "activity_id": "eat",
                "cook_person_id": "cook", "person_id": "diner", "location_id": "restaurant",
                "slot_number": 1, "status": "preparing", "remaining_seconds": 600,
                "due_at": 600, "duration_seconds": 900,
            }],
            "staff_tasks": [{"id": "cook-task", "template_code": "kitchen_preparation",
                             "status": "claimed", "target_location_id": "kitchen",
                             "owner_person_id": "cook", "available_at": 0, "expires_at": 3600}],
        }

        result = advance_to_next_boundary(state)

        arrival_index = next(index for index, event in enumerate(result["events"])
                             if event["kind"] == "person_arrived"
                             and event["person_id"] == "cook")
        finish_index = next(index for index, event in enumerate(result["events"])
                            if event["kind"] == MealServiceEventName.ORDER_READY.value)
        self.assertLess(arrival_index, finish_index)
        self.assertEqual(result["people"][0]["location_id"], "kitchen")
        self.assertEqual(result["meal_preparations"][0]["status"], "complete")

    def test_accepted_cook_starts_takeover_of_unassigned_running_preparation(self):
        state = {
            "simulation_time": 0,
            "people": [{"id": "cook", "role": "staff", "job_code": "cook",
                        "staff_schedule_code": "day_cook_early", "location_id": "kitchen",
                        "needs": {"hunger": 0, "thirst": 0, "fatigue": 0,
                                  "recreation": 0, "danger": 0}},
                       {"id": "diner", "role": "guest", "location_id": "restaurant",
                        "needs": {"hunger": 0.8, "thirst": 0, "fatigue": 0,
                                  "recreation": 0, "danger": 0}}],
            "locations": [{"id": "kitchen", "activities": [], "capacities": {}},
                          {"id": "restaurant", "activities": ["eat"], "capacities": {"eat": 1}}],
            "connections": [],
            "activities": [{"id": "cook-service", "person_id": "cook",
                             "activity_code": "kitchen_preparation", "target_location_id": "kitchen",
                             "staff_task_id": "cook-task", "route": [], "route_index": 0,
                             "stage": "service", "status": "running", "remaining_seconds": 900,
                             "duration_seconds": 900, "created_sequence": 1}],
            "meal_requests": [{"activity_id": "eat", "status": "preparing",
                               "service_window": "dinner", "service_location_code": "restaurant"}],
            "meal_preparations": [{"id": "prep", "sequence": 1, "task_id": "cook-task",
                                   "activity_id": "eat", "person_id": "diner",
                                   "location_id": "restaurant", "cook_person_id": None,
                                   "slot_number": None, "status": "preparing",
                                   "remaining_seconds": 600, "due_at": 600,
                                   "duration_seconds": 900}],
            "staff_tasks": [{"id": "cook-task", "template_code": "kitchen_preparation",
                             "status": "claimed", "target_location_id": "kitchen",
                             "meal_service_location_id": "restaurant", "owner_person_id": "cook",
                             "available_at": 0, "expires_at": 3_600}],
        }

        result = advance_to_next_boundary(state)

        start = next(event for event in result["events"]
                     if event["kind"] == MealServiceEventName.PREPARATION_STARTED.value)
        self.assertEqual(start["time"], 0)
        self.assertEqual(start["person_id"], "cook")
        self.assertEqual(result["meal_preparations"][0]["due_at"], 600)
        self.assertIsNone(result["meal_preparations"][0]["cook_person_id"])

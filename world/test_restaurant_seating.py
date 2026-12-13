import simpy

from django.test import SimpleTestCase

from world.restaurant_seating import RestaurantTableAllocator, meal_occurrence_opening_at
from world.scenario_contract import SECONDS_PER_DAY


class RestaurantTableAllocatorTests(SimpleTestCase):
    def _run_requests(self, tables, members, claimed=()):
        env = simpy.Environment()
        events = []
        allocator = RestaurantTableAllocator(env, tables, claimed, [{
            "plan_code": "plan-a", "service_window": "dinner", "opening_at": 0,
            "cutoff_at": 0, "member_ids": [item["person_id"] for item in members],
        }], events)
        requests = [allocator.request({
            "id": index + 1, "person_id": item["person_id"], "service_window_code": "dinner",
            "resource_requested_at": 0,
        }) for index, item in enumerate(members)]
        env.run(until=1)
        return requests, events

    def test_three_party_members_atomically_join_two_available_two_tops(self):
        requests, events = self._run_requests(
            [{"code": "two-a", "seat_capacity": 2}, {"code": "two-b", "seat_capacity": 2}],
            [{"person_id": "guest-a"}, {"person_id": "guest-b"}, {"person_id": "guest-c"}],
        )

        self.assertTrue(all(request.triggered for request in requests))
        allocations = [request.value for request in requests]
        self.assertEqual({item["cohort_code"] for item in allocations}, {"party-plan-plan-a"})
        self.assertEqual({item["table"]["code"] for item in allocations}, {"two-a", "two-b"})
        commit = next(item for item in events if item["kind"] == "restaurant_table_allocation_committed")
        self.assertEqual(commit["member_table_codes"], {
            "guest-a": "two-a", "guest-b": "two-a", "guest-c": "two-b",
        })

    def test_single_fitting_four_top_precedes_joining_two_two_tops(self):
        requests, events = self._run_requests(
            [{"code": "two-a", "seat_capacity": 2}, {"code": "two-b", "seat_capacity": 2},
             {"code": "four-a", "seat_capacity": 4}],
            [{"person_id": "guest-a"}, {"person_id": "guest-b"}, {"person_id": "guest-c"}],
        )

        self.assertTrue(all(request.triggered for request in requests))
        self.assertEqual({request.value["table"]["code"] for request in requests}, {"four-a"})
        commit = next(item for item in events if item["kind"] == "restaurant_table_allocation_committed")
        self.assertEqual(commit["table_codes"], ["four-a"])

    def test_one_free_two_top_does_not_partially_seat_a_three_person_cohort(self):
        requests, events = self._run_requests(
            [{"code": "two-a", "seat_capacity": 2}, {"code": "two-b", "seat_capacity": 2}],
            [{"person_id": "guest-a"}, {"person_id": "guest-b"}, {"person_id": "guest-c"}],
            claimed=("two-b",),
        )

        self.assertTrue(all(not request.triggered for request in requests))
        self.assertFalse(any(item["kind"] == "restaurant_table_allocation_committed" for item in events))

    def test_half_open_service_close_precedes_same_time_table_allocation(self):
        env = simpy.Environment(initial_time=100)
        events = []
        allocator = RestaurantTableAllocator(
            env, [{"code": "two-a", "seat_capacity": 2}], (), [], events,
        )
        request = allocator.request({
            "id": 1, "person_id": "guest-a", "service_window_code": "dinner",
            "resource_requested_at": 90, "_restaurant_service_close_at": 100,
        })

        env.run(until=101)

        self.assertFalse(request.triggered)
        self.assertFalse(any(item["kind"] == "restaurant_table_allocation_committed" for item in events))

    def test_cohort_cutoff_holds_party_while_unrelated_solo_uses_small_table(self):
        env = simpy.Environment()
        events = []
        allocator = RestaurantTableAllocator(env, [
            {"code": "two-a", "seat_capacity": 2}, {"code": "four-a", "seat_capacity": 4},
        ], (), [{"plan_code": "plan-a", "service_window": "dinner", "opening_at": 0,
                 "cutoff_at": 5, "member_ids": ["guest-a", "guest-b", "guest-c"]}], events)
        party = [allocator.request({"id": index, "person_id": person,
                                    "service_window_code": "dinner", "resource_requested_at": 0})
                 for index, person in enumerate(("guest-a", "guest-b", "guest-c"), 1)]
        solo = allocator.request({"id": 4, "person_id": "other", "service_window_code": "dinner",
                                  "resource_requested_at": 0})

        env.run(until=1)
        self.assertTrue(solo.triggered)
        self.assertEqual(solo.value["table"]["code"], "two-a")
        self.assertTrue(all(not request.triggered for request in party))

        env.run(until=6)
        self.assertTrue(all(request.triggered for request in party))
        self.assertEqual({request.value["table"]["code"] for request in party}, {"four-a"})

    def test_arrival_exactly_at_cutoff_joins_the_same_atomic_allocation(self):
        env = simpy.Environment()
        events = []
        allocator = RestaurantTableAllocator(env, [
            {"code": "two-a", "seat_capacity": 2}, {"code": "two-b", "seat_capacity": 2},
        ], (), [{"plan_code": "plan-a", "service_window": "dinner", "opening_at": 0,
                 "cutoff_at": 5, "member_ids": ["guest-a", "guest-b", "guest-c"]}], events)
        requests = [allocator.request({"id": index, "person_id": person,
                                       "service_window_code": "dinner", "resource_requested_at": 0})
                    for index, person in enumerate(("guest-a", "guest-b"), 1)]

        def final_arrival():
            yield env.timeout(5)
            requests.append(allocator.request({"id": 3, "person_id": "guest-c",
                                               "service_window_code": "dinner",
                                               "resource_requested_at": 5}))

        env.process(final_arrival())
        env.run(until=6)

        self.assertTrue(all(request.triggered for request in requests))
        commit = next(item for item in events if item["kind"] == "restaurant_table_allocation_committed")
        self.assertEqual(commit["activity_ids"], ["1", "2", "3"])
        self.assertEqual(commit["table_codes"], ["two-a", "two-b"])

    def test_repeated_service_window_uses_plan_for_activity_day(self):
        env = simpy.Environment()
        allocator = RestaurantTableAllocator(env, [], (), [
            {"plan_code": "old-dinner", "service_window": "dinner", "opening_at": 18 * 3_600,
             "cutoff_at": 18 * 3_600 + 300, "member_ids": ["guest-a"]},
            {"plan_code": "new-dinner", "service_window": "dinner",
             "opening_at": SECONDS_PER_DAY + 18 * 3_600,
             "cutoff_at": SECONDS_PER_DAY + 18 * 3_600 + 300, "member_ids": ["guest-a"]},
        ], [])

        activity = {
            "person_id": "guest-a", "service_window_code": "dinner",
            "started_at": SECONDS_PER_DAY + 18 * 3_600 + 300,
        }
        activity["meal_occurrence_opening_at"] = meal_occurrence_opening_at(activity)
        plan = allocator._plan_for(activity)

        self.assertEqual(activity["meal_occurrence_opening_at"], SECONDS_PER_DAY + 18 * 3_600)
        self.assertEqual(plan["plan_code"], "new-dinner")

    def test_table_release_at_patience_deadline_wins_the_tie(self):
        env = simpy.Environment()
        events = []
        allocator = RestaurantTableAllocator(
            env, [{"code": "two-a", "seat_capacity": 2}],
            [{"table_code": "two-a", "cohort_code": "existing"}], [], events,
        )
        request = allocator.request({"id": 1, "person_id": "guest-a",
                                     "service_window_code": "dinner",
                                     "resource_requested_at": 0})
        patience = allocator.patience_timeout(10)
        timed_out = []

        def release_at_deadline():
            yield env.timeout(10)
            allocator.release("existing", ["two-a"])

        def wait_for_table():
            yield request | patience
            if not request.triggered and request in allocator.queue:
                allocator.cancel(request)
                timed_out.append(True)

        env.process(release_at_deadline())
        env.process(wait_for_table())
        env.run(until=11)

        self.assertTrue(request.triggered)
        self.assertFalse(timed_out)
        self.assertEqual(request.value["table"]["code"], "two-a")

    def test_due_timeout_waits_for_same_boundary_release_dispatch(self):
        env = simpy.Environment()
        allocator = RestaurantTableAllocator(
            env, [{"code": "two-a", "seat_capacity": 2}],
            [{"table_code": "two-a", "cohort_code": "existing"}], [], [],
        )
        result = {}

        def seat_or_expire():
            request = allocator.request({"id": 1, "person_id": "guest-a",
                                         "service_window_code": "dinner",
                                         "resource_requested_at": 0})
            yield request | allocator.patience_timeout(0)
            result["granted"] = request.triggered
            if request.triggered:
                result["table"] = request.value["table"]["code"]
            elif request in allocator.queue:
                allocator.cancel(request)

        def release_at_current_boundary():
            yield env.timeout(0)
            allocator.release("existing", ["two-a"])

        env.process(seat_or_expire())
        env.process(release_at_current_boundary())
        env.run(until=1)

        self.assertTrue(result["granted"])
        self.assertEqual(result["table"], "two-a")

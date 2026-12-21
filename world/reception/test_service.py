from unittest.mock import patch

from django.db import IntegrityError, transaction
from django.db.models import Max
from django.test import SimpleTestCase, TestCase
from django.urls import reverse
from pydantic import ValidationError

from world.codex import (ActivityEventName, ActivityKindName, ActivityStageName, PersonState,
                         ReceptionServiceWaitActionName, ReceptionWaitPolicy,
                         ReceptionServiceEventName, RoomVisitPrompt,
                         StaffRoomOfferActionName,
                         StaffJobName, StaffScheduleEventName, StaffScheduleName,
                         StaffTaskOfferConflictName, StaffWorkActionName,
                         StaffWorkCommitmentName, StaffWorkEventName, StaffWorkName,
                         StaffWorkOption,
                         reception_wait_seconds)
from world.decision import DecisionError, build_decision_body
from world.engine import advance_to_next_boundary
from world.rules import build_options, build_packet
from world.services import (_apply_boundary, _reception_desk_appears_unavailable,
                            _ensure_front_reception_service_task,
                            _snapshot, advance_run, continue_run)
from world.models import (Activity, Boundary, Connection, DecisionRequest, Evidence, Location, Person,
                          ReceptionInquiryNeed, ReceptionServiceRequest, Run, StaffRoomAllocation,
                          StaffRoomCoallocationRecipient, StaffRoomCoallocationRequest,
                          StaffRoomOffer, StaffTask, WorldEvent)
from world.scenario import (INJECTED_RECEPTION_INQUIRY_SCENARIO,
                            MANAGEMENT_COVERAGE_CONTROL_SCENARIO,
                            RATIO_STAFFED_HOTEL_SCENARIO, create_storm_hotel_run)
from world.test_staff_fixtures import (LegacyJointChoiceServiceTests,
                                       freeze_legacy_decisions as freeze_decisions)


class ReceptionWaitPolicyTests(SimpleTestCase):
    def test_normalized_patience_maps_to_bounded_reception_wait(self):
        policy = ReceptionWaitPolicy(minimum_seconds=60, maximum_seconds=900)

        self.assertEqual(reception_wait_seconds(0, policy), 60)
        self.assertEqual(reception_wait_seconds(0.5, policy), 480)
        self.assertEqual(reception_wait_seconds(1, policy), 900)

    def test_invalid_wait_bounds_and_non_normalized_patience_are_rejected(self):
        with self.assertRaises(ValidationError):
            ReceptionWaitPolicy(minimum_seconds=0, maximum_seconds=900)
        with self.assertRaises(ValidationError):
            ReceptionWaitPolicy(minimum_seconds=900, maximum_seconds=60)
        with self.assertRaises(ValueError):
            reception_wait_seconds(1.01, {'minimum_seconds': 60, 'maximum_seconds': 900})


class ReceptionDeskObservationTests(TestCase):
    def setUp(self):
        self.run = Run.objects.create(seed=202612122)
        self.reception = Location.objects.create(
            run=self.run, code='reception', name='Reception', floor=0,
            x=0, y=0, activities=[], capacities={}, access_roles=['guest', 'staff'],
        )
        self.lobby = Location.objects.create(
            run=self.run, code='lobby', name='Lobby', floor=0,
            x=10, y=0, activities=[], capacities={}, access_roles=['guest', 'staff'],
        )
        self.manager = Person.objects.create(
            run=self.run, code='manager', name='Manager', role=Person.Role.STAFF,
            job_code=StaffJobName.HOTEL_MANAGER.value,
            staff_schedule_code=StaffScheduleName.DAY_MANAGER.value,
            age=40, gender='female', location=self.lobby,
        )
        self.receptionist = Person.objects.create(
            run=self.run, code='receptionist', name='Receptionist', role=Person.Role.STAFF,
            job_code=StaffJobName.RECEPTIONIST.value,
            staff_schedule_code=StaffScheduleName.DAY_RECEPTIONIST.value,
            supervisor=self.manager, age=32, gender='male', location=self.lobby,
        )

    def test_guest_observation_marks_off_desk_or_off_shift_reception_as_unavailable(self):
        self.assertTrue(_reception_desk_appears_unavailable(self.run, 8 * 3_600))

        self.receptionist.location = self.reception
        self.receptionist.save(update_fields=['location'])
        self.assertFalse(_reception_desk_appears_unavailable(self.run, 8 * 3_600))
        self.assertTrue(_reception_desk_appears_unavailable(self.run, 18 * 3_600))

    def test_reception_service_is_not_a_room_visit_purpose(self):
        with self.assertRaises(ValidationError):
            RoomVisitPrompt(
                request_id='request-1', purpose='reception_service',
                requested_at=100, deadline_at=200,
            )


class ReceptionServiceWorkEligibilityTests(SimpleTestCase):
    def setUp(self):
        self.locations = [{
            'id': 'reception', 'name': 'Reception', 'activities': [],
            'access_roles': ['guest', 'staff'], 'setting': 'quiet_public',
        }]
        self.task = {
            'code': 'road-service-1', 'template_code': StaffWorkName.RECEPTION_SERVICE.value,
            'status': 'available', 'target_location_id': 'reception',
            'target_location_name': 'Reception', 'owner_person_id': None,
            'travel_seconds': 0, 'service_seconds': 300, 'expires_at': 24 * 3_600,
        }

    def staff(self, duty_state, remaining_shift_seconds):
        return PersonState(
            id='receptionist-1', name='Receptionist One', role='staff', age=38,
            gender='male', location_id='reception', known_location_codes=['reception'],
            needs={'hunger': 0, 'thirst': 0, 'fatigue': 0, 'recreation': 0, 'danger': 0},
            traits={'composure': 0.5, 'risk_tolerance': 0.5,
                    'patience': 0.6, 'social_preference': 0.5},
            staff_profile={
                'job_code': 'receptionist', 'title': 'Receptionist', 'department': 'front_desk',
                'reports_to': {'id': 'staff-manager', 'name': 'Manager',
                               'job_code': 'hotel_manager'},
                'schedule_code': 'day_receptionist', 'shift_code': 'day',
                'duty_state': duty_state,
                'remaining_shift_seconds': remaining_shift_seconds,
            },
        )

    def test_on_shift_receptionist_can_accept_real_reception_service_work(self):
        options = build_options(
            self.staff('on_shift', 10 * 3_600), self.locations,
            reachable_location_codes={'reception'}, simulation_time=8 * 3_600,
            staff_tasks=[self.task],
        )

        self.assertTrue(any(
            option.kind == 'task' and option.task_code == StaffWorkName.RECEPTION_SERVICE
            and option.action == StaffWorkActionName.ACCEPT
            for option in options
        ))

    def test_off_shift_receptionist_cannot_volunteer_for_reception_service(self):
        options = build_options(
            self.staff('off_shift', 0), self.locations,
            reachable_location_codes={'reception'}, simulation_time=18 * 3_600,
            staff_tasks=[self.task],
        )

        self.assertFalse(any(
            option.kind == 'task' and option.task_code == StaffWorkName.RECEPTION_SERVICE
            for option in options
        ))

    def test_service_must_finish_by_break_but_exact_break_tie_is_allowed(self):
        self.task['service_seconds'] = 300
        accepted_at_tie = build_options(
            self.staff('on_shift', 8 * 3_600), self.locations,
            reachable_location_codes={'reception'}, simulation_time=9 * 3_600 + 55 * 60,
            staff_tasks=[self.task],
        )
        accepted_crossing_break = build_options(
            self.staff('on_shift', 8 * 3_600), self.locations,
            reachable_location_codes={'reception'}, simulation_time=9 * 3_600 + 56 * 60,
            staff_tasks=[self.task],
        )

        self.assertTrue(any(option.kind == 'task' and option.action == StaffWorkActionName.ACCEPT
                            for option in accepted_at_tie))
        self.assertFalse(any(option.kind == 'task' for option in accepted_crossing_break))


class ReceptionInquiryEligibilityTests(SimpleTestCase):
    def setUp(self):
        self.guest = PersonState(
            id='guest-1', name='Guest One', role='guest', age=32, gender='female',
            location_id='lounge', known_location_codes=['lounge', 'reception'],
            needs={'hunger': 0, 'thirst': 0, 'fatigue': 0, 'recreation': 0, 'danger': 0},
            traits={'composure': 0.5, 'risk_tolerance': 0.5,
                    'patience': 0.6, 'social_preference': 0.5},
        )
        self.locations = [
            {'id': 'lounge', 'name': 'Lounge', 'activities': [],
             'access_roles': ['guest', 'staff'], 'setting': 'communal'},
            {'id': 'reception', 'name': 'Reception', 'activities': [],
             'access_roles': ['guest', 'staff'], 'setting': 'quiet_public'},
        ]
        self.need = {
            'id': 'need-1', 'owner_id': 'guest-1', 'question_code': 'road_status',
            'status': 'open', 'trigger_event_sequence': 12,
            'reason': 'You learned the road was closed earlier and want the latest report.',
        }

    def options(self, person=None, need=None, reachable=None, reception_access=True,
                current_activity=None, reception_service_wait=None):
        locations = [dict(location) for location in self.locations]
        if not reception_access:
            locations[1]['access_roles'] = ['staff']
        return build_options(
            person or self.guest, locations,
            reachable_location_codes=(set(self.guest.known_location_codes)
                                      if reachable is None else reachable),
            simulation_time=18 * 3_600,
            reception_inquiry_need=self.need if need is None else need,
            reception_service_wait=reception_service_wait,
            current_activity=current_activity,
        )

    def test_owner_with_open_need_and_known_reachable_reception_can_ask(self):
        options = self.options()
        inquiries = [option for option in options if option.kind == 'reception_inquiry']

        self.assertEqual(len(inquiries), 1)
        self.assertEqual(inquiries[0].inquiry_id, 'need-1')
        self.assertEqual(inquiries[0].question_code, 'road_status')
        self.assertEqual(inquiries[0].target_location_id, 'reception')

    def test_inquiry_is_not_offered_when_its_owner_does_not_match(self):
        need = {**self.need, 'owner_id': 'guest-2'}

        options = self.options(need=need)

        self.assertFalse(any(option.kind == 'reception_inquiry' for option in options))

    def test_inquiry_is_not_offered_without_personal_reception_knowledge(self):
        guest = self.guest.model_copy(update={'known_location_codes': ['lounge']})

        options = self.options(person=guest)

        self.assertFalse(any(option.kind == 'reception_inquiry' for option in options))

    def test_inquiry_is_not_offered_when_reception_is_unreachable(self):
        options = self.options(reachable={'lounge'})

        self.assertFalse(any(option.kind == 'reception_inquiry' for option in options))

    def test_inquiry_is_not_offered_when_guest_lacks_access_to_reception(self):
        options = self.options(reception_access=False)

        self.assertFalse(any(option.kind == 'reception_inquiry' for option in options))

    def test_noninterruptible_activity_blocks_the_inquiry_option(self):
        guest = self.guest.model_copy(update={'activity_id': 'sleep-1'})
        activity = {
            'activity_id': 'sleep-1', 'activity_code': 'sleep', 'status': 'running',
            'stage': 'service', 'remaining_seconds': 600,
        }

        options = self.options(person=guest, current_activity=activity)

        self.assertFalse(any(option.kind == 'reception_inquiry' for option in options))

    def test_resolved_need_does_not_offer_a_duplicate_inquiry(self):
        need = {**self.need, 'status': 'answered'}

        options = self.options(need=need)

        self.assertFalse(any(option.kind == 'reception_inquiry' for option in options))

    def test_frozen_packet_keeps_the_owner_question_and_offered_query(self):
        packet = build_packet(
            'request-1', 18 * 3_600, self.guest, self.locations, [],
            reachable_location_codes={'lounge', 'reception'},
            reception_inquiry_need=self.need,
        )

        self.assertEqual(packet.reception_inquiry_need.id, 'need-1')
        self.assertIn('road was closed earlier', packet.reception_inquiry_need.reason)
        self.assertEqual(len(packet.options), 1)
        self.assertEqual(packet.options[0].kind, 'reception_inquiry')
        _, criteria = build_decision_body(packet, 'test-model')
        self.assertIn('ask at reception', criteria[packet.options[0].id].lower())
        self.assertIn('only after physical arrival', criteria[packet.options[0].id].lower())

    def test_only_request_owner_gets_wait_and_leave_choices_from_frozen_observation(self):
        wait = {
            'request_id': 'reception:000001', 'owner_id': 'guest-1',
            'question_code': 'road_status',
            'queued_at': 64_800, 'observed_busy': True,
            'observed_queue_ahead': 2, 'deadline_at': 70_000,
        }

        options = self.options(reception_service_wait=wait)
        service_choices = [item for item in options if item.kind == 'reception_service_wait']

        self.assertEqual({item.action for item in service_choices}, {
            ReceptionServiceWaitActionName.WAIT, ReceptionServiceWaitActionName.LEAVE,
        })
        self.assertTrue(all('2 people were ahead at arrival' in item.reason for item in service_choices))
        self.assertFalse(any('person' in item.reason.lower() for item in service_choices))

    def test_guest_cannot_receive_another_owners_wait_context(self):
        wait = {
            'request_id': 'reception:000001', 'owner_id': 'guest-2',
            'question_code': 'road_status',
            'queued_at': 64_800, 'observed_busy': False,
            'observed_queue_ahead': 0, 'deadline_at': 70_000,
        }

        options = self.options(reception_service_wait=wait)

        self.assertFalse(any(item.kind == 'reception_service_wait' for item in options))


class ReceptionEngineBoundaryTests(SimpleTestCase):
    def setUp(self):
        self.snapshot = {
            'simulation_time': 100,
            'people': [{
                'id': 'guest-1', 'role': 'guest', 'job_code': None,
                'party_code': None, 'staff_schedule_code': None, 'supervisor_id': None,
                'location_id': 'lounge', 'intention': None, 'traits': {'patience': 0.5},
                'needs': {'hunger': 0, 'thirst': 0, 'fatigue': 0, 'recreation': 0, 'danger': 0},
                'pressure_deferrals': {},
            }],
            'locations': [
                {'id': 'lounge', 'activities': [], 'capacities': {}, 'access_roles': ['guest'],
                 'sleeping_capacity': None},
                {'id': 'reception', 'activities': [], 'capacities': {}, 'access_roles': ['guest', 'staff'],
                 'sleeping_capacity': None},
            ],
            'connections': [], 'activities': [], 'scenario_events': [],
            'reception_service_requests': [],
        }

    def test_in_place_inquiry_emits_actual_arrival_without_a_service_code(self):
        self.snapshot['people'][0]['location_id'] = 'reception'
        self.snapshot['activities'] = [{
            'id': 1, 'person_id': 'guest-1', 'kind': 'reception_inquiry',
            'reception_inquiry_id': 'road-question-1', 'activity_code': '',
            'status': 'running', 'target_location_id': 'reception', 'route': [],
            'route_index': 0, 'stage': 'service', 'remaining_seconds': 0,
            'duration_seconds': 0, 'created_sequence': 1, 'started_at': 100,
            'due_at': 100, 'resource_requested_at': None, 'staff_task_id': None,
        }]

        result = advance_to_next_boundary(self.snapshot)

        arrival = next(item for item in result['events']
                       if item['kind'] == ReceptionServiceEventName.REQUEST_ARRIVED.value)
        self.assertEqual(arrival['time'], 100)
        self.assertEqual(arrival['inquiry_id'], 'road-question-1')
        self.assertEqual(result['activities'][0]['status'], 'complete')

    def test_queued_request_times_out_at_its_persisted_deadline(self):
        self.snapshot['people'][0]['location_id'] = 'reception'
        self.snapshot['reception_service_requests'] = [{
            'id': 'reception:000001', 'status': 'queued', 'deadline_at': 160,
            'requester_id': 'guest-1', 'task_id': None,
        }]

        result = advance_to_next_boundary(self.snapshot)

        timeout = next(item for item in result['events']
                       if item['kind'] == ReceptionServiceEventName.REQUEST_TIMED_OUT.value)
        self.assertEqual(timeout['time'], 160)
        self.assertEqual(result['simulation_time'], 160)


class ReceptionServiceJourneyTests(LegacyJointChoiceServiceTests, TestCase):
    @staticmethod
    def _create_pending_staff_room_offer(run, owner, room, *, start, suffix):
        sequence = (run.events.aggregate(value=Max("sequence"))["value"] or 0) + 1
        trigger = WorldEvent.objects.create(
            run=run, sequence=sequence, simulation_time=start,
            kind="staff_accommodation_policy_provided", actors=[owner.code],
            payload={"service": "staff_accommodation", "location_code": "reception"},
        )
        inquiry = ReceptionInquiryNeed.objects.create(
            run=run, requester=owner, code=f"{suffix}-inquiry",
            question_code="staff_accommodation", trigger_event=trigger, created_at=start,
        )
        delivered = WorldEvent.objects.create(
            run=run, sequence=sequence + 1, simulation_time=start,
            kind=ReceptionServiceEventName.RESPONSE_DELIVERED.value,
            actors=[owner.code], location=owner.location, causal_event_sequence=sequence,
            payload={"request_id": f"{suffix}-request", "inquiry_id": inquiry.code,
                     "response": {"result": "room_offered", "room_code": room.code}},
        )
        request = ReceptionServiceRequest.objects.create(
            run=run, inquiry=inquiry, code=f"{suffix}-request", sequence=sequence,
            queued_at=start - 30, deadline_at=start + 600,
            status=ReceptionServiceRequest.Status.DELIVERED,
            service_started_at=start - 10, response_delivered_at=start, closed_at=start,
            response={"result": "room_offered", "room_code": room.code},
            response_event=delivered, causal_event=trigger,
        )
        inquiry.status = ReceptionInquiryNeed.Status.ANSWERED
        inquiry.answered_at = start
        inquiry.resolved_by_request = request
        inquiry.save(update_fields=["status", "answered_at", "resolved_by_request"])
        return StaffRoomOffer.objects.create(
            run=run, code=f"room-offer:{suffix}", request=request, owner=owner, room=room,
            offered_at=start, expires_at=start + run.staff_room_offer_response_seconds,
            causal_event=delivered,
        )

    def test_expired_room_offer_records_owner_outcome_without_waking_sleeping_owner(self):
        run = Run.objects.create(
            simulation_time=100, status=Run.Status.RUNNING, seed=202612140,
            provider="scripted", staff_room_offer_response_seconds=60,
        )
        lobby = Location.objects.create(
            run=run, code="lobby", name="Lobby", x=0, y=0,
        )
        offered_room = Location.objects.create(
            run=run, code="offered-staff-room", name="Offered Staff Room", x=10, y=0,
            sleeping_capacity=1,
        )
        sleeping_room = Location.objects.create(
            run=run, code="occupied-staff-room", name="Occupied Staff Room", x=20, y=0,
            activities=["sleep"], capacities={"sleep": 1}, access_roles=["staff"],
            party_code="", setting="private", occupant_capacity=1, sleeping_capacity=1,
        )
        owner = Person.objects.create(
            run=run, code="staff-owner", name="Staff Owner", role=Person.Role.STAFF,
            job_code=StaffJobName.HOTEL_MANAGER.value,
            staff_schedule_code=StaffScheduleName.DAY_MANAGER.value,
            age=40, gender="female", location=sleeping_room,
        )
        bystander = Person.objects.create(
            run=run, code="staff-bystander", name="Staff Bystander", role=Person.Role.STAFF,
            job_code=StaffJobName.COOK.value,
            staff_schedule_code=StaffScheduleName.DAY_COOK_EARLY.value,
            supervisor=owner, age=30, gender="male", location=lobby,
        )
        allocation_event = WorldEvent.objects.create(
            run=run, sequence=1, simulation_time=100, kind="staff_room_allocated",
            actors=[owner.code], location=sleeping_room,
            payload={"room_code": sleeping_room.code},
        )
        StaffRoomAllocation.objects.create(
            run=run, person=owner, room=sleeping_room,
            allocated_at=100, causal_event=allocation_event,
        )
        sleeping_activity = Activity.objects.create(
            run=run, person=owner, kind=ActivityKindName.PERSONAL_ACTIVITY.value,
            activity_code="sleep", status=Activity.Status.RUNNING,
            origin=sleeping_room, target=sleeping_room, route=[], route_index=0,
            stage=ActivityStageName.SERVICE.value, created_sequence=1,
            started_at=100, due_at=1_000, duration_seconds=900, remaining_seconds=900,
            open_token=owner.code,
        )
        # Exercise a stale pending offer alongside a separate room grant and live sleep.
        offer = self._create_pending_staff_room_offer(
            run, owner, offered_room, start=100, suffix="passive-expiry",
        )
        self.assertEqual(offer.expires_at, 160)

        with patch("world.services._scenario_event_schedule", return_value=([], None)):
            advance_run(run)

        run.refresh_from_db()
        offer.refresh_from_db()
        sleeping_activity.refresh_from_db()
        self.assertEqual(run.simulation_time, offer.expires_at)
        self.assertEqual(offer.status, StaffRoomOffer.Status.EXPIRED)
        self.assertIsNone(offer.responded_at)
        expiry = run.events.get(kind="staff_room_offer_expired")
        self.assertEqual(expiry.simulation_time, offer.expires_at)
        self.assertEqual(expiry.actors, [])
        self.assertIsNone(expiry.location_id)
        self.assertNotIn("offer_id", expiry.payload)
        self.assertNotIn("room_code", expiry.payload)
        evidence = Evidence.objects.get(
            run=run, owner=owner, event=expiry, subject_code=offer.code,
            predicate="staff_accommodation_outcome",
        )
        self.assertEqual(evidence.value, {"offer_id": offer.code, "outcome": "no_response"})
        self.assertFalse(Evidence.objects.filter(run=run, owner=bystander, event=expiry).exists())
        self.assertFalse(StaffRoomAllocation.objects.filter(run=run, room=offered_room).exists())
        self.assertFalse(DecisionRequest.objects.filter(
            boundary__run=run, person__in=[owner, bystander],
        ).exists())
        self.assertEqual(sleeping_activity.status, Activity.Status.RUNNING)
        self.assertEqual(sleeping_activity.remaining_seconds, 840)
        self.assertIsNone(sleeping_activity.interrupted_at)

        replay = advance_to_next_boundary(_snapshot(run))
        self.assertFalse(any(item["kind"] == "staff_room_offer_expired"
                             for item in replay["events"]))
        self.assertEqual(run.events.filter(kind="staff_room_offer_expired").count(), 1)
    def test_room_offer_expiry_at_persisted_observation_cap_waits_for_resume(self):
        end = 160
        run = Run.objects.create(
            simulation_time=100, status=Run.Status.RUNNING, seed=202612141,
            provider="scripted", observation_end_seconds=end,
            staff_room_offer_response_seconds=60,
        )
        lobby = Location.objects.create(run=run, code="lobby", name="Lobby", x=0, y=0)
        room = Location.objects.create(
            run=run, code="staff-room", name="Staff Room", x=10, y=0,
            sleeping_capacity=1,
        )
        owner = Person.objects.create(
            run=run, code="staff-owner", name="Staff Owner", role=Person.Role.STAFF,
            job_code=StaffJobName.HOTEL_MANAGER.value,
            staff_schedule_code=StaffScheduleName.DAY_MANAGER.value,
            age=40, gender="female", location=lobby,
        )
        offer = self._create_pending_staff_room_offer(
            run, owner, room, start=100, suffix="persisted-cap-expiry",
        )

        with patch("world.services._scenario_event_schedule", return_value=([], None)):
            stopped = advance_run(run)

        run.refresh_from_db()
        offer.refresh_from_db()
        self.assertTrue(stopped["observation_window_ended"])
        self.assertEqual(run.simulation_time, end)
        self.assertEqual(run.status, Run.Status.PAUSED)
        self.assertEqual(offer.status, StaffRoomOffer.Status.PENDING)
        self.assertFalse(run.events.filter(kind="staff_room_offer_expired").exists())

        continue_run(run, observation_end_seconds=None)
        run.refresh_from_db()
        self.assertEqual(run.observation_boundary_pending_at, end)
        with patch("world.services._scenario_event_schedule", return_value=([], None)):
            advance_run(run)

        run.refresh_from_db()
        offer.refresh_from_db()
        expiry = run.events.get(kind="staff_room_offer_expired")
        self.assertEqual(expiry.simulation_time, end)
        self.assertEqual(run.events.filter(kind="staff_room_offer_expired").count(), 1)
        self.assertEqual(offer.status, StaffRoomOffer.Status.EXPIRED)
        self.assertIsNone(offer.responded_at)
        self.assertIsNone(run.observation_boundary_pending_at)
        replay = advance_to_next_boundary(_snapshot(run))
        self.assertFalse(any(item["kind"] == "staff_room_offer_expired"
                             for item in replay["events"]))
    def test_owner_can_decline_a_room_offer_without_creating_an_allocation(self):
        run = create_storm_hotel_run(person_count=12, seed=202612135, provider="scripted")
        start = 20 * 3_600
        run.simulation_time = start
        run.save(update_fields=["simulation_time"])
        owner = run.people.get(code="staff-cook-1")
        room = run.locations.filter(sleeping_capacity__isnull=False, party_code="").first()
        self.assertIsNotNone(room)
        offer = self._create_pending_staff_room_offer(run, owner, room, start=start,
                                                      suffix="decline-room")

        boundary = freeze_decisions(run, person_codes=[owner.code])
        decision = boundary.decisions.get(person=owner)
        self.assertEqual(decision.packet["staff_room_offer"]["expires_at"], offer.expires_at)
        option = next(item for item in decision.packet["options"]
                      if item.get("kind") == "staff_room_offer" and item.get("action") == "decline")
        decision.answer = {"option_id": option["id"], "provider": "scripted", "model": "decline-test"}
        decision.status = DecisionRequest.Status.ANSWERED
        decision.save(update_fields=["answer", "status"])

        _apply_boundary(boundary.pk)

        offer.refresh_from_db()
        self.assertEqual(offer.status, StaffRoomOffer.Status.DECLINED)
        self.assertEqual(offer.responded_at, start)
        self.assertFalse(StaffRoomAllocation.objects.filter(run=run, person=owner).exists())
        outcome = run.events.get(kind="staff_room_offer_declined", payload__offer_id=offer.code)
        self.assertTrue(Evidence.objects.filter(
            run=run, owner=owner, event=outcome, subject_code=offer.code,
            predicate="staff_accommodation_outcome", value__outcome="declined",
        ).exists())

    def test_room_offer_frozen_before_cancellation_cannot_be_applied(self):
        run = create_storm_hotel_run(person_count=12, seed=202612136, provider="scripted")
        start = 20 * 3_600
        run.simulation_time = start
        run.save(update_fields=["simulation_time"])
        owner = run.people.get(code="staff-cook-1")
        room = run.locations.filter(sleeping_capacity__isnull=False, party_code="").first()
        self.assertIsNotNone(room)
        offer = self._create_pending_staff_room_offer(run, owner, room, start=start,
                                                      suffix="stale-room")
        boundary = freeze_decisions(run, person_codes=[owner.code])
        decision = boundary.decisions.get(person=owner)
        option = next(item for item in decision.packet["options"]
                      if item.get("kind") == "staff_room_offer" and item.get("action") == "accept")
        decision.answer = {"option_id": option["id"], "provider": "scripted", "model": "stale-test"}
        decision.status = DecisionRequest.Status.ANSWERED
        decision.save(update_fields=["answer", "status"])
        offer.status = StaffRoomOffer.Status.DECLINED
        offer.responded_at = start
        offer.save(update_fields=["status", "responded_at"])

        with self.assertRaises(DecisionError) as error:
            _apply_boundary(boundary.pk)

        self.assertEqual(error.exception.code, "stale_staff_room_offer")
        self.assertFalse(StaffRoomAllocation.objects.filter(run=run, person=owner).exists())

    def test_frozen_room_offer_response_is_stale_at_its_exact_deadline(self):
        run = create_storm_hotel_run(person_count=12, seed=202612139, provider="scripted")
        start = 20 * 3_600
        run.simulation_time = start
        run.staff_room_offer_response_seconds = 60
        run.save(update_fields=["simulation_time", "staff_room_offer_response_seconds"])
        owner = run.people.get(code="staff-cook-1")
        room = run.locations.filter(sleeping_capacity__isnull=False, party_code="").first()
        offer = self._create_pending_staff_room_offer(run, owner, room, start=start,
                                                      suffix="deadline-stale")
        boundary = freeze_decisions(run, person_codes=[owner.code])
        decision = boundary.decisions.get(person=owner)
        option = next(item for item in decision.packet["options"]
                      if item.get("kind") == "staff_room_offer" and item.get("action") == "accept")
        decision.answer = {"option_id": option["id"], "provider": "scripted", "model": "deadline-test"}
        decision.status = DecisionRequest.Status.ANSWERED
        decision.save(update_fields=["answer", "status"])
        run.simulation_time = offer.expires_at
        run.save(update_fields=["simulation_time"])

        with self.assertRaises(DecisionError) as error:
            _apply_boundary(boundary.pk)

        self.assertEqual(error.exception.code, "stale_staff_room_offer")
        offer.refresh_from_db()
        self.assertEqual(offer.status, StaffRoomOffer.Status.PENDING)
        self.assertIsNone(offer.responded_at)
        self.assertFalse(StaffRoomAllocation.objects.filter(run=run, person=owner).exists())

    def test_simultaneous_acceptances_for_the_last_room_grant_it_to_only_one_owner(self):
        run = create_storm_hotel_run(person_count=12, seed=202612137, provider="scripted")
        start = 20 * 3_600
        run.simulation_time = start
        run.save(update_fields=["simulation_time"])
        first_owner = run.people.get(code="staff-cook-1")
        second_owner = run.people.get(code="staff-cook-2")
        room = run.locations.filter(sleeping_capacity__isnull=False, party_code="").first()
        self.assertIsNotNone(room)
        offers = [
            self._create_pending_staff_room_offer(run, owner, room, start=start, suffix=suffix)
            for owner, suffix in ((first_owner, "last-room-first"),
                                  (second_owner, "last-room-second"))
        ]

        boundary = freeze_decisions(run, person_codes=[first_owner.code, second_owner.code])
        for decision in boundary.decisions.select_related("person").all():
            option = next(item for item in decision.packet["options"]
                          if item.get("kind") == "staff_room_offer" and item.get("action") == "accept")
            decision.answer = {"option_id": option["id"], "provider": "scripted",
                               "model": "last-room-test"}
            decision.status = DecisionRequest.Status.ANSWERED
            decision.save(update_fields=["answer", "status"])

        _apply_boundary(boundary.pk)

        for offer in offers:
            offer.refresh_from_db()
        self.assertEqual(
            sorted(offer.status for offer in offers),
            sorted([StaffRoomOffer.Status.ACCEPTED, StaffRoomOffer.Status.UNAVAILABLE]),
        )
        allocations = StaffRoomAllocation.objects.filter(run=run, room=room)
        self.assertEqual(allocations.count(), 1)
        self.assertEqual(allocations.get().person_id,
                         next(offer.owner_id for offer in offers
                              if offer.status == StaffRoomOffer.Status.ACCEPTED))

    def test_off_shift_staff_may_choose_a_grounded_accommodation_request(self):
        run = create_storm_hotel_run(person_count=12, seed=202612132, provider="scripted")
        run.simulation_time = 20 * 3_600
        run.save(update_fields=["simulation_time"])
        requester = run.people.get(code="staff-cook-1")
        requester.fatigue = 0.8
        requester.save(update_fields=["fatigue"])

        boundary = freeze_decisions(run, person_codes=[requester.code])

        self.assertIsNotNone(boundary)
        decision = boundary.decisions.get(person=requester)
        self.assertTrue(any(
            item["predicate"] == "staff_accommodation_policy"
            and item["subject_id"] == "hotel" for item in decision.packet["known_evidence"]
        ))
        request_option = next(option for option in decision.packet["options"]
                              if option.get("kind") == "staff_accommodation_request")
        self.assertNotIn("room_code", request_option)
        self.assertNotIn("each current holder", request_option["reason"])
        decision.answer = {"option_id": request_option["id"], "provider": "scripted",
                           "model": "staff-accommodation-test"}
        decision.status = DecisionRequest.Status.ANSWERED
        decision.save(update_fields=["answer", "status"])

        _apply_boundary(boundary.pk)

        inquiry = ReceptionInquiryNeed.objects.get(run=run, requester=requester)
        travel = Activity.objects.get(run=run, person=requester, reception_inquiry=inquiry)
        self.assertEqual(inquiry.question_code, "staff_accommodation")
        self.assertEqual(travel.target.code, "reception")
        self.assertGreater(sum(segment["seconds"] for segment in travel.route), 0)

        for _ in range(len(travel.route) + 1):
            if ReceptionServiceRequest.objects.filter(run=run, inquiry=inquiry).exists():
                break
            advance_run(run)
            run.refresh_from_db()
            requester.refresh_from_db()
            travel.refresh_from_db()

        self.assertTrue(
            ReceptionServiceRequest.objects.filter(run=run, inquiry=inquiry).exists(),
            f"staff arrival did not reach reception: time={run.simulation_time}, "
            f"location={requester.location.code}, activity={travel.status}/{travel.stage}/{travel.route_index}",
        )
        service_request = ReceptionServiceRequest.objects.get(run=run, inquiry=inquiry)
        self.assertEqual(service_request.status, ReceptionServiceRequest.Status.QUEUED)
        self.assertEqual(requester.location.code, "reception")
        self.assertTrue(run.events.filter(
            kind=ReceptionServiceEventName.REQUEST_ARRIVED.value,
            payload__inquiry_id=inquiry.code,
        ).exists())

    def test_reception_records_private_no_room_response_when_inventory_is_exhausted(self):
        start = 8 * 3_600
        run = Run.objects.create(seed=202612134, simulation_time=start, provider="scripted")
        reception = Location.objects.create(
            run=run, code="reception", name="Reception", x=0, y=0,
            access_roles=["guest", "staff"],
        )
        manager = Person.objects.create(
            run=run, code="manager", name="Manager", role=Person.Role.STAFF,
            job_code=StaffJobName.HOTEL_MANAGER.value,
            staff_schedule_code=StaffScheduleName.DAY_MANAGER.value,
            age=40, gender="female", location=reception, known_location_codes=["reception"],
        )
        receptionist = Person.objects.create(
            run=run, code="receptionist", name="Receptionist", role=Person.Role.STAFF,
            job_code=StaffJobName.RECEPTIONIST.value,
            staff_schedule_code=StaffScheduleName.DAY_RECEPTIONIST.value,
            supervisor=manager, age=32, gender="male", location=reception,
            known_location_codes=["reception"],
        )
        requester = Person.objects.create(
            run=run, code="night-security", name="Night Security", role=Person.Role.STAFF,
            job_code=StaffJobName.SECURITY_OFFICER.value,
            staff_schedule_code=StaffScheduleName.OVERNIGHT_SECURITY.value,
            supervisor=manager, age=30, gender="nonbinary", location=reception,
            known_location_codes=["reception"], fatigue=0.8,
        )
        trigger = WorldEvent.objects.create(
            run=run, sequence=1, simulation_time=start,
            kind="staff_accommodation_policy_provided", actors=[requester.code],
            payload={"service": "staff_accommodation", "location_code": "reception"},
        )
        inquiry = ReceptionInquiryNeed.objects.create(
            run=run, requester=requester, code="no-room-inquiry",
            question_code="staff_accommodation", trigger_event=trigger, created_at=start,
        )
        task = StaffTask.objects.create(
            run=run, code="no-room-service-task", template_code=StaffWorkName.RECEPTION_SERVICE.value,
            status=StaffTask.Status.CLAIMED, target=reception, available_at=start,
            expires_at=start + 900, owner=receptionist, causal_event=trigger,
        )
        request = ReceptionServiceRequest.objects.create(
            run=run, inquiry=inquiry, code="no-room-service-request", sequence=1,
            queued_at=start - 30, deadline_at=start + 600,
            status=ReceptionServiceRequest.Status.IN_SERVICE, service_task=task,
            service_started_at=start, causal_event=trigger,
        )
        Activity.objects.create(
            run=run, person=receptionist, kind=ActivityKindName.STAFF_WORK.value,
            activity_code=StaffWorkName.RECEPTION_SERVICE.value, staff_task=task,
            status=Activity.Status.RUNNING, origin=reception, target=reception, route=[], route_index=0,
            stage=ActivityStageName.SERVICE.value, created_sequence=1, started_at=start,
            due_at=start + 30, duration_seconds=30, remaining_seconds=30,
            open_token=receptionist.code,
        )

        advance_run(run)

        request.refresh_from_db()
        inquiry.refresh_from_db()
        self.assertEqual(request.status, ReceptionServiceRequest.Status.DELIVERED)
        self.assertEqual(request.response["result"], "no_room_available")
        self.assertEqual(inquiry.status, ReceptionInquiryNeed.Status.ANSWERED)
        self.assertFalse(StaffRoomOffer.objects.filter(request=request).exists())
        self.assertTrue(Evidence.objects.filter(
            run=run, owner=requester, event=request.response_event,
            predicate="reception_service_response", value=request.response,
        ).exists())
        self.assertFalse(Evidence.objects.filter(
            run=run, owner=manager, event=request.response_event,
            predicate="reception_service_response",
        ).exists())

    def test_supervisor_does_not_offer_reception_work_that_crosses_report_break(self):
        start = 9 * 3600 + 58 * 60 - 5
        run = Run.objects.create(simulation_time=start, provider="scripted")
        reception = Location.objects.create(
            run=run, code="reception", name="Reception", x=0, y=0,
            access_roles=["guest", "staff"],
        )
        manager = Person.objects.create(
            run=run, code="manager", name="Manager", role="staff", job_code="hotel_manager",
            staff_schedule_code="day_manager", age=40, gender="female", location=reception,
            known_location_codes=["reception"],
        )
        Person.objects.create(
            run=run, code="receptionist", name="Receptionist", role="staff",
            job_code="receptionist", staff_schedule_code="day_receptionist", supervisor=manager,
            age=30, gender="male", location=reception, known_location_codes=["reception"],
        )
        guest = Person.objects.create(
            run=run, code="guest", name="Guest", role="guest", age=40, gender="female",
            location=reception, known_location_codes=["reception"], traits={"patience": 0.9},
        )
        trigger = WorldEvent.objects.create(
            run=run, sequence=1, simulation_time=start,
            kind="reception_inquiry_prompt_injected", actors=[guest.code], location=reception,
        )
        need = ReceptionInquiryNeed.objects.create(
            run=run, requester=guest, code="break-edge-request", question_code="road_status",
            trigger_event=trigger, created_at=start,
        )
        request = ReceptionServiceRequest.objects.create(
            run=run, inquiry=need, code="break-edge-request", sequence=1,
            queued_at=start, deadline_at=start + 600, causal_event=trigger,
        )
        _ensure_front_reception_service_task(run, reception)

        staff_room = Location.objects.create(
            run=run, code="staff-room", name="Staff room", x=10, y=0,
            activities=["drink_water"], capacities={"drink_water": 12},
            access_roles=["staff"], setting="staff_only",
        )
        Connection.objects.create(run=run, origin=staff_room, destination=reception, travel_seconds=30)
        Connection.objects.create(run=run, origin=reception, destination=staff_room, travel_seconds=30)
        manager.location = staff_room
        manager.known_location_codes = ["reception", "staff-room"]
        manager.thirst = 0.26
        manager.save(update_fields=["location", "known_location_codes", "thirst"])
        Activity.objects.create(
            run=run, person=manager, kind="pursue_activity", activity_code="drink_water",
            status="running", origin=staff_room, target=staff_room, route=[], route_index=0,
            stage="service", created_sequence=1, started_at=start, due_at=start + 5,
            duration_seconds=5, remaining_seconds=5, open_token=manager.code,
        )

        advance_run(run)

        request.refresh_from_db()
        decision_rows = DecisionRequest.objects.filter(
            boundary__run=run, person=manager,
            boundary__simulation_time=9 * 3600 + 58 * 60,
        )
        self.assertFalse(any(
            option.get("task_id") == request.service_task.code and option.get("action") == "offer"
            for decision in decision_rows for option in decision.packet["options"]
        ))

    def test_frozen_reception_acceptance_cannot_cross_the_receptionist_break(self):
        start = 9 * 3_600 + 55 * 60
        run = Run.objects.create(seed=202612145, simulation_time=start, provider="scripted")
        reception = Location.objects.create(
            run=run, code="reception", name="Reception", x=0, y=0,
            access_roles=["guest", "staff"],
        )
        manager = Person.objects.create(
            run=run, code="manager", name="Manager", role=Person.Role.STAFF,
            job_code=StaffJobName.HOTEL_MANAGER.value,
            staff_schedule_code=StaffScheduleName.DAY_MANAGER.value,
            age=40, gender="female", location=reception, known_location_codes=["reception"],
        )
        receptionist = Person.objects.create(
            run=run, code="receptionist", name="Receptionist", role=Person.Role.STAFF,
            job_code=StaffJobName.RECEPTIONIST.value,
            staff_schedule_code=StaffScheduleName.DAY_RECEPTIONIST.value,
            supervisor=manager, age=30, gender="female", location=reception,
            known_location_codes=["reception"],
        )
        guest = Person.objects.create(
            run=run, code="guest", name="Guest", role=Person.Role.GUEST,
            age=30, gender="male", location=reception,
            known_location_codes=["reception"], traits={"patience": 0.9},
        )
        trigger = WorldEvent.objects.create(
            run=run, sequence=1, simulation_time=start,
            kind="reception_inquiry_prompt_injected", actors=[guest.code], location=reception,
        )
        inquiry = ReceptionInquiryNeed.objects.create(
            run=run, requester=guest, code="break-edge-request",
            question_code="road_status", trigger_event=trigger, created_at=start,
        )
        service_request = ReceptionServiceRequest.objects.create(
            run=run, inquiry=inquiry, code="break-edge-request", sequence=1,
            queued_at=start, deadline_at=10 * 3_600 + 600, causal_event=trigger,
        )
        _ensure_front_reception_service_task(run, reception)
        service_request.refresh_from_db()
        task = service_request.service_task

        boundary = freeze_decisions(run, person_codes=[receptionist.code])
        decision = boundary.decisions.get(person=receptionist)
        accepted = next(option for option in decision.packet["options"]
                        if option.get("task_id") == task.code and option.get("action") == "accept")
        self.assertTrue(StaffWorkOption.model_validate(accepted).commitment
                        == StaffWorkCommitmentName.SHIFT_DUTY)
        decision.answer = {"option_id": accepted["id"]}
        decision.status = DecisionRequest.Status.ANSWERED
        decision.save(update_fields=["answer", "status"])
        run.simulation_time = start + 60
        run.save(update_fields=["simulation_time"])

        _apply_boundary(boundary.pk)

        task.refresh_from_db()
        self.assertEqual(task.status, StaffTask.Status.AVAILABLE)
        self.assertIsNone(task.owner_id)
        self.assertFalse(task.activities.exists())
        conflict = run.events.get(
            kind=StaffWorkEventName.CLAIM_CONFLICT.value,
            payload__task_id=task.code,
            payload__task_action="accept",
        )
        self.assertEqual(conflict.payload["conflict_reason"],
                         StaffTaskOfferConflictName.INSUFFICIENT_SHIFT_TIME.value)

    def test_supervisor_offer_uses_receptionist_route_and_stale_accept_rechecks_deadline(self):
        start = 9 * 3_600
        run = Run.objects.create(seed=202612130, simulation_time=start, provider="scripted")
        reception = Location.objects.create(
            run=run, code="reception", name="Reception", floor=0, x=0, y=0,
            access_roles=["guest", "staff"],
        )
        lobby = Location.objects.create(
            run=run, code="lobby", name="Lobby", floor=0, x=10, y=0,
            access_roles=["guest", "staff"],
        )
        Connection.objects.create(run=run, origin=reception, destination=lobby, travel_seconds=30)
        Connection.objects.create(run=run, origin=lobby, destination=reception, travel_seconds=30)
        manager = Person.objects.create(
            run=run, code="manager", name="Manager", role="staff", job_code="hotel_manager",
            staff_schedule_code="day_manager", age=40, gender="female", location=reception,
            known_location_codes=["reception", "lobby"],
        )
        receptionist = Person.objects.create(
            run=run, code="receptionist", name="Receptionist", role="staff",
            job_code="receptionist", staff_schedule_code="day_receptionist", supervisor=manager,
            age=30, gender="male", location=lobby,
            known_location_codes=["reception", "lobby"],
        )
        guest = Person.objects.create(
            run=run, code="guest", name="Guest", role="guest", age=30, gender="female",
            location=reception, known_location_codes=["reception"], traits={"patience": 0.9},
        )
        trigger = WorldEvent.objects.create(
            run=run, sequence=1, simulation_time=start,
            kind="reception_inquiry_prompt_injected", actors=[guest.code], location=reception,
        )
        inquiry = ReceptionInquiryNeed.objects.create(
            run=run, requester=guest, code="deadline-offer", question_code="road_status",
            trigger_event=trigger, created_at=start,
        )
        service_request = ReceptionServiceRequest.objects.create(
            run=run, inquiry=inquiry, code="deadline-offer", sequence=1,
            queued_at=start, deadline_at=start + 10, causal_event=trigger,
        )
        _ensure_front_reception_service_task(run, reception)
        service_request.refresh_from_db()
        task = service_request.service_task

        manager_boundary = freeze_decisions(run, person_codes=[manager.code])
        manager_decision = (manager_boundary.decisions.filter(person=manager).first()
                            if manager_boundary is not None else None)
        manager_options = manager_decision.packet["options"] if manager_decision else []
        self.assertFalse(any(option.get("task_id") == task.code and option.get("action") == "offer"
                             for option in manager_options))

        receptionist.location = reception
        receptionist.save(update_fields=["location"])
        service_request.deadline_at = start + 600
        service_request.save(update_fields=["deadline_at"])
        offer_boundary = freeze_decisions(run, person_codes=[manager.code])
        offer_decision = offer_boundary.decisions.get(person=manager)
        offer_option = next(option for option in offer_decision.packet["options"]
                            if option.get("task_id") == task.code and option.get("action") == "offer")
        offer_decision.answer = {"option_id": offer_option["id"]}
        offer_decision.status = DecisionRequest.Status.ANSWERED
        offer_decision.save(update_fields=["answer", "status"])
        _apply_boundary(offer_boundary.pk)

        response_boundary = freeze_decisions(run, person_codes=[receptionist.code])
        response_decision = response_boundary.decisions.get(person=receptionist)
        accept_option = next(option for option in response_decision.packet["options"]
                             if option.get("task_id") == task.code and option.get("action") == "accept")
        receptionist.location = lobby
        receptionist.save(update_fields=["location"])
        service_request.deadline_at = start + 10
        service_request.save(update_fields=["deadline_at"])
        response_decision.answer = {"option_id": accept_option["id"]}
        response_decision.status = DecisionRequest.Status.ANSWERED
        response_decision.save(update_fields=["answer", "status"])

        _apply_boundary(response_boundary.pk)

        task.refresh_from_db()
        self.assertEqual(task.status, StaffTask.Status.OFFERED)
        self.assertIsNone(task.owner_id)
        conflict = run.events.get(
            kind=StaffWorkEventName.CLAIM_CONFLICT.value,
            payload__task_id=task.code,
            payload__task_action="accept",
        )
        self.assertEqual(conflict.payload["conflict_reason"], "task_unavailable")

    def test_staff_cannot_claim_a_request_they_cannot_reach_before_deadline(self):
        run = create_storm_hotel_run(person_count=13, seed=202612128, provider='scripted')
        run.simulation_time = 9 * 3_600
        run.save(update_fields=['simulation_time'])
        guest = run.people.get(code='guest-001')
        trigger = WorldEvent.objects.create(
            run=run, sequence=(run.events.aggregate(value=Max('sequence'))['value'] or 0) + 1,
            simulation_time=run.simulation_time,
            kind='reception_inquiry_prompt_injected', actors=[guest.code],
            location=run.locations.get(code='reception'),
        )
        inquiry = ReceptionInquiryNeed.objects.create(
            run=run, requester=guest, code='road-question-short-deadline',
            question_code='road_status', trigger_event=trigger, created_at=run.simulation_time,
        )
        request = ReceptionServiceRequest.objects.create(
            run=run, inquiry=inquiry, code='reception-short-deadline', sequence=1,
            queued_at=run.simulation_time, deadline_at=run.simulation_time + 10,
            causal_event=trigger,
        )
        receptionist = run.people.get(code='staff-reception')
        receptionist.location = run.locations.get(code='lobby')
        receptionist.known_location_codes = ['lobby', 'reception']
        receptionist.save(update_fields=['location', 'known_location_codes'])
        _ensure_front_reception_service_task(run, run.locations.get(code='reception'))
        request.refresh_from_db()

        boundary = freeze_decisions(run, person_codes=[receptionist.code])

        decision = boundary.decisions.filter(person=receptionist).first() if boundary else None
        options = decision.packet['options'] if decision else []
        self.assertFalse(any(option.get('task_id') == request.service_task.code
                             for option in options))

    def answer_boundary(self, boundary, *, guest_action=None, accept_reception=True):
        for decision in boundary.decisions.select_related('person').order_by('person__code'):
            options = decision.packet['options']
            if decision.person.role == Person.Role.GUEST and guest_action is not None:
                selected = next(option for option in options
                                if option.get('kind') == 'reception_service_wait'
                                and option['action'] == guest_action)
            elif decision.person.role == Person.Role.STAFF:
                service_option = next((option for option in options
                                       if option.get('kind') == 'task'
                                       and option.get('task_code') == StaffWorkName.RECEPTION_SERVICE.value
                                       and option.get('action') == 'accept'), None)
                selected = (service_option if service_option is not None and accept_reception else
                            next((option for option in options if option.get('kind') != 'task'), options[0]))
            else:
                selected = options[0]
            decision.answer = {'option_id': selected['id'], 'provider': 'scripted',
                               'model': 'reception-journey-test'}
            decision.status = DecisionRequest.Status.ANSWERED
            decision.save(update_fields=['answer', 'status'])
        return _apply_boundary(boundary.pk)

    def test_seeded_inquiry_reaches_queue_service_and_owner_delivery(self):
        run = create_storm_hotel_run(person_count=12, seed=202612120, provider='scripted',
                                     scenario=INJECTED_RECEPTION_INQUIRY_SCENARIO)
        run.simulation_time = 20 * 3_600 - 1
        run.reception_service_seconds = 30
        run.save(update_fields=['simulation_time', 'reception_service_seconds'])
        guest = run.people.get(code='guest-001')
        advance_run(run)
        inquiry = run.reception_inquiries.get(requester=guest)
        first = Boundary.objects.filter(run=run).order_by('-sequence').first()
        guest_prompt = first.decisions.get(person=guest).packet
        self.assertNotIn('response', guest_prompt['reception_inquiry_need'])
        self.assertTrue(all('response' not in option and 'answer' not in option
                            for option in guest_prompt['options']))
        for first_request in first.decisions.select_related('person').all():
            options = first_request.packet['options']
            inquiry_option = next((option for option in options
                                   if option['kind'] == 'reception_inquiry'), None)
            selected = inquiry_option if first_request.person_id == guest.pk and inquiry_option else options[0]
            first_request.answer = {'option_id': selected['id'], 'provider': 'scripted',
                                    'model': 'reception-journey-test'}
            first_request.status = DecisionRequest.Status.ANSWERED
            first_request.save(update_fields=['answer', 'status'])
        _apply_boundary(first.pk)

        service_request = None
        for _ in range(16):
            advance_run(run)
            service_request = run.reception_service_requests.filter(inquiry=inquiry).first()
            if service_request:
                break
            pending = Boundary.objects.filter(run=run).order_by('-sequence').first()
            if pending and pending.status not in (Boundary.Status.APPLIED, Boundary.Status.STALE):
                self.answer_boundary(pending)
        self.assertIsNotNone(service_request, 'physical arrival should create a queued service request')
        self.assertEqual(service_request.status, ReceptionServiceRequest.Status.QUEUED)
        self.assertEqual(service_request.observed_queue_ahead, 0)
        self.assertIsNotNone(service_request.service_task_id)
        queue_boundary = Boundary.objects.filter(run=run).order_by('-sequence').first()
        queue_packet = queue_boundary.decisions.get(person=guest).packet
        self.assertEqual(
            [option['id'] for option in queue_packet['options']],
            [f'reception-service:{service_request.code}:wait',
             f'reception-service:{service_request.code}:leave'],
        )
        self.answer_boundary(queue_boundary, guest_action=ReceptionServiceWaitActionName.WAIT.value)
        wait_decision = queue_boundary.decisions.get(person=guest)
        wait_event = run.events.get(
            kind=ReceptionServiceEventName.WAIT_SELECTED.value,
            payload__request_id=service_request.code,
        )
        self.assertEqual(wait_event.actors, [guest.code])
        self.assertEqual(wait_event.causal_event_sequence, service_request.causal_event.sequence)
        self.assertEqual(wait_event.causal_decision_id, wait_decision.pk)
        self.assertEqual(wait_event.payload, {
            'request_id': service_request.code,
            'action': ReceptionServiceWaitActionName.WAIT.value,
            'deadline_at': service_request.deadline_at,
        })
        applied_wait = run.events.get(causal_decision=wait_decision, kind='decision_applied')
        self.assertLess(wait_event.sequence, applied_wait.sequence)

        run.refresh_from_db()
        for _ in range(12):
            advance_run(run)
            service_request.refresh_from_db()
            if service_request.status == ReceptionServiceRequest.Status.IN_SERVICE:
                break
            pending = Boundary.objects.filter(run=run).order_by('-sequence').first()
            if pending and pending.status not in (Boundary.Status.APPLIED, Boundary.Status.STALE):
                self.answer_boundary(pending)
        self.assertEqual(service_request.status, ReceptionServiceRequest.Status.IN_SERVICE)

        engine_results = []
        original_engine_advance = advance_to_next_boundary

        def capture_engine_result(snapshot, **kwargs):
            result = original_engine_advance(snapshot, **kwargs)
            engine_results.append(result)
            return result

        with patch('world.services.advance_to_next_boundary', side_effect=capture_engine_result):
            for _ in range(12):
                advance_run(run)
                service_request.refresh_from_db()
                if service_request.status == ReceptionServiceRequest.Status.DELIVERED:
                    break
                pending = Boundary.objects.filter(run=run).order_by('-sequence').first()
                if pending and pending.status not in (Boundary.Status.APPLIED, Boundary.Status.STALE):
                    self.answer_boundary(pending)
        service_request.refresh_from_db()
        inquiry.refresh_from_db()
        self.assertEqual(service_request.status, ReceptionServiceRequest.Status.DELIVERED)
        self.assertEqual(inquiry.status, ReceptionInquiryNeed.Status.ANSWERED)
        self.assertEqual(service_request.response['result'], 'reported_status')
        self.assertIsNotNone(service_request.source_evidence_id)
        self.assertEqual(service_request.response['framing'], 'latest report the receptionist knows')
        self.assertLess(service_request.source_evidence.effective_at,
                        service_request.response_delivered_at)
        self.assertEqual(service_request.response['effective_at'],
                         service_request.source_evidence.effective_at)
        self.assertIn(guest.code, service_request.response_event.actors)
        self.assertEqual(len(service_request.response_event.actors), 2)
        self.assertTrue(Person.objects.filter(
            run=run, code__in=service_request.response_event.actors, role=Person.Role.STAFF,
        ).exists())
        delivered_evidence = Evidence.objects.get(
            run=run, owner=guest, event=service_request.response_event,
            predicate='reception_service_response',
        )
        self.assertEqual(delivered_evidence.learned_at, service_request.response_delivered_at)
        self.assertEqual(delivered_evidence.effective_at, service_request.source_evidence.effective_at)
        later_boundary = run.boundaries.order_by('-sequence').first()
        owner_packet = later_boundary.decisions.get(person=guest).packet
        self.assertTrue(any(item['predicate'] == 'reception_service_response'
                            for item in owner_packet['known_evidence']))

        completed_result = next(
            result for result in reversed(engine_results)
            if any(event['kind'] == ReceptionServiceEventName.SERVICE_COMPLETED.value
                   and event.get('request_id') == service_request.code
                   for event in result['events'])
        )
        self.answer_boundary(later_boundary)
        with patch('world.services.advance_to_next_boundary', return_value=completed_result):
            with self.assertRaises(DecisionError) as replay_error:
                advance_run(run)
        self.assertEqual(replay_error.exception.code, 'stale_reception_service_completion')
        service_request.refresh_from_db()
        self.assertEqual(service_request.status, ReceptionServiceRequest.Status.DELIVERED)
        self.assertEqual(run.events.filter(
            kind=ReceptionServiceEventName.RESPONSE_DELIVERED.value,
            payload__request_id=service_request.code,
        ).count(), 1)
        self.assertEqual(Evidence.objects.filter(
            run=run, owner=guest, predicate='reception_service_response',
            subject_code=service_request.code,
        ).count(), 1)

    def test_patience_deadline_persists_timeout_without_resolving_the_question(self):
        run = create_storm_hotel_run(person_count=13, seed=202612121, provider='scripted')
        guest = run.people.get(code='guest-001')
        guest.location = run.locations.get(code='reception')
        guest.save(update_fields=['location'])
        trigger = WorldEvent.objects.create(
            run=run, sequence=(run.events.aggregate(value=Max('sequence'))['value'] or 0) + 1,
            simulation_time=run.simulation_time,
            kind='reception_inquiry_prompt_injected', actors=[guest.code],
            location=guest.location,
        )
        inquiry = ReceptionInquiryNeed.objects.create(
            run=run, requester=guest, code='road-question-timeout', question_code='road_status',
            trigger_event=trigger, created_at=run.simulation_time,
        )
        request = ReceptionServiceRequest.objects.create(
            run=run, inquiry=inquiry, code='reception-timeout-0001', sequence=1,
            queued_at=run.simulation_time - 50, deadline_at=run.simulation_time + 10,
            causal_event=trigger,
        )
        second_guest = run.people.get(code='guest-002')
        second_trigger = WorldEvent.objects.create(
            run=run, sequence=trigger.sequence + 1, simulation_time=run.simulation_time,
            kind='reception_inquiry_prompt_injected', actors=[second_guest.code],
            location=run.locations.get(code='reception'),
        )
        second_inquiry = ReceptionInquiryNeed.objects.create(
            run=run, requester=second_guest, code='road-question-timeout-next',
            question_code='road_status', trigger_event=second_trigger,
            created_at=run.simulation_time,
        )
        second_request = ReceptionServiceRequest.objects.create(
            run=run, inquiry=second_inquiry, code='reception-timeout-next', sequence=2,
            queued_at=run.simulation_time + 1, deadline_at=run.simulation_time + 300,
            causal_event=second_trigger,
        )
        receptionist = run.people.get(code='staff-reception-2')
        lobby = run.locations.get(code='lobby')
        reception = run.locations.get(code='reception')
        receptionist.location = lobby
        receptionist.save(update_fields=['location'])
        initialization = run.events.get(kind='person_state_initialized', person=receptionist)
        initialization.location = lobby
        initialization.save(update_fields=['location'])
        task = StaffTask.objects.create(
            run=run, code='reception:timing-out', template_code=StaffWorkName.RECEPTION_SERVICE.value,
            status=StaffTask.Status.CLAIMED, target=reception, available_at=run.simulation_time,
            expires_at=request.deadline_at, owner=receptionist, causal_event=trigger,
        )
        request.service_task = task
        request.save(update_fields=['service_task'])
        activity = Activity.objects.create(
            run=run, person=receptionist, kind=ActivityKindName.STAFF_WORK.value,
            activity_code=StaffWorkName.RECEPTION_SERVICE.value, staff_task=task,
            status=Activity.Status.RUNNING, origin=lobby, target=reception,
            route=[{'origin': 'lobby', 'destination': 'reception', 'seconds': 30}],
            route_index=0, stage=ActivityStageName.TRAVEL.value,
            created_sequence=(run.activities.aggregate(value=Max('created_sequence'))['value'] or 0) + 1,
            started_at=run.simulation_time, due_at=run.simulation_time + 30,
            duration_seconds=30, remaining_seconds=30, open_token=receptionist.code,
        )
        start_sequence = (run.events.aggregate(value=Max('sequence'))['value'] or 0) + 1
        WorldEvent.objects.create(
            run=run, person=receptionist, activity_pk=activity.pk, sequence=start_sequence,
            simulation_time=run.simulation_time, kind=ActivityEventName.STARTED.value,
            actors=[receptionist.code], location=lobby,
            payload={"activity_id": activity.pk, "activity_code": activity.activity_code,
                     "activity_kind": activity.kind, "to_status": activity.status,
                     "to_stage": activity.stage, "to_wait_reason": activity.wait_reason},
        )
        run.history_coverage_through_sequence = start_sequence
        run.save(update_fields=['history_coverage_through_sequence'])

        advance_run(run)

        request.refresh_from_db()
        inquiry.refresh_from_db()
        timeout = WorldEvent.objects.get(
            run=run, kind=ReceptionServiceEventName.REQUEST_TIMED_OUT.value,
        )
        self.assertEqual(request.status, ReceptionServiceRequest.Status.TIMED_OUT)
        self.assertEqual(request.closed_at, request.deadline_at)
        self.assertEqual(timeout.simulation_time, request.deadline_at)
        self.assertEqual(inquiry.status, ReceptionInquiryNeed.Status.OPEN)
        self.assertIsNone(inquiry.resolved_by_request_id)
        self.assertEqual(timeout.actors, [guest.code])
        self.assertTrue(Evidence.objects.filter(
            run=run, owner=guest, event=timeout, predicate='reception_service_outcome',
        ).exists())
        task.refresh_from_db()
        activity.refresh_from_db()
        second_request.refresh_from_db()
        self.assertEqual(activity.status, Activity.Status.CANCELLED)
        cancellation, = run.events.filter(
            activity_pk=activity.pk, kind=ActivityEventName.CANCELLED.value,
        )
        self.assertEqual(cancellation.person_id, receptionist.pk)
        self.assertEqual(cancellation.causal_event_sequence, timeout.sequence)
        self.assertEqual(cancellation.payload["reason_code"], "reception_service_deadline")
        state_response = self.client.get(
            reverse("history:person-state-at", args=[run.pk, receptionist.code]),
            {"at": cancellation.simulation_time},
        )
        self.assertEqual(state_response.status_code, 200)
        self.assertEqual(state_response.json()["activity"], {"state": "none", "value": None},
                         state_response.json())
        self.assertIsNone(activity.open_token)
        self.assertEqual(task.status, StaffTask.Status.EXPIRED)
        self.assertIsNone(task.owner_id)
        self.assertIsNotNone(second_request.service_task_id)
        self.assertEqual(second_request.service_task.status, StaffTask.Status.AVAILABLE)

    def test_queued_question_waits_for_duty_staff_and_times_out_without_an_invented_worker(self):
        run = Run.objects.create(seed=202612125, simulation_time=18 * 3_600)
        reception = Location.objects.create(
            run=run, code='reception', name='Reception', floor=0,
            x=0, y=0, activities=[], capacities={}, access_roles=['guest', 'staff'],
        )
        lobby = Location.objects.create(
            run=run, code='lobby', name='Lobby', floor=0,
            x=10, y=0, activities=[], capacities={}, access_roles=['guest', 'staff'],
        )
        manager = Person.objects.create(
            run=run, code='manager', name='Manager', role=Person.Role.STAFF,
            job_code=StaffJobName.HOTEL_MANAGER.value,
            staff_schedule_code=StaffScheduleName.DAY_MANAGER.value,
            age=40, gender='female', location=lobby,
        )
        receptionist = Person.objects.create(
            run=run, code='day-receptionist', name='Day Receptionist', role=Person.Role.STAFF,
            job_code=StaffJobName.RECEPTIONIST.value,
            staff_schedule_code=StaffScheduleName.DAY_RECEPTIONIST.value,
            supervisor=manager, age=32, gender='male', location=lobby,
        )
        guest = Person.objects.create(
            run=run, code='guest', name='Guest', role=Person.Role.GUEST,
            age=31, gender='female', location=reception, known_location_codes=['reception'],
            traits={'composure': 0.5, 'risk_tolerance': 0.5, 'patience': 0.0,
                    'social_preference': 0.5},
        )
        trigger = WorldEvent.objects.create(
            run=run, sequence=1, simulation_time=run.simulation_time,
            kind='reception_inquiry_prompt_injected', actors=[guest.code], location=reception,
        )
        inquiry = ReceptionInquiryNeed.objects.create(
            run=run, requester=guest, code='road-question-no-staff', question_code='road_status',
            trigger_event=trigger, created_at=run.simulation_time,
        )
        request = ReceptionServiceRequest.objects.create(
            run=run, inquiry=inquiry, code='reception-no-staff', sequence=1,
            queued_at=run.simulation_time, deadline_at=run.simulation_time + 60,
            causal_event=trigger,
        )

        eligible = _ensure_front_reception_service_task(run, reception)
        request.refresh_from_db()
        self.assertEqual(eligible, set())
        self.assertIsNotNone(request.service_task_id)
        self.assertEqual(request.service_task.status, StaffTask.Status.AVAILABLE)
        self.assertEqual(request.service_task.causal_event.actors, [])
        self.assertEqual(receptionist.staff_schedule_code, StaffScheduleName.DAY_RECEPTIONIST.value)

        advance_run(run)

        request.refresh_from_db()
        self.assertEqual(request.status, ReceptionServiceRequest.Status.TIMED_OUT)
        self.assertFalse(run.events.filter(
            kind=ReceptionServiceEventName.SERVICE_STARTED.value,
            payload__request_id=request.code,
        ).exists())
        self.assertFalse(run.events.filter(
            kind=ReceptionServiceEventName.RESPONSE_DELIVERED.value,
            payload__request_id=request.code,
        ).exists())

    def test_service_completes_at_break_start_before_transition_and_delivers_no_update(self):
        start = 9 * 3_600 + 55 * 60
        run = Run.objects.create(seed=202612124, simulation_time=start)
        reception = Location.objects.create(
            run=run, code='reception', name='Reception', floor=0,
            x=0, y=0, activities=[], capacities={}, access_roles=['guest', 'staff'],
        )
        manager = Person.objects.create(
            run=run, code='manager', name='Manager', role=Person.Role.STAFF,
            job_code=StaffJobName.HOTEL_MANAGER.value,
            staff_schedule_code=StaffScheduleName.DAY_MANAGER.value,
            age=40, gender='female', location=reception,
        )
        receptionist = Person.objects.create(
            run=run, code='receptionist', name='Receptionist', role=Person.Role.STAFF,
            job_code=StaffJobName.RECEPTIONIST.value,
            staff_schedule_code=StaffScheduleName.DAY_RECEPTIONIST.value,
            supervisor=manager, age=32, gender='male', location=reception,
        )
        guest = Person.objects.create(
            run=run, code='guest', name='Guest', role=Person.Role.GUEST,
            age=31, gender='female', location=reception, known_location_codes=['reception'],
            traits={'composure': 0.5, 'risk_tolerance': 0.5, 'patience': 0.6,
                    'social_preference': 0.5},
        )
        trigger = WorldEvent.objects.create(
            run=run, sequence=1, simulation_time=start,
            kind='reception_inquiry_prompt_injected', actors=[guest.code], location=reception,
        )
        inquiry = ReceptionInquiryNeed.objects.create(
            run=run, requester=guest, code='road-question-no-update', question_code='road_status',
            trigger_event=trigger, created_at=start,
        )
        task = StaffTask.objects.create(
            run=run, code='reception:000001', template_code=StaffWorkName.RECEPTION_SERVICE.value,
            status=StaffTask.Status.CLAIMED, target=reception, available_at=start,
            expires_at=start + 900, owner=receptionist, causal_event=trigger,
        )
        request = ReceptionServiceRequest.objects.create(
            run=run, inquiry=inquiry, code='reception-no-update', sequence=1,
            queued_at=start - 120, deadline_at=start + 600,
            status=ReceptionServiceRequest.Status.IN_SERVICE,
            service_task=task, service_started_at=start, causal_event=trigger,
        )
        Activity.objects.create(
            run=run, person=receptionist, kind=ActivityKindName.STAFF_WORK.value,
            activity_code=StaffWorkName.RECEPTION_SERVICE.value,
            staff_task=task, status=Activity.Status.RUNNING,
            origin=reception, target=reception, route=[], route_index=0,
            stage=ActivityStageName.SERVICE.value, created_sequence=1, started_at=start,
            due_at=10 * 3_600, duration_seconds=300, remaining_seconds=300,
            open_token=receptionist.code,
        )

        advance_run(run)

        request.refresh_from_db()
        inquiry.refresh_from_db()
        break_opened = run.events.get(
            kind=StaffScheduleEventName.BREAK_OPENED.value, actors__contains=[receptionist.code],
        )
        service_completed = run.events.get(
            kind=ReceptionServiceEventName.SERVICE_COMPLETED.value,
            payload__request_id=request.code,
        )
        self.assertEqual(request.status, ReceptionServiceRequest.Status.DELIVERED)
        self.assertEqual(request.response_delivered_at, 10 * 3_600)
        self.assertEqual(service_completed.simulation_time, break_opened.simulation_time)
        self.assertLess(service_completed.sequence, break_opened.sequence)
        self.assertEqual(request.response, {
            'result': 'no_current_update',
            'message': 'The receptionist has no road report to share.',
        })
        self.assertEqual(inquiry.status, ReceptionInquiryNeed.Status.ANSWERED)
        self.assertIsNone(request.source_evidence_id)
        self.assertTrue(Evidence.objects.filter(
            run=run, owner=guest, event=request.response_event,
            predicate='reception_service_response',
            value=request.response, effective_at=10 * 3_600,
        ).exists())

    def test_two_slot_services_complete_before_shared_break_tie_and_replay_once(self):
        start = 9 * 3_600 + 55 * 60
        run = Run.objects.create(
            seed=202612125, simulation_time=start, reception_service_capacity=2,
        )
        reception = Location.objects.create(
            run=run, code='reception', name='Reception', floor=0,
            x=0, y=0, activities=[], capacities={}, access_roles=['guest', 'staff'],
        )
        manager = Person.objects.create(
            run=run, code='manager', name='Manager', role=Person.Role.STAFF,
            job_code=StaffJobName.HOTEL_MANAGER.value,
            staff_schedule_code=StaffScheduleName.DAY_MANAGER.value,
            age=40, gender='female', location=reception,
        )
        receptionists = [Person.objects.create(
            run=run, code=f'receptionist-{index}', name=f'Receptionist {index}',
            role=Person.Role.STAFF, job_code=StaffJobName.RECEPTIONIST.value,
            staff_schedule_code=StaffScheduleName.DAY_RECEPTIONIST.value,
            supervisor=manager, age=31 + index, gender='female', location=reception,
        ) for index in (1, 2)]
        requests = []
        for index, receptionist in enumerate(receptionists, start=1):
            guest = Person.objects.create(
                run=run, code=f'guest-{index}', name=f'Guest {index}',
                role=Person.Role.GUEST, age=31, gender='male', location=reception,
                known_location_codes=['reception'],
                traits={'composure': 0.5, 'risk_tolerance': 0.5, 'patience': 0.6,
                        'social_preference': 0.5},
            )
            trigger = WorldEvent.objects.create(
                run=run, sequence=index, simulation_time=start,
                kind=ReceptionServiceEventName.REQUEST_ARRIVED.value,
                actors=[guest.code], location=reception,
            )
            inquiry = ReceptionInquiryNeed.objects.create(
                run=run, requester=guest, code=f'break-tie-question-{index}',
                question_code='road_status', trigger_event=trigger, created_at=start,
            )
            task = StaffTask.objects.create(
                run=run, code=f'reception:{index:06}',
                template_code=StaffWorkName.RECEPTION_SERVICE.value,
                status=StaffTask.Status.CLAIMED, target=reception, available_at=start,
                expires_at=start + 900, owner=receptionist, causal_event=trigger,
            )
            request = ReceptionServiceRequest.objects.create(
                run=run, inquiry=inquiry, code=f'break-tie-request-{index}', sequence=index,
                queued_at=start - 120, deadline_at=start + 600,
                status=ReceptionServiceRequest.Status.IN_SERVICE, service_task=task,
                service_started_at=start, causal_event=trigger,
            )
            Activity.objects.create(
                run=run, person=receptionist, kind=ActivityKindName.STAFF_WORK.value,
                activity_code=StaffWorkName.RECEPTION_SERVICE.value,
                staff_task=task, status=Activity.Status.RUNNING,
                origin=reception, target=reception, route=[], route_index=0,
                stage=ActivityStageName.SERVICE.value, created_sequence=index,
                started_at=start, due_at=10 * 3_600, duration_seconds=300,
                remaining_seconds=300, open_token=receptionist.code,
            )
            requests.append(request)

        engine_results = []
        original_advance = advance_to_next_boundary

        def capture_result(snapshot, **kwargs):
            result = original_advance(snapshot, **kwargs)
            engine_results.append(result)
            return result

        with patch('world.services.advance_to_next_boundary', side_effect=capture_result):
            advance_run(run)

        requests = [ReceptionServiceRequest.objects.get(pk=request.pk) for request in requests]
        self.assertTrue(all(request.status == ReceptionServiceRequest.Status.DELIVERED
                            for request in requests))
        completions = list(run.events.filter(
            kind=ReceptionServiceEventName.SERVICE_COMPLETED.value,
        ).order_by('sequence'))
        receptionist_codes = {person.code for person in receptionists}
        break_events = [event for event in run.events.filter(
            kind=StaffScheduleEventName.BREAK_OPENED.value,
        ).order_by('sequence') if receptionist_codes.intersection(event.actors)]
        self.assertEqual(len(completions), 2)
        self.assertEqual(len(break_events), 2)
        self.assertEqual({event.simulation_time for event in completions}, {10 * 3_600})
        self.assertEqual({event.simulation_time for event in break_events}, {10 * 3_600})
        self.assertLess(max(event.sequence for event in completions),
                        min(event.sequence for event in break_events))
        self.assertEqual(run.events.filter(
            kind=ReceptionServiceEventName.RESPONSE_DELIVERED.value,
        ).count(), 2)
        self.assertEqual(Evidence.objects.filter(
            run=run, predicate='reception_service_response',
        ).count(), 2)

        completion_result = next(
            result for result in reversed(engine_results)
            if sum(event['kind'] == ReceptionServiceEventName.SERVICE_COMPLETED.value
                   for event in result['events']) == 2
        )
        with patch('world.services.advance_to_next_boundary', return_value=completion_result):
            with self.assertRaises(DecisionError) as replay_error:
                advance_run(run)
        self.assertEqual(replay_error.exception.code, 'stale_reception_service_completion')
        self.assertEqual(run.events.filter(
            kind=ReceptionServiceEventName.SERVICE_COMPLETED.value,
        ).count(), 2)
        self.assertEqual(run.events.filter(
            kind=ReceptionServiceEventName.RESPONSE_DELIVERED.value,
        ).count(), 2)
        self.assertEqual(Evidence.objects.filter(
            run=run, predicate='reception_service_response',
        ).count(), 2)

    def test_in_service_guest_is_not_woken_and_absence_cancels_delivery(self):
        start = 9 * 3_600 + 55 * 60
        run = Run.objects.create(seed=202612129, simulation_time=start)
        reception = Location.objects.create(
            run=run, code='reception', name='Reception', floor=0,
            x=0, y=0, activities=[], capacities={}, access_roles=['guest', 'staff'],
        )
        lobby = Location.objects.create(
            run=run, code='lobby', name='Lobby', floor=0,
            x=10, y=0, activities=['read'], capacities={'read': 4},
            access_roles=['guest', 'staff'],
        )
        manager = Person.objects.create(
            run=run, code='manager', name='Manager', role=Person.Role.STAFF,
            job_code=StaffJobName.HOTEL_MANAGER.value,
            staff_schedule_code=StaffScheduleName.DAY_MANAGER.value,
            age=40, gender='female', location=reception,
        )
        receptionist = Person.objects.create(
            run=run, code='receptionist', name='Receptionist', role=Person.Role.STAFF,
            job_code=StaffJobName.RECEPTIONIST.value,
            staff_schedule_code=StaffScheduleName.DAY_RECEPTIONIST.value,
            supervisor=manager, age=32, gender='male', location=reception,
        )
        guest = Person.objects.create(
            run=run, code='guest', name='Guest', role=Person.Role.GUEST,
            age=31, gender='female', location=lobby, known_location_codes=['reception', 'lobby'],
            recreation=0.9,
            traits={'composure': 0.5, 'risk_tolerance': 0.5, 'patience': 0.6,
                    'social_preference': 0.5},
        )
        trigger = WorldEvent.objects.create(
            run=run, sequence=1, simulation_time=start,
            kind='reception_inquiry_prompt_injected', actors=[guest.code], location=reception,
        )
        inquiry = ReceptionInquiryNeed.objects.create(
            run=run, requester=guest, code='road-question-service-presence',
            question_code='road_status', trigger_event=trigger, created_at=start,
        )
        task = StaffTask.objects.create(
            run=run, code='reception:presence', template_code=StaffWorkName.RECEPTION_SERVICE.value,
            status=StaffTask.Status.CLAIMED, target=reception, available_at=start,
            expires_at=start + 900, owner=receptionist, causal_event=trigger,
        )
        request = ReceptionServiceRequest.objects.create(
            run=run, inquiry=inquiry, code='reception-presence', sequence=1,
            queued_at=start - 120, deadline_at=start + 600,
            status=ReceptionServiceRequest.Status.IN_SERVICE, service_task=task,
            service_started_at=start, causal_event=trigger,
        )
        service_activity = Activity.objects.create(
            run=run, person=receptionist, kind=ActivityKindName.STAFF_WORK.value,
            activity_code=StaffWorkName.RECEPTION_SERVICE.value,
            staff_task=task, status=Activity.Status.RUNNING,
            origin=reception, target=reception, route=[], route_index=0,
            stage=ActivityStageName.SERVICE.value, created_sequence=1, started_at=start,
            due_at=start + 300, duration_seconds=300, remaining_seconds=300,
            open_token=receptionist.code,
        )

        freeze_decisions(run, person_codes=[guest.code])
        self.assertFalse(run.boundaries.filter(decisions__person=guest).exists())

        advance_run(run)

        request.refresh_from_db()
        inquiry.refresh_from_db()
        task.refresh_from_db()
        self.assertEqual(request.status, ReceptionServiceRequest.Status.ABANDONED)
        self.assertEqual(inquiry.status, ReceptionInquiryNeed.Status.OPEN)
        self.assertEqual(task.status, StaffTask.Status.EXPIRED)
        self.assertFalse(run.events.filter(
            kind=ReceptionServiceEventName.RESPONSE_DELIVERED.value,
            payload__request_id=request.code,
        ).exists())
        cancellation = run.events.get(
            kind=ReceptionServiceEventName.REQUEST_ABANDONED.value,
            payload__request_id=request.code,
        )
        self.assertEqual(cancellation.payload['reason'], 'requester_not_present_at_delivery')
        service_activity_event, = run.events.filter(
            activity_pk=service_activity.pk, kind=ActivityEventName.COMPLETED.value,
        )
        self.assertEqual(service_activity_event.person_id, receptionist.pk)

    def test_staff_reception_offer_is_private_and_acceptance_creates_run_long_room_grant(self):
        start = 8 * 3_600
        run = Run.objects.create(seed=202612131, simulation_time=start, provider="scripted")
        reception = Location.objects.create(
            run=run, code="reception", name="Reception", x=0, y=0,
            access_roles=["guest", "staff"],
        )
        lobby = Location.objects.create(
            run=run, code="lobby", name="Lobby", x=10, y=0,
            access_roles=["guest", "staff"],
        )
        room = Location.objects.create(
            run=run, code="staff-bedroom-1", name="Staff bedroom", x=20, y=0,
            activities=["sleep"], capacities={"sleep": 1}, access_roles=["staff"],
            party_code="", setting="private", occupant_capacity=1, sleeping_capacity=1,
        )
        Connection.objects.create(run=run, origin=lobby, destination=room, travel_seconds=60)
        Connection.objects.create(run=run, origin=room, destination=lobby, travel_seconds=60)
        manager = Person.objects.create(
            run=run, code="manager", name="Manager", role=Person.Role.STAFF,
            job_code=StaffJobName.HOTEL_MANAGER.value, staff_schedule_code=StaffScheduleName.DAY_MANAGER.value,
            age=40, gender="female", location=reception, known_location_codes=["reception"],
        )
        receptionist = Person.objects.create(
            run=run, code="receptionist", name="Receptionist", role=Person.Role.STAFF,
            job_code=StaffJobName.RECEPTIONIST.value,
            staff_schedule_code=StaffScheduleName.DAY_RECEPTIONIST.value,
            supervisor=manager, age=32, gender="male", location=reception,
            known_location_codes=["reception"],
        )
        requester = Person.objects.create(
            run=run, code="security-night", name="Night Security", role=Person.Role.STAFF,
            job_code=StaffJobName.SECURITY_OFFICER.value,
            staff_schedule_code=StaffScheduleName.OVERNIGHT_SECURITY.value,
            supervisor=manager, age=30, gender="nonbinary", location=reception,
            known_location_codes=["reception", "lobby", "staff-bedroom-1"], fatigue=0.8,
        )
        policy_event = WorldEvent.objects.create(
            run=run, sequence=1, simulation_time=0,
            kind="staff_accommodation_policy_provided", actors=[requester.code],
            payload={"service": "staff_accommodation", "location_code": "reception"},
        )
        Evidence.objects.create(
            run=run, owner=requester, event=policy_event,
            subject_kind="world", subject_code="hotel", predicate="staff_accommodation_policy",
            value={"service": "staff_accommodation", "location_code": "reception"},
            kind="reported", source="hotel_staff_accommodation_policy",
            learned_at=0, effective_at=0,
        )
        inquiry = ReceptionInquiryNeed.objects.create(
            run=run, requester=requester, code="staff-accommodation-inquiry",
            question_code="staff_accommodation", trigger_event=policy_event, created_at=start,
        )
        task = StaffTask.objects.create(
            run=run, code="staff-room-service-task", template_code=StaffWorkName.RECEPTION_SERVICE.value,
            status=StaffTask.Status.CLAIMED, target=reception, available_at=start,
            expires_at=start + 900, owner=receptionist, causal_event=policy_event,
        )
        request = ReceptionServiceRequest.objects.create(
            run=run, inquiry=inquiry, code="staff-room-service-request", sequence=1,
            queued_at=start - 30, deadline_at=start + 600,
            status=ReceptionServiceRequest.Status.IN_SERVICE, service_task=task,
            service_started_at=start, causal_event=policy_event,
        )
        Activity.objects.create(
            run=run, person=receptionist, kind=ActivityKindName.STAFF_WORK.value,
            activity_code=StaffWorkName.RECEPTION_SERVICE.value, staff_task=task,
            status=Activity.Status.RUNNING, origin=reception, target=reception, route=[], route_index=0,
            stage=ActivityStageName.SERVICE.value, created_sequence=1, started_at=start,
            due_at=start + 30, duration_seconds=30, remaining_seconds=30,
            open_token=receptionist.code,
        )

        advance_run(run)

        request.refresh_from_db()
        inquiry.refresh_from_db()
        offer = StaffRoomOffer.objects.get(request=request)
        self.assertEqual(request.status, ReceptionServiceRequest.Status.DELIVERED)
        self.assertEqual(inquiry.status, ReceptionInquiryNeed.Status.ANSWERED)
        self.assertEqual(request.response["result"], "room_offered")
        self.assertEqual(request.response["room_code"], room.code)
        self.assertEqual(offer.owner_id, requester.pk)
        self.assertEqual(offer.causal_event_id, request.response_event_id)
        self.assertTrue(Evidence.objects.filter(
            run=run, owner=requester, event=request.response_event,
            predicate="reception_service_response", value=request.response,
        ).exists())
        self.assertFalse(Evidence.objects.filter(
            run=run, owner=manager, event=request.response_event,
            predicate="reception_service_response",
        ).exists())

        decision = DecisionRequest.objects.filter(
            boundary__run=run, person=requester,
        ).order_by("-boundary__sequence").first()
        self.assertIsNotNone(decision)
        option = next(item for item in decision.packet["options"]
                      if item.get("kind") == "staff_room_offer"
                      and item.get("action") == StaffRoomOfferActionName.ACCEPT.value)
        self.assertEqual(decision.packet["staff_room_offer"]["offer_id"], offer.code)
        self.assertEqual(decision.packet["staff_room_offer"]["expires_at"], offer.expires_at)
        requester.location = lobby
        requester.save(update_fields=["location"])
        decision.answer = {"option_id": option["id"], "provider": "scripted", "model": "staff-room-test"}
        decision.status = DecisionRequest.Status.ANSWERED
        decision.save(update_fields=["answer", "status"])

        _apply_boundary(decision.boundary_id)

        offer.refresh_from_db()
        allocation = StaffRoomAllocation.objects.get(run=run, person=requester)
        self.assertEqual(offer.status, StaffRoomOffer.Status.ACCEPTED)
        self.assertEqual(allocation.room_id, room.pk)
        self.assertEqual(allocation.allocated_at, decision.boundary.simulation_time)
        snapshot = _snapshot(run)
        owner_state = next(person for person in snapshot["people"] if person["id"] == requester.code)
        self.assertEqual(owner_state["personal_room_code"], room.code)
        self.assertNotIn("staff_room_allocations", snapshot)

        sleep_boundary = run.boundaries.filter(
            decisions__person=requester, status=Boundary.Status.FROZEN,
        ).order_by("-sequence").first()
        self.assertIsNotNone(sleep_boundary)
        sleep_decision = sleep_boundary.decisions.get(person=requester)
        sleep_option = next(option for option in sleep_decision.packet["options"]
                            if option.get("activity_code") == "sleep"
                            and option.get("target_location_id") == room.code)
        sleep_decision.answer = {"option_id": sleep_option["id"], "provider": "scripted",
                                 "model": "staff-room-test"}
        sleep_decision.status = DecisionRequest.Status.ANSWERED
        sleep_decision.save(update_fields=["answer", "status"])
        _apply_boundary(sleep_boundary.pk)
        sleep_activity = Activity.objects.get(run=run, person=requester, activity_code="sleep",
                                              status__in=[Activity.Status.RUNNING, Activity.Status.WAITING_RESOURCE])
        requester.refresh_from_db()
        fatigue_before_sleep = float(requester.fatigue)

        for _ in range(30):
            if sleep_activity.status == Activity.Status.COMPLETE:
                break
            pending = run.boundaries.filter(status=Boundary.Status.FROZEN).order_by("sequence").first()
            if pending is not None:
                self.answer_boundary(pending)
            else:
                advance_run(run)
            sleep_activity.refresh_from_db()
        run.refresh_from_db()
        requester.refresh_from_db()
        self.assertEqual(sleep_activity.status, Activity.Status.COMPLETE)
        self.assertLess(sleep_activity.completed_at, 64_800)
        self.assertLess(float(requester.fatigue), fatigue_before_sleep)
        self.assertGreater(float(requester.hunger), 0)
        self.assertGreater(float(requester.thirst), 0)
        self.assertTrue(Evidence.objects.filter(
            run=run, owner=requester, event__kind="activity_completed",
            predicate="activity_outcome", subject_code=str(sleep_activity.pk),
            value__activity_code="sleep",
        ).exists())

        second_room = Location.objects.create(
            run=run, code="staff-bedroom-2", name="Second staff bedroom", x=30, y=0,
            activities=["sleep"], capacities={"sleep": 1}, access_roles=["staff"],
            party_code="", setting="private", occupant_capacity=1, sleeping_capacity=1,
        )
        with self.assertRaises(IntegrityError), transaction.atomic():
            StaffRoomAllocation.objects.create(
                run=run, person=requester, room=second_room, allocated_at=run.simulation_time,
                causal_event=allocation.causal_event,
            )

    def test_reception_can_offer_a_room_after_its_owner_releases_the_grant(self):
        start = 8 * 3_600
        run = Run.objects.create(seed=202612132, simulation_time=start, provider="scripted")
        reception = Location.objects.create(
            run=run, code="reception", name="Reception", x=0, y=0,
            access_roles=["guest", "staff"],
        )
        lobby = Location.objects.create(
            run=run, code="lobby", name="Lobby", x=10, y=0,
            access_roles=["guest", "staff"],
        )
        room = Location.objects.create(
            run=run, code="staff-bedroom-1", name="Staff bedroom", x=20, y=0,
            activities=["sleep"], capacities={"sleep": 1}, access_roles=["staff"],
            party_code="", setting="private", occupant_capacity=1, sleeping_capacity=1,
        )
        manager = Person.objects.create(
            run=run, code="manager", name="Manager", role=Person.Role.STAFF,
            job_code=StaffJobName.HOTEL_MANAGER.value,
            staff_schedule_code=StaffScheduleName.DAY_MANAGER.value,
            age=40, gender="female", location=lobby, fatigue=0.2,
        )
        receptionist = Person.objects.create(
            run=run, code="receptionist", name="Receptionist", role=Person.Role.STAFF,
            job_code=StaffJobName.RECEPTIONIST.value,
            staff_schedule_code=StaffScheduleName.DAY_RECEPTIONIST.value,
            supervisor=manager, age=32, gender="male", location=reception,
        )
        requester = Person.objects.create(
            run=run, code="security-night", name="Night Security", role=Person.Role.STAFF,
            job_code=StaffJobName.SECURITY_OFFICER.value,
            staff_schedule_code=StaffScheduleName.OVERNIGHT_SECURITY.value,
            supervisor=manager, age=30, gender="nonbinary", location=reception,
            known_location_codes=["reception"], fatigue=0.8,
        )
        allocation_event = WorldEvent.objects.create(
            run=run, sequence=1, simulation_time=start - 600,
            kind="staff_room_accepted", actors=[manager.code], location=room,
            payload={"room_code": room.code, "outcome": "allocated"},
        )
        StaffRoomAllocation.objects.create(
            run=run, person=manager, room=room, allocated_at=start - 600,
            causal_event=allocation_event,
        )

        release_boundary = freeze_decisions(run, person_codes=[manager.code])
        release_decision = release_boundary.decisions.get(person=manager)
        release_option = next(option for option in release_decision.packet["options"]
                              if option.get("kind") == "staff_room_release")
        release_decision.answer = {"option_id": release_option["id"]}
        release_decision.status = DecisionRequest.Status.ANSWERED
        release_decision.save(update_fields=["answer", "status"])
        _apply_boundary(release_boundary.pk)

        policy_event = WorldEvent.objects.create(
            run=run, sequence=run.events.aggregate(value=Max("sequence"))["value"] + 1,
            simulation_time=start, kind="staff_accommodation_policy_provided",
            actors=[requester.code], location=reception,
            payload={"service": "staff_accommodation", "location_code": "reception"},
        )
        Evidence.objects.create(
            run=run, owner=requester, event=policy_event,
            subject_kind="world", subject_code="hotel", predicate="staff_accommodation_policy",
            value={"service": "staff_accommodation", "location_code": "reception"},
            kind="reported", source="hotel_staff_accommodation_policy",
            learned_at=start, effective_at=start,
        )
        inquiry = ReceptionInquiryNeed.objects.create(
            run=run, requester=requester, code="second-staff-accommodation-inquiry",
            question_code="staff_accommodation", trigger_event=policy_event, created_at=start,
        )
        task = StaffTask.objects.create(
            run=run, code="second-staff-room-service-task",
            template_code=StaffWorkName.RECEPTION_SERVICE.value,
            status=StaffTask.Status.CLAIMED, target=reception, available_at=start,
            expires_at=start + 900, owner=receptionist, causal_event=policy_event,
        )
        request = ReceptionServiceRequest.objects.create(
            run=run, inquiry=inquiry, code="second-staff-room-service-request", sequence=1,
            queued_at=start - 30, deadline_at=start + 600,
            status=ReceptionServiceRequest.Status.IN_SERVICE, service_task=task,
            service_started_at=start, causal_event=policy_event,
        )
        Activity.objects.create(
            run=run, person=receptionist, kind=ActivityKindName.STAFF_WORK.value,
            activity_code=StaffWorkName.RECEPTION_SERVICE.value, staff_task=task,
            status=Activity.Status.RUNNING, origin=reception, target=reception, route=[], route_index=0,
            stage=ActivityStageName.SERVICE.value, created_sequence=1, started_at=start,
            due_at=start + 30, duration_seconds=30, remaining_seconds=30,
            open_token=receptionist.code,
        )

        advance_run(run)

        request.refresh_from_db()
        offer = StaffRoomOffer.objects.get(request=request)
        self.assertEqual(request.status, ReceptionServiceRequest.Status.DELIVERED)
        self.assertEqual(request.response["result"], "room_offered")
        self.assertEqual(request.response["room_code"], room.code)
        self.assertEqual(offer.owner_id, requester.pk)

    def test_owner_can_leave_and_reenter_behind_a_new_queue_arrival(self):
        run = create_storm_hotel_run(person_count=13, seed=202612123, provider='scripted',
                                     scenario=INJECTED_RECEPTION_INQUIRY_SCENARIO)
        run.simulation_time = 20 * 3_600 - 1
        run.save(update_fields=['simulation_time'])
        guest = run.people.get(code='guest-001')
        advance_run(run)
        inquiry = run.reception_inquiries.get(requester=guest)
        prompt_boundary = Boundary.objects.filter(run=run).order_by('-sequence').first()
        for decision in prompt_boundary.decisions.select_related('person').all():
            options = decision.packet['options']
            inquiry_option = next((option for option in options
                                   if option['kind'] == 'reception_inquiry'), None)
            selected = inquiry_option if decision.person_id == guest.pk and inquiry_option else options[0]
            decision.answer = {'option_id': selected['id'], 'provider': 'scripted',
                               'model': 'reception-return-test'}
            decision.status = DecisionRequest.Status.ANSWERED
            decision.save(update_fields=['answer', 'status'])
        _apply_boundary(prompt_boundary.pk)

        first_request = None
        for _ in range(16):
            advance_run(run)
            first_request = run.reception_service_requests.filter(inquiry=inquiry).first()
            if first_request:
                break
            pending = Boundary.objects.filter(run=run).order_by('-sequence').first()
            if pending and pending.status not in (Boundary.Status.APPLIED, Boundary.Status.STALE):
                self.answer_boundary(pending)
        self.assertIsNotNone(first_request)
        reception = run.locations.get(code='reception')
        blocker = Person.objects.create(
            run=run, code='guest-queue-blocker', name='Queue Blocker', role=Person.Role.GUEST,
            age=31, gender='female', location=reception, known_location_codes=['reception'],
            traits={'composure': 0.5, 'risk_tolerance': 0.5, 'patience': 0.6,
                    'social_preference': 0.5},
        )
        trigger = WorldEvent.objects.create(
            run=run, sequence=(run.events.aggregate(value=Max('sequence'))['value'] or 0) + 1,
            simulation_time=run.simulation_time, kind='reception_inquiry_prompt_injected',
            actors=[blocker.code], location=reception,
            payload={'question_code': 'road_status', 'source': 'test_stimulus'},
        )
        blocker_need = ReceptionInquiryNeed.objects.create(
            run=run, requester=blocker, code='road-question-blocker', question_code='road_status',
            trigger_event=trigger, created_at=run.simulation_time,
        )
        arrival_event = WorldEvent.objects.create(
            run=run, sequence=(run.events.aggregate(value=Max('sequence'))['value'] or 0) + 1,
            simulation_time=run.simulation_time,
            kind=ReceptionServiceEventName.REQUEST_ARRIVED.value,
            actors=[blocker.code], location=reception,
            payload={'inquiry_id': blocker_need.code, 'stimulus': 'queued_arrival_fixture'},
        )
        blocker_request = ReceptionServiceRequest.objects.create(
            run=run, inquiry=blocker_need, code='reception-return-blocker',
            sequence=first_request.sequence + 1, queued_at=run.simulation_time,
            deadline_at=run.simulation_time + 480, observed_busy=True,
            observed_queue_ahead=1, causal_event=arrival_event,
        )
        WorldEvent.objects.create(
            run=run, sequence=arrival_event.sequence + 1, simulation_time=run.simulation_time,
            kind=ReceptionServiceEventName.REQUEST_QUEUED.value,
            actors=[blocker.code], location=reception,
            causal_event_sequence=arrival_event.sequence,
            payload={'request_id': blocker_request.code, 'inquiry_id': blocker_need.code,
                     'request_sequence': blocker_request.sequence, 'observed_busy': True,
                     'observed_queue_ahead': 1, 'deadline_at': blocker_request.deadline_at},
        )

        leave_boundary = Boundary.objects.filter(run=run).order_by('-sequence').first()
        leave_decision = leave_boundary.decisions.get(person=guest)
        self.answer_boundary(leave_boundary,
                             guest_action=ReceptionServiceWaitActionName.LEAVE.value)
        leave_followup = Boundary.objects.filter(run=run).order_by('-sequence').first()
        if leave_followup and leave_followup.status not in (Boundary.Status.APPLIED, Boundary.Status.STALE):
            self.answer_boundary(leave_followup, accept_reception=False)
        first_request.refresh_from_db()
        inquiry.refresh_from_db()
        blocker_request.refresh_from_db()
        self.assertEqual(first_request.status, ReceptionServiceRequest.Status.ABANDONED)
        self.assertEqual(inquiry.status, ReceptionInquiryNeed.Status.OPEN)
        self.assertEqual(blocker_request.status, ReceptionServiceRequest.Status.QUEUED)
        leave_event = run.events.get(
            kind=ReceptionServiceEventName.REQUEST_ABANDONED.value,
            payload__request_id=first_request.code,
        )
        self.assertEqual(leave_event.actors, [guest.code])
        self.assertEqual(leave_event.causal_event_sequence, first_request.causal_event.sequence)
        self.assertEqual(leave_event.causal_decision_id, leave_decision.pk)
        self.assertEqual(leave_event.payload, {
            'request_id': first_request.code,
            'action': ReceptionServiceWaitActionName.LEAVE.value,
            'deadline_at': first_request.deadline_at,
        })
        leave_evidence = Evidence.objects.get(
            run=run, owner=guest, event=leave_event,
            subject_kind='event', subject_code=first_request.code,
            predicate='reception_service_outcome',
        )
        self.assertEqual(leave_evidence.value,
                         {'request_id': first_request.code, 'outcome': 'abandoned'})
        evidence_owners = list(Evidence.objects.filter(
            run=run, event=leave_event, predicate='reception_service_outcome',
        ).order_by('owner__code').values_list('owner__code', flat=True))
        self.assertEqual(evidence_owners, [guest.code])
        self.assertIsNotNone(blocker_request.service_task_id)
        blocker_request.service_task.refresh_from_db()
        self.assertIn(blocker_request.service_task.status,
                      (StaffTask.Status.AVAILABLE, StaffTask.Status.CLAIMED))

        return_boundary = freeze_decisions(run, person_codes=[guest.code])
        return_decision = return_boundary.decisions.get(person=guest)
        return_option = next(option for option in return_decision.packet['options']
                             if option['kind'] == 'reception_inquiry')
        return_decision.answer = {'option_id': return_option['id'], 'provider': 'scripted',
                                  'model': 'reception-return-test'}
        return_decision.status = DecisionRequest.Status.ANSWERED
        return_decision.save(update_fields=['answer', 'status'])
        _apply_boundary(return_boundary.pk)
        advance_run(run)

        returned_request = run.reception_service_requests.get(inquiry=inquiry,
                                                              status=ReceptionServiceRequest.Status.QUEUED)
        self.assertGreater(returned_request.sequence, blocker_request.sequence)
        self.assertEqual(returned_request.observed_queue_ahead, 1)
        self.assertEqual(inquiry.status, ReceptionInquiryNeed.Status.OPEN)


class ReceptionPersistenceContractTests(LegacyJointChoiceServiceTests, TestCase):
    def setUp(self):
        super().setUp()
        self.run = Run.objects.create(seed=20261212)
        self.reception = Location.objects.create(
            run=self.run, code='reception', name='Reception', floor=0,
            x=0, y=0, activities=[], capacities={}, access_roles=['guest', 'staff'],
        )
        self.guest = Person.objects.create(
            run=self.run, code='guest-1', name='Guest One', role=Person.Role.GUEST,
            age=32, gender='female', location=self.reception,
            known_location_codes=['reception'],
            traits={'composure': 0.5, 'risk_tolerance': 0.5, 'patience': 0.6,
                    'social_preference': 0.5},
        )
        self.trigger = WorldEvent.objects.create(
            run=self.run, sequence=1, simulation_time=100,
            kind='reception_inquiry_created', actors=[self.guest.code],
            location=self.reception,
        )

    def create_need(self):
        return ReceptionInquiryNeed.objects.create(
            run=self.run, requester=self.guest, code='road-question-1',
            question_code='road_status', trigger_event=self.trigger, created_at=100,
        )

    def test_same_boundary_accommodation_responses_distribute_private_proposals(self):
        start = 8 * 3_600
        run = Run.objects.create(
            scenario=MANAGEMENT_COVERAGE_CONTROL_SCENARIO,
            seed=202612141, simulation_time=start, provider="scripted", staff_room_count=6,
        )
        reception = Location.objects.create(
            run=run, code="reception", name="Reception", x=0, y=0,
            access_roles=["guest", "staff"],
        )
        manager = Person.objects.create(
            run=run, code="manager", name="Manager", role=Person.Role.STAFF,
            job_code=StaffJobName.HOTEL_MANAGER.value,
            staff_schedule_code=StaffScheduleName.DAY_MANAGER.value,
            age=40, gender="female", location=reception,
        )
        receptionists = []
        for index in range(2):
            receptionists.append(Person.objects.create(
                run=run, code=f"receptionist-{index + 1}", name=f"Receptionist {index + 1}",
                role=Person.Role.STAFF, job_code=StaffJobName.RECEPTIONIST.value,
                staff_schedule_code=StaffScheduleName.DAY_RECEPTIONIST.value,
                supervisor=manager, age=32, gender="male", location=reception,
            ))

        holders = []
        for index in range(6):
            room = Location.objects.create(
                run=run, code=f"staff-bedroom-{index + 1:02d}",
                name=f"Staff bedroom {index + 1}", x=10 + index, y=0,
                designated_staff_bedroom=True, sleeping_capacity=2, occupant_capacity=2,
                access_roles=["staff"], known_to_roles=["staff"], setting="private",
            )
            holder = Person.objects.create(
                run=run, code=f"holder-{index + 1}", name=f"Holder {index + 1}",
                role=Person.Role.STAFF, job_code=StaffJobName.SECURITY_OFFICER.value,
                staff_schedule_code=StaffScheduleName.OVERNIGHT_SECURITY.value,
                supervisor=manager, age=35, gender="female", location=reception,
            )
            grant_event = WorldEvent.objects.create(
                run=run, sequence=index + 1, simulation_time=start,
                kind="staff_room_accepted", actors=[holder.code], location=reception,
                payload={"room_code": room.code, "outcome": "allocated"},
            )
            StaffRoomAllocation.objects.create(
                run=run, person=holder, room=room, allocated_at=start,
                causal_event=grant_event,
            )
            holders.append((room, holder))

        requests = []
        for index, receptionist in enumerate(receptionists):
            requester = Person.objects.create(
                run=run, code=f"requester-{index + 1}", name=f"Requester {index + 1}",
                role=Person.Role.STAFF, job_code=StaffJobName.SECURITY_OFFICER.value,
                staff_schedule_code=StaffScheduleName.OVERNIGHT_SECURITY.value,
                supervisor=manager, age=30 + index, gender="nonbinary", location=reception,
                fatigue=0.8,
            )
            trigger = WorldEvent.objects.create(
                run=run, sequence=7 + index, simulation_time=start,
                kind="staff_accommodation_policy_provided", actors=[requester.code],
                payload={"service": "staff_accommodation", "location_code": "reception"},
            )
            inquiry = ReceptionInquiryNeed.objects.create(
                run=run, requester=requester, code=f"coallocation-inquiry-{index + 1}",
                question_code="staff_accommodation", trigger_event=trigger, created_at=start,
            )
            task = StaffTask.objects.create(
                run=run, code=f"coallocation-service-task-{index + 1}",
                template_code=StaffWorkName.RECEPTION_SERVICE.value,
                status=StaffTask.Status.CLAIMED, target=reception, available_at=start,
                expires_at=start + 900, owner=receptionist, causal_event=trigger,
            )
            service_request = ReceptionServiceRequest.objects.create(
                run=run, inquiry=inquiry, code=f"coallocation-service-request-{index + 1}",
                sequence=index + 1, queued_at=start - 30, deadline_at=start + 600,
                status=ReceptionServiceRequest.Status.IN_SERVICE, service_task=task,
                service_started_at=start, causal_event=trigger,
            )
            Activity.objects.create(
                run=run, person=receptionist, kind=ActivityKindName.STAFF_WORK.value,
                activity_code=StaffWorkName.RECEPTION_SERVICE.value, staff_task=task,
                status=Activity.Status.RUNNING, origin=reception, target=reception,
                route=[], route_index=0, stage=ActivityStageName.SERVICE.value,
                created_sequence=index + 1, started_at=start, due_at=start + 30,
                duration_seconds=30, remaining_seconds=30, open_token=receptionist.code,
            )
            requests.append((requester, service_request))

        advance_run(run)

        proposals = list(StaffRoomCoallocationRequest.objects.filter(run=run).order_by("code"))
        self.assertEqual(len(proposals), 2)
        self.assertEqual(
            {proposal.requester.code: proposal.room.code for proposal in proposals},
            {"requester-1": "staff-bedroom-01", "requester-2": "staff-bedroom-02"},
        )
        expected_holders = {room.code: holder.pk for room, holder in holders}
        for requester, service_request in requests:
            service_request.refresh_from_db()
            self.assertEqual(service_request.status, ReceptionServiceRequest.Status.DELIVERED)
            self.assertEqual(service_request.response["result"], "no_room_available")
            self.assertNotIn("holder", str(service_request.response).lower())
            proposal = StaffRoomCoallocationRequest.objects.get(requester=requester)
            self.assertEqual(proposal.source_event_sequence, service_request.response_event.sequence)
            recipient = StaffRoomCoallocationRecipient.objects.get(request=proposal)
            self.assertEqual(recipient.holder_id, expected_holders[proposal.room.code])
            self.assertEqual(recipient.status, StaffRoomCoallocationRecipient.Status.PENDING)
            self.assertIsNone(recipient.delivered_at)
        self.assertFalse(StaffRoomAllocation.objects.filter(
            run=run, person__in=[requester for requester, _request in requests],
        ).exists())

    def test_ratio_run_does_not_create_coallocation_after_staff_room_service_completion(self):
        start = 8 * 3_600
        run = Run.objects.create(
            scenario=RATIO_STAFFED_HOTEL_SCENARIO, seed=202612142,
            simulation_time=start, provider="scripted", staff_room_count=6,
        )
        reception = Location.objects.create(
            run=run, code="reception", name="Reception", x=0, y=0,
            access_roles=["guest", "staff"],
        )
        manager = Person.objects.create(
            run=run, code="manager", name="Manager", role=Person.Role.STAFF,
            job_code=StaffJobName.HOTEL_MANAGER.value,
            staff_schedule_code=StaffScheduleName.DAY_MANAGER.value,
            age=40, gender="female", location=reception,
        )
        receptionist = Person.objects.create(
            run=run, code="receptionist", name="Receptionist", role=Person.Role.STAFF,
            job_code=StaffJobName.RECEPTIONIST.value,
            staff_schedule_code=StaffScheduleName.DAY_RECEPTIONIST.value,
            supervisor=manager, age=32, gender="male", location=reception,
        )
        requester = Person.objects.create(
            run=run, code="requester", name="Requester", role=Person.Role.STAFF,
            job_code=StaffJobName.SECURITY_OFFICER.value,
            staff_schedule_code=StaffScheduleName.OVERNIGHT_SECURITY.value,
            supervisor=manager, age=35, gender="female", location=reception,
        )
        for index in range(6):
            room = Location.objects.create(
                run=run, code=f"staff-bedroom-{index + 1:02}",
                name=f"Staff bedroom {index + 1}", x=10 + index, y=0,
                designated_staff_bedroom=True, sleeping_capacity=2, occupant_capacity=2,
                access_roles=["staff"], known_to_roles=["staff"], setting="private",
            )
            holder = Person.objects.create(
                run=run, code=f"holder-{index + 1}", name=f"Holder {index + 1}",
                role=Person.Role.STAFF, job_code=StaffJobName.SECURITY_OFFICER.value,
                staff_schedule_code=StaffScheduleName.OVERNIGHT_SECURITY.value,
                supervisor=manager, age=36, gender="female", location=reception,
            )
            grant_event = WorldEvent.objects.create(
                run=run, sequence=index + 1, simulation_time=start,
                kind="staff_room_accepted", actors=[holder.code], location=reception,
                payload={"room_code": room.code, "outcome": "allocated"},
            )
            StaffRoomAllocation.objects.create(
                run=run, person=holder, room=room, allocated_at=start,
                causal_event=grant_event,
            )

        trigger = WorldEvent.objects.create(
            run=run, sequence=7, simulation_time=start,
            kind="staff_accommodation_policy_provided", actors=[requester.code],
            payload={"service": "staff_accommodation", "location_code": "reception"},
        )
        inquiry = ReceptionInquiryNeed.objects.create(
            run=run, requester=requester, code="ratio-coallocation-inquiry",
            question_code="staff_accommodation", trigger_event=trigger, created_at=start,
        )
        task = StaffTask.objects.create(
            run=run, code="ratio-coallocation-service-task",
            template_code=StaffWorkName.RECEPTION_SERVICE.value,
            status=StaffTask.Status.CLAIMED, target=reception, available_at=start,
            expires_at=start + 900, owner=receptionist, causal_event=trigger,
        )
        service_request = ReceptionServiceRequest.objects.create(
            run=run, inquiry=inquiry, code="ratio-coallocation-service-request",
            sequence=1, queued_at=start - 30, deadline_at=start + 600,
            status=ReceptionServiceRequest.Status.IN_SERVICE, service_task=task,
            service_started_at=start, causal_event=trigger,
        )
        Activity.objects.create(
            run=run, person=receptionist, kind=ActivityKindName.STAFF_WORK.value,
            activity_code=StaffWorkName.RECEPTION_SERVICE.value, staff_task=task,
            status=Activity.Status.RUNNING, origin=reception, target=reception,
            route=[], route_index=0, stage=ActivityStageName.SERVICE.value,
            created_sequence=1, started_at=start, due_at=start + 30,
            duration_seconds=30, remaining_seconds=30, open_token=receptionist.code,
        )

        advance_run(run)

        service_request.refresh_from_db()
        self.assertEqual(service_request.status, ReceptionServiceRequest.Status.DELIVERED)
        self.assertEqual(service_request.response["result"], "no_room_available")
        self.assertIsNotNone(service_request.response_event_id)
        self.assertEqual(StaffRoomCoallocationRequest.objects.filter(run=run).count(), 0)
        self.assertEqual(StaffRoomCoallocationRecipient.objects.filter(run=run).count(), 0)

    def test_freezing_delivers_only_the_requesters_open_need_to_their_packet(self):
        self.create_need()

        boundary = freeze_decisions(self.run)

        request = boundary.decisions.get(person=self.guest)
        packet = request.packet
        self.assertEqual(packet['reception_inquiry_need']['id'], 'road-question-1')
        self.assertEqual(packet['reception_inquiry_need']['owner_id'], self.guest.code)
        self.assertEqual([option['kind'] for option in packet['options']], ['reception_inquiry'])

    def test_guest_choice_creates_a_queue_request_only_after_engine_arrival(self):
        self.create_need()
        boundary = freeze_decisions(self.run, person_codes=[self.guest.code])
        decision = boundary.decisions.get(person=self.guest)
        inquiry_option = next(option for option in decision.packet['options']
                              if option['kind'] == 'reception_inquiry')
        decision.answer = {'option_id': inquiry_option['id'], 'provider': 'scripted',
                           'model': 'reception-arrival-test'}
        decision.status = DecisionRequest.Status.ANSWERED
        decision.save(update_fields=['answer', 'status'])
        _apply_boundary(boundary.pk)

        activity = Activity.objects.get(run=self.run, person=self.guest,
                                        kind=ActivityKindName.RECEPTION_INQUIRY.value)
        self.assertFalse(self.run.reception_service_requests.exists())
        self.assertEqual(activity.status, Activity.Status.RUNNING)

        advance_run(self.run)

        request = self.run.reception_service_requests.get(inquiry__requester=self.guest)
        self.assertEqual(request.causal_event.kind, ReceptionServiceEventName.REQUEST_ARRIVED.value)
        self.assertEqual(request.causal_event.actors, [self.guest.code])
        self.assertEqual(request.queued_at, request.causal_event.simulation_time)


    def create_request(self, need=None, **overrides):
        values = {
            'run': self.run, 'inquiry': need or self.create_need(),
            'code': 'road-request-1', 'sequence': 1, 'queued_at': 100,
            'deadline_at': 400, 'causal_event': self.trigger,
        }
        values.update(overrides)
        return ReceptionServiceRequest.objects.create(**values)

    def test_run_persists_separate_reception_capacity_duration_and_wait_policy(self):
        self.assertEqual(self.run.reception_service_capacity, 1)
        self.assertEqual(self.run.reception_service_seconds, 300)
        self.assertEqual((self.run.reception_wait_min_seconds,
                          self.run.reception_wait_max_seconds), (60, 900))

    def test_inquiry_need_is_owner_scoped_and_duplicate_trigger_is_rejected(self):
        need = self.create_need()

        self.assertEqual(need.requester_id, self.guest.pk)
        self.assertEqual(need.trigger_event_id, self.trigger.pk)
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                self.create_need()

    def test_request_requires_a_real_patience_deadline(self):
        need = self.create_need()

        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                self.create_request(need=need, deadline_at=100)

    def test_request_queue_sequence_is_unique_within_its_run(self):
        need = self.create_need()
        self.create_request(need=need)
        second_need = ReceptionInquiryNeed.objects.create(
            run=self.run, requester=self.guest, code='road-question-2',
            question_code='road_status',
            trigger_event=WorldEvent.objects.create(
                run=self.run, sequence=2, simulation_time=101,
                kind='reception_inquiry_created', actors=[self.guest.code],
                location=self.reception,
            ),
            created_at=101,
        )

        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                self.create_request(need=second_need, code='road-request-2')

    def test_only_one_open_attempt_per_question_is_allowed_and_closed_attempt_can_retry(self):
        need = self.create_need()
        first = self.create_request(need=need)

        self.assertEqual(first.active_attempt_key, str(need.pk))
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                self.create_request(need=need, code='road-request-2', sequence=2)

        first.status = ReceptionServiceRequest.Status.ABANDONED
        first.closed_at = 160
        first.save(update_fields=['status', 'closed_at'])
        self.assertIsNone(first.active_attempt_key)
        retry = self.create_request(need=need, code='road-request-2', sequence=2,
                                   queued_at=160, deadline_at=460)
        self.assertEqual(retry.active_attempt_key, str(need.pk))

    def test_only_fifo_front_request_gets_the_single_available_reception_task(self):
        first_need = self.create_need()
        first = self.create_request(need=first_need)
        second_trigger = WorldEvent.objects.create(
            run=self.run, sequence=2, simulation_time=101,
            kind='reception_inquiry_created', actors=[self.guest.code], location=self.reception,
        )
        second_need = ReceptionInquiryNeed.objects.create(
            run=self.run, requester=self.guest, code='road-question-2',
            question_code='road_status', trigger_event=second_trigger, created_at=101,
        )
        second = self.create_request(
            need=second_need, code='road-request-2', sequence=2,
            queued_at=101, deadline_at=401, causal_event=second_trigger,
        )

        _ensure_front_reception_service_task(self.run, self.reception)

        first.refresh_from_db()
        second.refresh_from_db()
        self.assertIsNotNone(first.service_task_id)
        self.assertEqual(first.service_task.template_code, StaffWorkName.RECEPTION_SERVICE.value)
        self.assertIsNone(second.service_task_id)
        self.assertEqual(self.run.staff_tasks.count(), 1)

    def test_in_service_request_occupies_the_only_desk_slot(self):
        first_need = self.create_need()
        task = StaffTask.objects.create(
            run=self.run, code='reception:000001',
            template_code=StaffWorkName.RECEPTION_SERVICE.value,
            status=StaffTask.Status.AVAILABLE, target=self.reception,
            available_at=100, expires_at=400, causal_event=self.trigger,
        )
        first = self.create_request(
            need=first_need, status=ReceptionServiceRequest.Status.IN_SERVICE,
            service_task=task, service_started_at=100,
        )
        second_trigger = WorldEvent.objects.create(
            run=self.run, sequence=2, simulation_time=101,
            kind='reception_inquiry_created', actors=['guest-2'], location=self.reception,
        )
        second_guest = Person.objects.create(
            run=self.run, code='guest-2', name='Guest Two', role=Person.Role.GUEST,
            age=29, gender='male', location=self.reception,
            traits={'composure': 0.5, 'risk_tolerance': 0.5, 'patience': 0.6,
                    'social_preference': 0.5},
        )
        second_need = ReceptionInquiryNeed.objects.create(
            run=self.run, requester=second_guest, code='road-question-2',
            question_code='road_status', trigger_event=second_trigger, created_at=101,
        )
        second = self.create_request(
            need=second_need, code='road-request-2', sequence=2,
            queued_at=101, deadline_at=401, causal_event=second_trigger,
        )

        _ensure_front_reception_service_task(self.run, self.reception)

        first.refresh_from_db()
        second.refresh_from_db()
        self.assertEqual(first.status, ReceptionServiceRequest.Status.IN_SERVICE)
        self.assertIsNone(second.service_task_id)
        self.assertEqual(self.run.staff_tasks.count(), 1)

    def test_capacity_two_exposes_fifo_front_while_first_request_is_in_service(self):
        self.run.reception_service_capacity = 2
        self.run.save(update_fields=['reception_service_capacity'])
        manager = Person.objects.create(
            run=self.run, code='manager', name='Manager', role=Person.Role.STAFF,
            job_code=StaffJobName.HOTEL_MANAGER.value,
            staff_schedule_code=StaffScheduleName.DAY_MANAGER.value,
            age=45, gender='female', location=self.reception,
        )
        first_worker = Person.objects.create(
            run=self.run, code='receptionist-1', name='Receptionist One',
            role=Person.Role.STAFF, job_code=StaffJobName.RECEPTIONIST.value,
            staff_schedule_code=StaffScheduleName.DAY_RECEPTIONIST.value,
            supervisor=manager, age=32, gender='female', location=self.reception,
        )
        first_need = self.create_need()
        first_task = StaffTask.objects.create(
            run=self.run, code='reception:000001',
            template_code=StaffWorkName.RECEPTION_SERVICE.value,
            status=StaffTask.Status.CLAIMED, target=self.reception,
            available_at=100, expires_at=400, causal_event=self.trigger,
            owner=first_worker,
        )
        first = self.create_request(
            need=first_need, status=ReceptionServiceRequest.Status.IN_SERVICE,
            service_task=first_task, service_started_at=100,
        )
        second_trigger = WorldEvent.objects.create(
            run=self.run, sequence=2, simulation_time=101,
            kind='reception_inquiry_created', actors=['guest-2'], location=self.reception,
        )
        second_guest = Person.objects.create(
            run=self.run, code='guest-2', name='Guest Two', role=Person.Role.GUEST,
            age=29, gender='male', location=self.reception,
            traits={'composure': 0.5, 'risk_tolerance': 0.5, 'patience': 0.6,
                    'social_preference': 0.5},
        )
        second_need = ReceptionInquiryNeed.objects.create(
            run=self.run, requester=second_guest, code='road-question-2',
            question_code='road_status', trigger_event=second_trigger, created_at=101,
        )
        second = self.create_request(
            need=second_need, code='road-request-2', sequence=2,
            queued_at=101, deadline_at=401, causal_event=second_trigger,
        )

        _ensure_front_reception_service_task(self.run, self.reception)

        first.refresh_from_db()
        second.refresh_from_db()
        self.assertEqual(first.status, ReceptionServiceRequest.Status.IN_SERVICE)
        self.assertEqual(second.status, ReceptionServiceRequest.Status.QUEUED)
        self.assertIsNotNone(second.service_task_id)
        self.assertEqual(second.service_task.template_code, StaffWorkName.RECEPTION_SERVICE.value)
        self.assertEqual(self.run.staff_tasks.count(), 2)

    def test_one_and_two_slots_start_fifo_services_with_distinct_on_shift_receptionists(self):
        start = 9 * 3_600
        for capacity, worker_count, expected_in_service in ((1, 2, 1), (2, 2, 2)):
            with self.subTest(capacity=capacity):
                run = Run.objects.create(
                    seed=202612170 + capacity, provider="scripted", simulation_time=start,
                    reception_service_capacity=capacity,
                )
                reception = Location.objects.create(
                    run=run, code="reception", name="Reception", floor=0,
                    x=0, y=0, activities=[], capacities={}, access_roles=["guest", "staff"],
                )
                manager = Person.objects.create(
                    run=run, code="manager", name="Manager", role=Person.Role.STAFF,
                    job_code=StaffJobName.HOTEL_MANAGER.value,
                    staff_schedule_code=StaffScheduleName.DAY_MANAGER.value,
                    age=45, gender="female", location=reception,
                    known_location_codes=["reception"],
                )
                receptionists = [Person.objects.create(
                    run=run, code=f"receptionist-{index}", name=f"Receptionist {index}",
                    role=Person.Role.STAFF, job_code=StaffJobName.RECEPTIONIST.value,
                    staff_schedule_code=StaffScheduleName.DAY_RECEPTIONIST.value,
                    supervisor=manager, age=30 + index, gender="female", location=reception,
                    known_location_codes=["reception"],
                ) for index in range(1, worker_count + 1)]
                requests = []
                for index in (1, 2, 3):
                    guest = Person.objects.create(
                        run=run, code=f"guest-{index}", name=f"Guest {index}",
                        role=Person.Role.GUEST, age=30, gender="male", location=reception,
                        known_location_codes=["reception"],
                        traits={"composure": 0.5, "risk_tolerance": 0.5,
                                "patience": 0.8, "social_preference": 0.5},
                    )
                    trigger = WorldEvent.objects.create(
                        run=run, sequence=index, simulation_time=start,
                        kind=ReceptionServiceEventName.REQUEST_ARRIVED.value,
                        actors=[guest.code], location=reception,
                    )
                    inquiry = ReceptionInquiryNeed.objects.create(
                        run=run, requester=guest, code=f"question-{index}",
                        question_code="road_status", trigger_event=trigger, created_at=start,
                    )
                    requests.append(ReceptionServiceRequest.objects.create(
                        run=run, inquiry=inquiry, code=f"request-{index}", sequence=index,
                        queued_at=start + index, deadline_at=start + 900,
                        causal_event=trigger,
                    ))

                _ensure_front_reception_service_task(run, reception)
                tasks = list(run.staff_tasks.filter(
                    template_code=StaffWorkName.RECEPTION_SERVICE.value,
                ).order_by("code"))
                self.assertEqual(len(tasks), capacity)
                participating_receptionists = receptionists[:expected_in_service]
                boundary = freeze_decisions(
                    run, person_codes=[person.code for person in participating_receptionists],
                )
                self.assertIsNotNone(boundary)
                assigned = set()
                for person in participating_receptionists:
                    decision = boundary.decisions.get(person=person)
                    available_accepts = [option for option in decision.packet["options"]
                                         if option.get("kind") == "task"
                                         and option.get("task_code") == StaffWorkName.RECEPTION_SERVICE.value
                                         and option.get("action") == "accept"
                                         and option.get("task_id") not in assigned]
                    selected = (available_accepts[0] if available_accepts else
                                next(option for option in decision.packet["options"]
                                     if option.get("kind") != "task"))
                    if available_accepts:
                        assigned.add(selected["task_id"])
                    decision.answer = {"option_id": selected["id"], "provider": "scripted"}
                    decision.status = DecisionRequest.Status.ANSWERED
                    decision.save(update_fields=["answer", "status"])
                _apply_boundary(boundary.pk)

                for _ in range(12):
                    active_count = run.reception_service_requests.filter(
                        status=ReceptionServiceRequest.Status.IN_SERVICE,
                    ).count()
                    if active_count >= expected_in_service:
                        break
                    pending = run.boundaries.filter(
                        status=Boundary.Status.FROZEN,
                    ).order_by("sequence").first()
                    if pending is not None:
                        for decision in pending.decisions.all():
                            options = decision.packet["options"]
                            selected = next(
                                (option for option in options if option.get("kind") != "task"),
                                options[0],
                            )
                            decision.answer = {"option_id": selected["id"], "provider": "scripted"}
                            decision.status = DecisionRequest.Status.ANSWERED
                            decision.save(update_fields=["answer", "status"])
                        _apply_boundary(pending.pk)
                    else:
                        advance_run(run)

                for request in requests:
                    request.refresh_from_db()
                active = [request for request in requests
                          if request.status == ReceptionServiceRequest.Status.IN_SERVICE]
                self.assertEqual(len(active), expected_in_service)
                self.assertEqual(len({request.service_task.owner_id for request in active}),
                                 expected_in_service)
                self.assertEqual([request.sequence for request in active],
                                 [request.sequence for request in requests[:expected_in_service]])
                self.assertEqual(len([request for request in requests
                                      if request.status == ReceptionServiceRequest.Status.QUEUED]),
                                 3 - expected_in_service)
                self.assertEqual({request.service_started_at for request in active}, {start})

    def test_capacity_two_with_one_receptionist_leaves_second_slot_unused(self):
        start = 9 * 3_600
        run = Run.objects.create(
            seed=202612172, provider='scripted', simulation_time=start,
            reception_service_capacity=2,
        )
        reception = Location.objects.create(
            run=run, code='reception', name='Reception', floor=0,
            x=0, y=0, activities=[], capacities={}, access_roles=['guest', 'staff'],
        )
        manager = Person.objects.create(
            run=run, code='manager', name='Manager', role=Person.Role.STAFF,
            job_code=StaffJobName.HOTEL_MANAGER.value,
            staff_schedule_code=StaffScheduleName.DAY_MANAGER.value,
            age=45, gender='female', location=reception,
            known_location_codes=['reception'],
        )
        receptionist = Person.objects.create(
            run=run, code='receptionist-1', name='Receptionist One',
            role=Person.Role.STAFF, job_code=StaffJobName.RECEPTIONIST.value,
            staff_schedule_code=StaffScheduleName.DAY_RECEPTIONIST.value,
            supervisor=manager, age=32, gender='female', location=reception,
            known_location_codes=['reception'],
        )
        requests = []
        for index in (1, 2):
            guest = Person.objects.create(
                run=run, code=f'guest-{index}', name=f'Guest {index}',
                role=Person.Role.GUEST, age=31, gender='male', location=reception,
                known_location_codes=['reception'],
                traits={'composure': 0.5, 'risk_tolerance': 0.5, 'patience': 0.8,
                        'social_preference': 0.5},
            )
            trigger = WorldEvent.objects.create(
                run=run, sequence=index, simulation_time=start,
                kind=ReceptionServiceEventName.REQUEST_ARRIVED.value,
                actors=[guest.code], location=reception,
            )
            inquiry = ReceptionInquiryNeed.objects.create(
                run=run, requester=guest, code=f'one-worker-question-{index}',
                question_code='road_status', trigger_event=trigger, created_at=start,
            )
            requests.append(ReceptionServiceRequest.objects.create(
                run=run, inquiry=inquiry, code=f'one-worker-request-{index}', sequence=index,
                queued_at=start - 120 + index, deadline_at=start + 900, causal_event=trigger,
            ))

        _ensure_front_reception_service_task(run, reception)
        tasks = list(run.staff_tasks.filter(
            template_code=StaffWorkName.RECEPTION_SERVICE.value,
        ).order_by('code'))
        self.assertEqual(len(tasks), 2)
        first_boundary = freeze_decisions(run, person_codes=[receptionist.code])
        first_decision = first_boundary.decisions.get(person=receptionist)
        first_option = next(option for option in first_decision.packet['options']
                            if option.get('task_id') == tasks[0].code
                            and option.get('action') == 'accept')
        first_decision.answer = {'option_id': first_option['id'], 'provider': 'scripted'}
        first_decision.status = DecisionRequest.Status.ANSWERED
        first_decision.save(update_fields=['answer', 'status'])
        _apply_boundary(first_boundary.pk)

        second_boundary = freeze_decisions(run, person_codes=[receptionist.code])

        tasks[0].refresh_from_db()
        tasks[1].refresh_from_db()
        requests[0].refresh_from_db()
        requests[1].refresh_from_db()
        self.assertEqual(tasks[0].owner_id, receptionist.pk)
        self.assertEqual(tasks[1].status, StaffTask.Status.AVAILABLE)
        self.assertIsNone(tasks[1].owner_id)
        self.assertIsNone(second_boundary)
        self.assertEqual(receptionist.activities.filter(
            status__in=(Activity.Status.RUNNING, Activity.Status.QUEUED,
                        Activity.Status.WAITING_RESOURCE),
        ).count(), 1)
        self.assertEqual(requests[1].status, ReceptionServiceRequest.Status.QUEUED)

    def test_delivery_and_answered_need_require_the_response_event(self):
        need = self.create_need()
        task = StaffTask.objects.create(
            run=self.run, code='road-service-1', template_code='reception_service',
            status=StaffTask.Status.AVAILABLE, target=self.reception,
            available_at=100, expires_at=400, causal_event=self.trigger,
        )
        request = self.create_request(
            need=need, status=ReceptionServiceRequest.Status.IN_SERVICE,
            service_task=task, service_started_at=100,
        )
        delivery = WorldEvent.objects.create(
            run=self.run, sequence=2, simulation_time=160,
            kind='reception_response_delivered', actors=[self.guest.code],
            location=self.reception,
        )
        request.status = ReceptionServiceRequest.Status.DELIVERED
        request.response_delivered_at = 160
        request.closed_at = 160
        request.response_event = delivery
        request.response = {'result': 'no_current_update'}
        request.save(update_fields=['status', 'response_delivered_at', 'closed_at',
                                    'response_event', 'response'])
        need.status = ReceptionInquiryNeed.Status.ANSWERED
        need.answered_at = 160
        need.resolved_by_request = request
        need.save(update_fields=['status', 'answered_at', 'resolved_by_request'])

        self.assertEqual(request.response_event_id, delivery.pk)
        self.assertEqual(need.resolved_by_request_id, request.pk)

    def test_delivered_request_without_response_event_is_rejected(self):
        need = self.create_need()
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                self.create_request(
                    need=need, status=ReceptionServiceRequest.Status.DELIVERED,
                    service_started_at=100, response_delivered_at=160, closed_at=160,
                )

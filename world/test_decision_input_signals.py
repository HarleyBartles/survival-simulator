from copy import deepcopy

from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext

from world.models import Boundary, DecisionRequest
from world.services import _latest_applied_decisions, create_run, serialize_run


class DecisionInputSignalTests(TestCase):
    def setUp(self):
        self.run = create_run(person_count=12, seed=2026121307, provider="scripted")
        self.first_boundary = self.run.boundaries.order_by("sequence").first()
        self.first_boundary.simulation_time = self.run.simulation_time - 1
        self.first_boundary.save(update_fields=["simulation_time"])
        self.older_same_time_boundary = Boundary.objects.create(
            run=self.run,
            sequence=self.first_boundary.sequence + 1,
            simulation_time=self.run.simulation_time,
            base_revision=self.run.revision,
            status=Boundary.Status.APPLIED,
        )
        self.prior_boundary = Boundary.objects.create(
            run=self.run,
            sequence=self.first_boundary.sequence + 2,
            simulation_time=self.run.simulation_time,
            base_revision=self.run.revision,
            status=Boundary.Status.APPLIED,
        )
        self.other_time_prior_boundary = Boundary.objects.create(
            run=self.run,
            sequence=self.first_boundary.sequence + 3,
            simulation_time=self.run.simulation_time - 2,
            base_revision=self.run.revision,
            status=Boundary.Status.APPLIED,
        )
        self.latest_boundary = Boundary.objects.create(
            run=self.run,
            sequence=self.first_boundary.sequence + 4,
            simulation_time=self.run.simulation_time,
            base_revision=self.run.revision,
            status=Boundary.Status.FROZEN,
        )

    def add_history(self, person, *, prior_status=DecisionRequest.Status.APPLIED,
                    different_time=False, current_status=DecisionRequest.Status.PENDING,
                    change_current=False, include_latest_prior=True, include_older_prior=True,
                    latest_status=DecisionRequest.Status.APPLIED):
        previous = self.first_boundary.decisions.get(person=person)
        previous.status = prior_status
        previous.packet = deepcopy(previous.packet)
        previous.packet["request_id"] = f"first-{person.code}"
        previous.save(update_fields=["status", "packet"])

        older_packet = deepcopy(previous.packet)
        older_packet["request_id"] = f"older-prior-{person.code}"
        older_packet["older_input_marker"] = True
        if include_older_prior:
            DecisionRequest.objects.create(
                boundary=self.older_same_time_boundary,
                person=person,
                status=DecisionRequest.Status.APPLIED,
                packet=older_packet,
            )
        packet = deepcopy(previous.packet)
        packet["request_id"] = f"latest-prior-{person.code}"
        prior = None
        if include_latest_prior:
            prior_boundary = (self.other_time_prior_boundary if different_time
                              else self.prior_boundary)
            prior = DecisionRequest.objects.create(
                boundary=prior_boundary,
                person=person,
                status=latest_status,
                packet=packet,
            )
        current_packet = deepcopy(packet if prior is not None else previous.packet)
        current_packet["request_id"] = f"current-{person.code}"
        if change_current:
            current_packet["options"][0]["label"] += " (changed)"
        current = DecisionRequest.objects.create(
            boundary=self.latest_boundary,
            person=person,
            status=current_status,
            packet=current_packet,
        )
        return prior, current

    def test_exact_same_owner_same_time_packet_selects_latest_prior_and_keeps_pending(self):
        person = self.run.people.order_by("code").first()
        prior, current = self.add_history(person)
        event_count = self.run.events.count()
        run_status = self.run.status
        boundary_status = self.latest_boundary.status

        result = serialize_run(self.run)

        self.assertEqual(result["decision_input_signals"], [{
            "signal_code": "repeated_input_after_applied_choice",
            "simulation_time": self.run.simulation_time,
            "boundary_sequence": self.latest_boundary.sequence,
            "owner_code": person.code,
            "owner_name": person.name,
            "current_decision_id": current.pk,
            "previous_applied_decision_id": prior.pk,
        }])
        self.assertEqual({item["id"] for item in result["pending_decisions"]}, {current.pk})
        self.assertEqual(set(result["decision_input_signals"][0]), {
            "signal_code", "simulation_time", "boundary_sequence", "owner_code", "owner_name",
            "current_decision_id", "previous_applied_decision_id",
        })
        self.assertNotIn("packet", result["decision_input_signals"][0])
        self.assertNotIn("digest", result["decision_input_signals"][0])
        self.assertEqual(self.latest_boundary.decisions.get(pk=current.pk).status,
                         DecisionRequest.Status.PENDING)
        self.assertEqual(self.run.status, run_status)
        self.assertEqual(self.latest_boundary.status, boundary_status)
        self.assertEqual(self.run.events.count(), event_count)

    def test_changed_packet_wrong_time_unapplied_prior_applied_current_and_no_prior_are_excluded(self):
        people = list(self.run.people.order_by("code")[:5])
        changed_prior, _ = self.add_history(people[0], change_current=True)
        unapplied_prior, _ = self.add_history(
            people[1], prior_status=DecisionRequest.Status.FAILED, include_older_prior=False,
            latest_status=DecisionRequest.Status.FAILED,
        )
        applied_prior, _ = self.add_history(people[2], current_status=DecisionRequest.Status.APPLIED)
        wrong_time_prior, _ = self.add_history(people[3], different_time=True,
                                                include_older_prior=False)
        no_prior = DecisionRequest.objects.create(
            boundary=self.latest_boundary,
            person=people[4],
            status=DecisionRequest.Status.PENDING,
            packet=deepcopy(self.prior_boundary.decisions.get(person=people[0]).packet),
        )

        result = serialize_run(self.run)

        self.assertEqual(result["decision_input_signals"], [])
        self.assertIn(no_prior.pk, {item["id"] for item in result["pending_decisions"]})
        self.assertEqual(changed_prior.status, DecisionRequest.Status.APPLIED)
        self.assertEqual(unapplied_prior.status, DecisionRequest.Status.FAILED)
        self.assertEqual(applied_prior.status, DecisionRequest.Status.APPLIED)
        self.assertEqual(wrong_time_prior.status, DecisionRequest.Status.APPLIED)

    def test_partly_applied_latest_boundary_signals_only_its_unapplied_exact_match(self):
        people = list(self.run.people.order_by("code")[:2])
        _, pending = self.add_history(people[0])
        _, applied = self.add_history(people[1], current_status=DecisionRequest.Status.APPLIED)

        result = serialize_run(self.run)

        self.assertEqual([signal["current_decision_id"] for signal in result["decision_input_signals"]],
                         [pending.pk])
        self.assertEqual({item["id"] for item in result["pending_decisions"]}, {pending.pk, applied.pk})

    def test_latest_prior_lookup_returns_one_row_per_owner_in_one_query(self):
        people = list(self.run.people.order_by("code")[:8])
        expected = {}
        current = []
        for person in people:
            prior, decision = self.add_history(person)
            expected[person.pk] = prior.pk
            current.append(decision)

        with CaptureQueriesContext(connection) as queries:
            prior_rows = _latest_applied_decisions(
                self.latest_boundary, [decision.person_id for decision in current],
            )

        self.assertEqual(len(queries), 1)
        self.assertEqual(len(prior_rows), len(people))
        self.assertEqual({row.person_id: row.pk for row in prior_rows}, expected)

    def test_latest_prior_lookup_excludes_applied_decision_in_current_boundary(self):
        person = self.run.people.order_by("code").first()
        prior, current = self.add_history(person, current_status=DecisionRequest.Status.APPLIED)

        rows = _latest_applied_decisions(self.latest_boundary, [person.pk])

        self.assertEqual([row.pk for row in rows], [prior.pk])
        self.assertNotEqual(rows[0].pk, current.pk)

    def test_no_current_requests_or_applied_latest_boundary_has_no_signal(self):
        person = self.run.people.order_by("code").first()
        self.add_history(person)
        empty_boundary = Boundary.objects.create(
            run=self.run,
            sequence=self.latest_boundary.sequence + 1,
            simulation_time=self.run.simulation_time,
            base_revision=self.run.revision,
            status=Boundary.Status.FROZEN,
        )
        result = serialize_run(self.run)
        self.assertEqual(result["decision_input_signals"], [])
        self.assertEqual(result["pending_decisions"], [])

        self.latest_boundary = empty_boundary
        self.latest_boundary.status = Boundary.Status.APPLIED
        self.latest_boundary.save(update_fields=["status"])

        result = serialize_run(self.run)

        self.assertEqual(result["decision_input_signals"], [])
        self.assertEqual(result["pending_decisions"], [])

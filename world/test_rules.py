from django.test import SimpleTestCase
from pydantic import ValidationError

from world.codex import CODEX, EvidenceRecord, PersonState
from world.rules import build_options, build_packet, project_knowledge


def guest(needs=None):
    return PersonState(
        id="guest-1", name="Sam", role="guest", age=34, gender="nonbinary",
        party_code="party-a", conditions={"wet": True}, location_id="room-a",
        needs=needs or {"hunger": 0.15, "thirst": 0.1, "fatigue": 0.1,
                        "recreation": 0.7, "danger": 0.05},
        traits={"composure": 0.7, "risk_tolerance": 0.5, "social_preference": 0.5},
    )


def hotel_locations():
    return [
        {"id": "room-a", "name": "Room A", "activities": ["rest", "watch_tv", "read"],
         "access_roles": ["guest", "staff"], "party_code": "party-a", "setting": "private"},
        {"id": "room-b", "name": "Room B", "activities": ["rest", "watch_tv", "read"],
         "access_roles": ["guest", "staff"], "party_code": "party-b", "setting": "private"},
        {"id": "lounge", "name": "Lounge", "activities": ["drink", "watch_tv", "read", "play_games"],
         "access_roles": ["guest", "staff"], "setting": "communal"},
        {"id": "staff-room", "name": "Staff room", "activities": ["rest", "read"],
         "access_roles": ["staff"], "setting": "staff_only"},
    ]


class DriveDrivenOptionsTests(SimpleTestCase):
    def test_built_packet_carries_the_canonical_codex_terms(self):
        packet = build_packet("request-1", 64_800, guest(), hotel_locations(), [])

        self.assertEqual(packet.terms, CODEX)
        self.assertIn("not probability", packet.terms["pressure"])
        self.assertIn("64,800 seconds is Day 1 18:00", packet.terms["simulation_time"])

    def test_high_recreation_pressure_has_private_and_communal_activity_choices(self):
        options = build_options(guest(), hotel_locations())

        pairs = {(option.activity_code, option.target_location_id, option.setting) for option in options}
        self.assertIn(("watch_tv", None, "private"), pairs)
        self.assertIn(("read", None, "private"), pairs)
        self.assertIn(("watch_tv", "lounge", "communal"), pairs)
        self.assertIn(("play_games", "lounge", "communal"), pairs)

    def test_guest_options_respect_party_rooms_and_staff_only_access(self):
        options = build_options(guest(), hotel_locations())

        targets = {option.target_location_id for option in options}
        self.assertNotIn("room-b", targets)
        self.assertNotIn("staff-room", targets)

    def test_staff_can_access_guest_room_even_when_it_is_party_assigned(self):
        person = guest().model_copy(update={"id": "staff-1", "role": "staff", "party_code": None})

        options = build_options(person, hotel_locations())

        self.assertIn(("watch_tv", None), {(option.activity_code, option.target_location_id)
                                             for option in options})
        self.assertIn(("read", "staff-room"), {(option.activity_code, option.target_location_id)
                                                 for option in options})

    def test_rest_and_shelter_are_not_offered_without_justifying_pressure(self):
        person = guest(needs={"hunger": 0.15, "thirst": 0.1, "fatigue": 0.1,
                              "recreation": 0.1, "danger": 0.05})

        options = build_options(person, hotel_locations())

        self.assertNotIn("rest", {option.activity_code for option in options})
        self.assertNotIn("shelter", {option.activity_code for option in options})

    def test_person_pressure_values_must_use_the_declared_normalized_scale(self):
        with self.assertRaises(ValidationError):
            PersonState(id="guest-2", name="Taylor", role="guest", age=25, gender="female",
                        location_id="room", needs={"hunger": 1.2}, traits={})

    def test_evidence_can_keep_a_typed_json_fact_value(self):
        evidence = EvidenceRecord(owner_id="guest-1", subject_id="road", predicate="status",
                                  value={"state": "closed"}, kind="reported", source="reception",
                                  learned_at=50, effective_at=40)

        self.assertEqual(evidence.value, {"state": "closed"})

    def test_option_projected_to_person_uses_only_that_persons_evidence(self):
        evidence = [
            EvidenceRecord(owner_id="guest-1", subject_id="sam", predicate="role_belief", value="bartender",
                           kind="experienced", source="served_by_sam", learned_at=20, effective_at=20),
            EvidenceRecord(owner_id="guest-2", subject_id="sam", predicate="role_belief", value="security",
                           kind="reported", source="rumour_8", learned_at=21, effective_at=21),
        ]

        view = project_knowledge("guest-1", evidence)

        self.assertEqual(view, [{"subject_id": "sam", "predicate": "role_belief", "value": "bartender",
                                 "kind": "experienced", "source": "served_by_sam", "learned_at": 20,
                                 "effective_at": 20}])

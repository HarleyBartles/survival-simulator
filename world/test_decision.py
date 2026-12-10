from django.test import SimpleTestCase

from world.codex import CONTRACT_ID, CONTRACT_VERSION, DecisionOption, DecisionPacket, PersonState
from world.decision import DecisionError, JevProvider, ScriptedProvider


def packet():
    return DecisionPacket(
        request_id="request-1",
        contract_id=CONTRACT_ID,
        contract_version=CONTRACT_VERSION,
        simulation_time=64_800,
        person=PersonState(id="p1", name="Alex", role="guest", age=37, gender="male", conditions={"wet": True},
                           location_id="room-1",
                           needs={"hunger": 0.7, "thirst": 0.2, "fatigue": 0.1, "recreation": 0.1,
                                  "danger": 0.0}, traits={"composure": 0.5}),
        pressures={"hunger": 0.7, "thirst": 0.2, "fatigue": 0.1, "recreation": 0.1, "danger": 0.0},
        pressure_definitions={"hunger": {"meaning": "need for food"}},
        known_facts=[],
        options=[
            DecisionOption(id="eat", kind="eat", activity_code="eat", setting="dining", reason="hungry", label="Eat", estimated_duration_seconds=300),
            DecisionOption(id="drink", kind="drink", activity_code="drink", setting="communal", reason="thirsty", label="Drink", estimated_duration_seconds=300),
        ],
    )


class DecisionProviderTests(SimpleTestCase):
    def test_scripted_provider_selects_the_option_for_the_greatest_pressure(self):
        answer, evidence = ScriptedProvider().choose(packet())

        self.assertEqual(answer.option_id, "eat")
        self.assertEqual(evidence["provider"], "scripted")

    def test_jev_provider_sends_the_frozen_packet_and_accepts_only_an_offered_id(self):
        calls = []

        def transport(endpoint, body, headers, timeout):
            calls.append((endpoint, body, headers, timeout))
            return 200, {"model": "jev-prototype", "usage": {"input_tokens": 17}, "answers": {
                "request-1": {"type": "choice", "choice": "drink", "probabilities": {"eat": 0.1, "drink": 0.9}}
            }}

        answer, evidence = JevProvider(route="typesafe", api_key="test-key", transport=transport).choose(packet())

        self.assertEqual(answer.option_id, "drink")
        self.assertEqual(calls[0][0], "https://api.typesafe.ai/v1/systemone")
        self.assertEqual(calls[0][1]["questions"]["request-1"]["criteria"], {"eat": "Eat", "drink": "Drink"})
        self.assertEqual(evidence["usage"]["input_tokens"], 17)
        self.assertNotIn("test-key", str(evidence))

    def test_jev_provider_rejects_a_choice_that_was_not_in_the_frozen_packet(self):
        def transport(endpoint, body, headers, timeout):
            return 200, {"model": "jev-prototype", "usage": {}, "answers": {
                "request-1": {"type": "choice", "choice": "leave", "probabilities": {"eat": 0.5, "drink": 0.5}}
            }}

        provider = JevProvider(route="typesafe", api_key="test-key", transport=transport)
        with self.assertRaises(DecisionError) as error:
            provider.choose(packet())

        self.assertEqual(error.exception.code, "invalid_answer")

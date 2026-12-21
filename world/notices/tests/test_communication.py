import json
import os
import unittest
from unittest.mock import patch

import httpx

from world.notices.communication import (MAX_NOTICE_WORDS, NoticeGenerationError,
                                 generate_notice, generate_notice_composition,
                                 generate_notice_distribution, interpret_notice,
                                 notice_composition_prompt)


class NoticeGenerationTests(unittest.TestCase):
    claims = ["The restaurant cannot serve breakfast.",
              "The Head Chef reports the kitchen has run out of food."]

    def test_local_qwen_writes_one_bounded_notice_without_hosted_call(self):
        requests = []

        def respond(request):
            requests.append(request)
            self.assertEqual(request.url.path, "/api/generate")
            self.assertEqual(request.url.host, "qwen.test")
            body = json.loads(request.content)
            self.assertEqual(body["model"], "qwen3.5:4b")
            self.assertFalse(body["stream"])
            self.assertFalse(body["think"])
            self.assertEqual(body["options"]["num_predict"], 80)
            self.assertIn("The Head Chef reports", body["prompt"])
            return httpx.Response(200, json={"response": "Breakfast service is unavailable."})

        with patch.dict(os.environ, {
                "OLLAMA_BASE_URL": "http://qwen.test",
                "SYSTEM_ONE_OLLAMA_BASE_URL": "http://system-one.test",
        }):
            result = generate_notice(self.claims, transport=httpx.MockTransport(respond),
                                     hosted_api_key="test-key")

        self.assertEqual(result.text, "Breakfast service is unavailable.")
        self.assertEqual(result.provider, "ollama")
        self.assertEqual(result.fallback_reason, "")
        self.assertEqual([attempt.status for attempt in result.attempts], ["success"])
        self.assertEqual(len(requests), 1)

    def test_local_provider_failure_uses_hosted_qwen_and_preserves_fallback_reason(self):
        requests = []

        def respond(request):
            requests.append(request)
            if request.url.host == "127.0.0.1":
                return httpx.Response(503, json={"error": "unavailable"})
            self.assertEqual(request.url.host, "openrouter.ai")
            self.assertEqual(request.headers["Authorization"], "Bearer test-key")
            body = json.loads(request.content)
            self.assertEqual(body["model"], "qwen/qwen3.5-9b")
            return httpx.Response(200, json={"choices": [{"message": {
                "content": "Breakfast is unavailable. We do not know when service will resume."
            }}]})

        result = generate_notice(self.claims, transport=httpx.MockTransport(respond),
                                 hosted_api_key="test-key")

        self.assertEqual(result.provider, "openrouter")
        self.assertEqual(result.fallback_reason, "local_http_503")
        self.assertEqual([attempt.provider for attempt in result.attempts], ["ollama", "openrouter"])
        self.assertEqual([attempt.status for attempt in result.attempts], ["failed", "success"])
        self.assertEqual(len(requests), 2)

    def test_hosted_fallback_disables_reasoning_when_bounded_output_would_be_spent_on_thinking(self):
        hosted_requests = []

        def respond(request):
            if request.url.host == "127.0.0.1":
                return httpx.Response(503, json={"error": "unavailable"})
            body = json.loads(request.content)
            hosted_requests.append(body)
            if body.get("reasoning_effort") == "none":
                return httpx.Response(200, json={"choices": [{
                    "finish_reason": "stop",
                    "message": {"content": "Breakfast unavailable; no reopening time is known."},
                }]})
            return httpx.Response(200, json={"choices": [{
                "finish_reason": "length",
                "message": {"content": None},
            }]})

        result = generate_notice(self.claims, transport=httpx.MockTransport(respond),
                                 hosted_api_key="test-key")

        self.assertEqual(result.provider, "openrouter")
        self.assertEqual(result.text, "Breakfast unavailable; no reopening time is known.")
        self.assertEqual(hosted_requests[0]["max_tokens"], 80)
        self.assertEqual(hosted_requests[0]["reasoning_effort"], "none")

    def test_custom_hosted_model_does_not_receive_qwen_specific_reasoning_setting(self):
        hosted_requests = []

        def respond(request):
            if request.url.host == "127.0.0.1":
                return httpx.Response(503, json={"error": "unavailable"})
            body = json.loads(request.content)
            hosted_requests.append(body)
            if "reasoning_effort" in body:
                return httpx.Response(400, json={"error": "unsupported_parameter"})
            return httpx.Response(200, json={"choices": [{"message": {
                "content": "Breakfast unavailable; reopening time is unknown."
            }}]})

        result = generate_notice(self.claims, hosted_model="custom/model",
                                 transport=httpx.MockTransport(respond), hosted_api_key="test-key")

        self.assertEqual(result.provider, "openrouter")
        self.assertEqual(result.model, "custom/model")
        self.assertEqual(result.text, "Breakfast unavailable; reopening time is unknown.")
        self.assertNotIn("reasoning_effort", hosted_requests[0])

    def test_over_limit_text_is_not_truncated_and_total_failure_is_auditable(self):
        oversized = " ".join(f"word{index}" for index in range(MAX_NOTICE_WORDS + 1))
        hosted_outputs = []

        def respond(request):
            if request.url.host == "127.0.0.1":
                return httpx.Response(200, json={"response": oversized})
            hosted_outputs.append(request)
            return httpx.Response(200, json={"choices": [{"message": {"content": oversized}}]})

        with self.assertRaises(NoticeGenerationError) as raised:
            generate_notice(self.claims, transport=httpx.MockTransport(respond),
                            hosted_api_key="test-key")

        error = raised.exception
        self.assertEqual(error.fallback_reason, "local_word_limit_exceeded;hosted_word_limit_exceeded")
        self.assertEqual([attempt.error_code for attempt in error.attempts],
                         ["word_limit_exceeded", "word_limit_exceeded"])
        self.assertEqual([attempt.text for attempt in error.attempts], [oversized, oversized])
        self.assertEqual(len(hosted_outputs), 1)

    def test_missing_hosted_key_is_reported_after_local_failure_without_secret_leak(self):
        def respond(_request):
            return httpx.Response(500, text="local failure")

        with self.assertRaises(NoticeGenerationError) as raised:
            generate_notice(self.claims, transport=httpx.MockTransport(respond), hosted_api_key="")

        serialized = json.dumps(raised.exception.as_payload())
        self.assertEqual([attempt.error_code for attempt in raised.exception.attempts],
                         ["http_500", "missing_api_key"])
        self.assertEqual(raised.exception.attempts[0].raw_response, "local failure")
        self.assertNotIn("test-key", serialized)

    def test_empty_claim_bundle_is_rejected_before_a_provider_request(self):
        with self.assertRaises(ValueError):
            generate_notice([], transport=httpx.MockTransport(
                lambda _request: self.fail("provider must not be called")), hosted_api_key="test-key")

    def test_reader_interpretation_receives_only_raw_notice_and_reader_owned_context(self):
        prompts = []

        def respond(request):
            body = json.loads(request.content)
            prompts.append(body["prompt"])
            return httpx.Response(200, json={"response": json.dumps({
                "best_understanding": "Breakfast is unavailable, but the cause is not stated.",
                "uncertainty": 0.2,
            })})

        result = interpret_notice(
            "Breakfast is unavailable.", ["I tried breakfast and was not served."],
            transport=httpx.MockTransport(respond), hosted_api_key="test-key",
        )

        self.assertEqual(result.best_understanding,
                         "Breakfast is unavailable, but the cause is not stated.")
        self.assertEqual(result.uncertainty, 0.2)
        self.assertEqual(result.provider, "ollama")
        self.assertIn("I tried breakfast and was not served.", prompts[0])
        self.assertIn("Breakfast is unavailable.", prompts[0])
        self.assertNotIn("Head Chef reports", prompts[0])
        self.assertNotIn("no restock or reopening", prompts[0])

    def test_invalid_reader_interpretation_uses_hosted_fallback_and_records_local_failure(self):
        def respond(request):
            if request.url.host == "127.0.0.1":
                return httpx.Response(200, json={"response": "not json"})
            return httpx.Response(200, json={"choices": [{"message": {"content": json.dumps({
                "best_understanding": "The kitchen cannot serve breakfast.", "uncertainty": 0.4,
            })}}]})

        result = interpret_notice(
            "Breakfast unavailable", [], transport=httpx.MockTransport(respond),
            hosted_api_key="test-key",
        )

        self.assertEqual(result.provider, "openrouter")
        self.assertEqual(result.fallback_reason, "local_invalid_interpretation_json")
        self.assertEqual(result.attempts[0].status, "invalid")
        self.assertEqual(result.attempts[0].error_code, "invalid_interpretation_json")
        self.assertEqual(result.attempts[1].status, "success")

    def test_uncertainty_outside_range_is_structurally_invalid_not_clamped(self):
        def respond(_request):
            return httpx.Response(200, json={"response": json.dumps({
                "best_understanding": "Breakfast is unavailable.", "uncertainty": 4,
            })})

        with self.assertRaises(NoticeGenerationError) as raised:
            interpret_notice("Breakfast unavailable", [], transport=httpx.MockTransport(respond),
                             hosted_api_key="")

        self.assertEqual(raised.exception.attempts[0].error_code, "invalid_uncertainty")


class NoticeCompositionTests(unittest.TestCase):
    def test_shared_audience_prompt_is_neutral_for_mirrored_guest_and_staff_boards(self):
        prompt = notice_composition_prompt(
            ["restaurant_meal_service_unavailable"], "shared",
        )

        self.assertIn("spanning guests and staff", prompt)
        self.assertIn("avoid wording addressed only to either group", prompt)

    def test_mirror_composes_once_with_neutral_style_and_copies_identical_text(self):
        prompts = []

        def respond(request):
            prompt = json.loads(request.content)["prompt"]
            prompts.append(prompt)
            self.assertIn("Audience: shared.", prompt)
            return httpx.Response(200, json={"response": json.dumps({
                "phrase_ids": ["status.breakfast_unavailable"],
            })})

        result = generate_notice_distribution(
            "mirror",
            [
                ("staffroom-information-board", ["restaurant_meal_service_unavailable"]),
                ("reception-information-board", ["restaurant_meal_service_unavailable"]),
            ],
            board_audiences={
                "staffroom-information-board": "staff",
                "reception-information-board": "public",
            },
            local_url="http://qwen.test", transport=httpx.MockTransport(respond),
            hosted_api_key="",
        )

        self.assertEqual(len(prompts), 1)
        self.assertEqual(set(result), {
            "reception-information-board", "staffroom-information-board",
        })
        self.assertEqual(result["reception-information-board"].text,
                         result["staffroom-information-board"].text)
        self.assertEqual(result["reception-information-board"].text,
                         "Breakfast service is unavailable.")

    def test_per_board_composes_each_audience_and_claim_bundle_separately(self):
        prompts = []

        def respond(request):
            prompt = json.loads(request.content)["prompt"]
            prompts.append(prompt)
            if "head_chef_reported_food_shortage" in prompt:
                phrase_ids = ["source.chef_reports_shortage",
                              "status.breakfast_unavailable"]
            else:
                phrase_ids = ["status.breakfast_unavailable"]
            return httpx.Response(200, json={"response": json.dumps({
                "phrase_ids": phrase_ids,
            })})

        result = generate_notice_distribution(
            "per_board",
            [
                ("staffroom-information-board",
                 ["restaurant_meal_service_unavailable",
                  "head_chef_reported_food_shortage"]),
                ("reception-information-board",
                 ["restaurant_meal_service_unavailable"]),
            ],
            board_audiences={
                "staffroom-information-board": "staff",
                "reception-information-board": "public",
            },
            local_url="http://qwen.test", transport=httpx.MockTransport(respond),
            hosted_api_key="",
        )

        self.assertEqual(len(prompts), 2)
        self.assertIn("Audience: public.", prompts[0])
        self.assertIn("Audience: staff.", prompts[1])
        self.assertNotEqual(result["reception-information-board"].text,
                            result["staffroom-information-board"].text)

    def test_no_distribution_and_invalid_mirroring_make_no_provider_call(self):
        def unexpected(_request):
            self.fail("provider must not be called for no-post or invalid distribution")

        transport = httpx.MockTransport(unexpected)
        self.assertEqual(generate_notice_distribution("none", [], transport=transport), {})

        with self.assertRaises(ValueError):
            generate_notice_distribution(
                "mirror",
                [
                    ("reception-information-board",
                     ["restaurant_meal_service_unavailable"]),
                    ("staffroom-information-board",
                     ["restaurant_meal_service_unavailable",
                      "head_chef_reported_food_shortage"]),
                ],
                board_audiences={
                    "reception-information-board": "public",
                    "staffroom-information-board": "staff",
                },
                transport=transport,
            )

    def test_board_assignment_cannot_override_fixed_audience(self):
        def unexpected(_request):
            self.fail("invalid board/audience assignment must fail before provider call")

        with self.assertRaises(ValueError):
            generate_notice_distribution(
                "per_board",
                [("reception-information-board", "staff",
                  ["restaurant_meal_service_unavailable"])],
                transport=httpx.MockTransport(unexpected), hosted_api_key="",
            )

    def test_qwen_selects_only_approved_phrases_and_renderer_controls_sign_text(self):
        requests = []

        def respond(request):
            body = json.loads(request.content)
            requests.append(body)
            self.assertIn('Audience: staff.', body["prompt"])
            self.assertIn('Required claim IDs: ["restaurant_meal_service_unavailable", '
                          '"head_chef_reported_food_shortage"]', body["prompt"])
            self.assertNotIn("reopening_time_unknown", body["prompt"])
            return httpx.Response(200, json={"response": json.dumps({
                "phrase_ids": ["source.chef_reports_shortage", "status.breakfast_unavailable"],
            })})

        result = generate_notice_composition(
            ["restaurant_meal_service_unavailable", "head_chef_reported_food_shortage"],
            "staff", local_url="http://qwen.test", transport=httpx.MockTransport(respond),
            hosted_api_key="test-key",
        )

        self.assertEqual(result.text, (
            "The Head Chef reports the kitchen has run out of food. "
            "Breakfast service is unavailable."
        ))
        self.assertEqual(result.phrase_ids,
                         ("source.chef_reports_shortage", "status.breakfast_unavailable"))
        self.assertEqual(len(requests), 1)

    def test_unapproved_phrase_id_fails_closed_before_any_notice_text_is_returned(self):
        def respond(_request):
            return httpx.Response(200, json={"response": json.dumps({
                "phrase_ids": ["status.breakfast_unavailable", "invented.claim"],
            })})

        with self.assertRaises(NoticeGenerationError) as raised:
            generate_notice_composition(
                ["restaurant_meal_service_unavailable", "head_chef_reported_food_shortage"],
                "public", local_url="http://qwen.test", transport=httpx.MockTransport(respond),
                hosted_api_key="",
            )

        self.assertEqual(raised.exception.attempts[0].error_code,
                         "unsupported_or_duplicate_phrase_id")
        self.assertEqual(raised.exception.attempts[0].status, "invalid")

    def test_missing_claim_phrase_fails_closed(self):
        def respond(_request):
            return httpx.Response(200, json={"response": json.dumps({
                "phrase_ids": ["status.breakfast_unavailable"],
            })})

        with self.assertRaises(NoticeGenerationError) as raised:
            generate_notice_composition(
                ["restaurant_meal_service_unavailable", "head_chef_reported_food_shortage"],
                "public", local_url="http://qwen.test", transport=httpx.MockTransport(respond),
                hosted_api_key="",
            )

        self.assertEqual(raised.exception.attempts[0].error_code,
                         "phrase_claim_coverage_mismatch")

    def test_free_form_text_or_extra_output_fields_are_rejected(self):
        def respond(_request):
            return httpx.Response(200, json={"response": json.dumps({
                "phrase_ids": ["status.breakfast_unavailable"],
                "text": "The Head Chef says something else.",
            })})

        with self.assertRaises(NoticeGenerationError) as raised:
            generate_notice_composition(
                ["restaurant_meal_service_unavailable"], "public",
                local_url="http://qwen.test", transport=httpx.MockTransport(respond),
                hosted_api_key="",
            )

        self.assertEqual(raised.exception.attempts[0].error_code,
                         "invalid_phrase_composition_shape")

    def test_empty_or_unsupported_claims_fail_before_provider_call(self):
        def unexpected(_request):
            self.fail("provider must not be called for unsupported claims")

        transport = httpx.MockTransport(unexpected)
        with self.assertRaises(ValueError):
            generate_notice_composition([], "public", transport=transport)
        with self.assertRaises(ValueError):
            generate_notice_composition(["unknown_claim"], "public", transport=transport)
        with self.assertRaises(ValueError):
            generate_notice_composition(
                ["restaurant_meal_service_unavailable"], "private", transport=transport,
            )


if __name__ == "__main__":
    unittest.main()

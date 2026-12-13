import json
import os
import unittest
from unittest.mock import patch

import httpx

from world.communication import (MAX_NOTICE_WORDS, NoticeGenerationError,
                                 generate_notice, interpret_notice)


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


if __name__ == "__main__":
    unittest.main()

import unittest
from unittest import mock

from python.vsd_oss.config import LlmConfig
from python.vsd_oss.llm_arbiter import OllamaArbiter


class LlmArbiterTests(unittest.TestCase):
    def test_parse_response_accepts_ollama_message_content(self) -> None:
        arbiter = OllamaArbiter(LlmConfig(enabled=True))
        decision = arbiter._parse_response(
            '{"message":{"role":"assistant","content":"{\\"mask\\": true, \\"entity_type\\": \\"PERSON\\", \\"confidence\\": 0.87, \\"reason\\": \\"name_field\\"}"}}'
        )
        self.assertIsNotNone(decision)
        assert decision is not None
        self.assertTrue(decision.mask)
        self.assertEqual(decision.entity_type, "PERSON")
        self.assertEqual(decision.reason, "name_field")
        self.assertFalse(decision.cached)

    @mock.patch.object(OllamaArbiter, "_post_json")
    def test_review_text_uses_low_latency_options_by_default(self, mock_post_json) -> None:
        mock_post_json.return_value = '{"message":{"role":"assistant","content":"{\\"mask\\": true, \\"entity_type\\": \\"PERSON\\", \\"confidence\\": 0.8, \\"reason\\": \\"ok\\"}"}}'
        arbiter = OllamaArbiter(LlmConfig(enabled=True, warmup=False))

        arbiter.review_text("姓名：张三", "PERSON", ["客户信息"])

        payload = mock_post_json.call_args.args[0]
        self.assertFalse(payload["think"])
        self.assertFalse(payload["stream"])
        self.assertEqual(payload["options"]["num_predict"], 80)
        self.assertEqual(payload["options"]["temperature"], 0.0)

    @mock.patch.object(OllamaArbiter, "_post_json")
    def test_review_text_marks_cached_decisions(self, mock_post_json) -> None:
        mock_post_json.return_value = '{"message":{"role":"assistant","content":"{\\"mask\\": true, \\"entity_type\\": \\"ADDRESS\\", \\"confidence\\": 0.8, \\"reason\\": \\"ok\\"}"}}'
        arbiter = OllamaArbiter(LlmConfig(enabled=True, warmup=False))

        first = arbiter.review_text("闄勮繎鍦板浘", "ADDRESS", [])
        second = arbiter.review_text("闄勮繎鍦板浘", "ADDRESS", [])

        self.assertIsNotNone(first)
        self.assertIsNotNone(second)
        assert first is not None
        assert second is not None
        self.assertFalse(first.cached)
        self.assertTrue(second.cached)
        mock_post_json.assert_called_once()

    def test_build_headers_supports_api_key(self) -> None:
        arbiter = OllamaArbiter(
            LlmConfig(
                enabled=True,
                api_key="secret-token",
                api_key_header="X-API-Key",
                api_key_prefix="",
            )
        )
        headers = arbiter._build_headers()
        self.assertEqual(headers["Content-Type"], "application/json")
        self.assertEqual(headers["X-API-Key"], "secret-token")


if __name__ == "__main__":
    unittest.main()

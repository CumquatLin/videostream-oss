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


if __name__ == "__main__":
    unittest.main()

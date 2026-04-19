import unittest
from unittest import mock

from python.vsd_oss.config import LlmConfig, PrivacyConfig
from python.vsd_oss.llm_arbiter import ArbitrationDecision
from python.vsd_oss.models import TextRegion
from python.vsd_oss.pii import PrivacyClassifier, classify_text


class PiiRuleTests(unittest.TestCase):
    def test_phone_number_rule(self) -> None:
        match = classify_text("\u8054\u7cfb\u7535\u8bdd\uff1a13000000000")
        self.assertIsNotNone(match)
        self.assertEqual(match.entity_type, "PHONE_NUMBER")

    def test_id_card_rule(self) -> None:
        match = classify_text("\u8eab\u4efd\u8bc1\u53f7\uff1a00000000000000000X")
        self.assertIsNotNone(match)
        self.assertEqual(match.entity_type, "ID_CARD")

    def test_name_keyword_rule(self) -> None:
        match = classify_text("\u59d3\u540d\uff1a\u5f20\u4e09")
        self.assertIsNotNone(match)
        self.assertEqual(match.entity_type, "PERSON")

    def test_contact_name_keyword_rule(self) -> None:
        match = classify_text("\u8054\u7cfb\u4eba\uff1a\u674e\u56db")
        self.assertIsNotNone(match)
        self.assertEqual(match.entity_type, "PERSON")

    def test_name_label_format_rule_in_high_speed_mode(self) -> None:
        match = classify_text("\u59d3\u540d\uff1a\u738b\u4e94", name_detection_mode="high_speed")
        self.assertIsNotNone(match)
        self.assertEqual(match.entity_type, "PERSON")
        assert match is not None
        self.assertEqual(match.reason, "name_label_format")

    def test_location_keyword_rule(self) -> None:
        match = classify_text("\u9644\u8fd1\u5730\u56fe")
        self.assertIsNotNone(match)
        self.assertEqual(match.entity_type, "ADDRESS")

    def test_checkin_location_keyword_rule(self) -> None:
        match = classify_text(
            "\u8bf7\u524d\u5f80\u7b7e\u5230\u5730\u70b9",
            ["\u7b7e\u5230\u5730\u70b9"],
        )
        self.assertIsNotNone(match)
        self.assertEqual(match.entity_type, "ADDRESS")

    def test_region_chain_matches_address(self) -> None:
        match = classify_text("\u5b89\u5fbd\u7701-\u5408\u80a5\u5e02-\u5305\u6cb3\u533a")
        self.assertIsNotNone(match)
        self.assertEqual(match.entity_type, "ADDRESS")

    def test_non_location_city_word_does_not_match_address(self) -> None:
        self.assertIsNone(classify_text("\u5e02\u653f\u516c\u7528\u5de5\u7a0b"))
        self.assertIsNone(classify_text("\u53ea\u6709\u5e02\u7ea7\u590d\u6838"))

    def test_custom_mask_term_matches_generic_text(self) -> None:
        match = classify_text(
            "\u8fd9\u91cc\u662f\u65b0\u589e\u6309\u94ae",
            custom_mask_terms=["\u65b0\u589e"],
        )
        self.assertIsNotNone(match)
        self.assertEqual(match.entity_type, "CUSTOM_TEXT")

    def test_custom_mask_term_can_be_disabled(self) -> None:
        match = classify_text(
            "\u8fd9\u91cc\u662f\u65b0\u589e\u6309\u94ae",
            custom_mask_terms=["\u65b0\u589e"],
            enable_custom_mask_terms=False,
        )
        self.assertIsNone(match)

    @mock.patch("python.vsd_oss.pii.OllamaArbiter")
    def test_llm_mode_can_reject_rule_match(self, mock_arbiter_cls) -> None:
        mock_arbiter = mock_arbiter_cls.return_value
        mock_arbiter.review_text.return_value = ArbitrationDecision(
            mask=False,
            entity_type=None,
            reason="ordinary_business_text",
            confidence=0.91,
        )
        classifier = PrivacyClassifier(
            PrivacyConfig(mode="llm", enable_presidio=False, enabled_entities=["PERSON", "ADDRESS", "CUSTOM_TEXT"]),
            LlmConfig(enabled=True, review_entities=["PERSON", "ADDRESS", "CUSTOM_TEXT"]),
        )

        detections = classifier.classify_regions(
            [TextRegion(text="\u59d3\u540d\uff1a\u8fd0\u8425\u6982\u89c8", score=0.92, bbox=(0, 0, 20, 10))]
        )

        self.assertEqual(detections, [])
        mock_arbiter.review_text.assert_called_once()
        events = classifier.consume_llm_events()
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0].mode, "llm")
        self.assertEqual(events[0].outcome, "decision")
        self.assertFalse(events[0].mask)
        self.assertEqual(events[0].reason, "ordinary_business_text")
        self.assertEqual(classifier.consume_llm_events(), [])

    @mock.patch("python.vsd_oss.pii.OllamaArbiter")
    def test_llm_mode_can_promote_address_without_rule_match(self, mock_arbiter_cls) -> None:
        mock_arbiter = mock_arbiter_cls.return_value
        mock_arbiter.review_text.return_value = ArbitrationDecision(
            mask=True,
            entity_type="ADDRESS",
            reason="page_context_location",
            confidence=0.88,
        )
        classifier = PrivacyClassifier(
            PrivacyConfig(mode="llm", enable_presidio=False, enabled_entities=["ADDRESS"]),
            LlmConfig(enabled=True, review_entities=["ADDRESS"]),
        )

        detections = classifier.classify_regions(
            [
                TextRegion(text="\u7b7e\u5230\u5730\u70b9\uff1a\u4e07\u8fbe\u5e7f\u573a", score=0.90, bbox=(0, 0, 20, 10)),
                TextRegion(text="\u4e9a\u57f9\u8bad\u5b66\u6821\u4e09\u697c", score=0.94, bbox=(0, 12, 30, 22)),
            ]
        )

        self.assertEqual(len(detections), 2)
        self.assertTrue(all(item.entity_type == "ADDRESS" for item in detections))

    @mock.patch("python.vsd_oss.pii.OllamaArbiter")
    def test_llm_mode_skips_unmatched_texts_by_default(self, mock_arbiter_cls) -> None:
        mock_arbiter = mock_arbiter_cls.return_value
        classifier = PrivacyClassifier(
            PrivacyConfig(mode="llm", enable_presidio=False, enabled_entities=["ADDRESS"]),
            LlmConfig(enabled=True, review_entities=["ADDRESS"], allow_promotion_without_rule=False),
        )

        detections = classifier.classify_regions(
            [TextRegion(text="\u666e\u901a\u6309\u94ae", score=0.95, bbox=(0, 0, 20, 10))]
        )

        self.assertEqual(detections, [])
        mock_arbiter.review_text.assert_not_called()

    @mock.patch("python.vsd_oss.pii.OllamaArbiter")
    def test_llm_mode_limits_reviews_per_frame(self, mock_arbiter_cls) -> None:
        mock_arbiter = mock_arbiter_cls.return_value
        mock_arbiter.review_text.return_value = ArbitrationDecision(
            mask=True,
            entity_type="ADDRESS",
            reason="ok",
            confidence=0.9,
        )
        classifier = PrivacyClassifier(
            PrivacyConfig(mode="llm", enable_presidio=False, enabled_entities=["ADDRESS"]),
            LlmConfig(enabled=True, review_entities=["ADDRESS"], max_reviews_per_frame=1),
        )

        classifier.classify_regions(
            [
                TextRegion(text="\u8bf7\u524d\u5f80\u7b7e\u5230\u5730\u70b9", score=0.9, bbox=(0, 0, 20, 10)),
                TextRegion(text="\u9644\u8fd1\u5730\u56fe", score=0.9, bbox=(0, 12, 20, 22)),
            ]
        )

        mock_arbiter.review_text.assert_called_once()

    @mock.patch("python.vsd_oss.pii.OllamaArbiter")
    def test_combined_mode_preserves_rule_result_when_llm_returns_none(self, mock_arbiter_cls) -> None:
        mock_arbiter = mock_arbiter_cls.return_value
        mock_arbiter.review_text.return_value = None
        classifier = PrivacyClassifier(
            PrivacyConfig(mode="combined", enable_presidio=False, enabled_entities=["ADDRESS"]),
            LlmConfig(enabled=True, review_entities=["ADDRESS"]),
        )

        detections = classifier.classify_regions(
            [TextRegion(text="\u9644\u8fd1\u5730\u56fe", score=0.95, bbox=(0, 0, 20, 10))]
        )

        self.assertEqual(len(detections), 1)
        self.assertEqual(detections[0].entity_type, "ADDRESS")
        mock_arbiter.review_text.assert_called_once()
        events = classifier.consume_llm_events()
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0].mode, "combined")
        self.assertEqual(events[0].outcome, "no_response")

    @mock.patch("python.vsd_oss.pii.OllamaArbiter")
    def test_high_security_mode_reviews_texts_without_rule_hits(self, mock_arbiter_cls) -> None:
        mock_arbiter = mock_arbiter_cls.return_value
        mock_arbiter.review_text.return_value = ArbitrationDecision(
            mask=True,
            entity_type="PERSON",
            reason="cloud_high_security",
            confidence=0.92,
        )
        classifier = PrivacyClassifier(
            PrivacyConfig(mode="high_security", enable_presidio=False, enabled_entities=["PERSON"]),
            LlmConfig(enabled=True, security_review_all_texts=True, review_entities=["PERSON", "ADDRESS", "CUSTOM_TEXT"]),
        )

        detections = classifier.classify_regions(
            [TextRegion(text="\u5f20\u4e09", score=0.9, bbox=(0, 0, 20, 10))]
        )

        self.assertEqual(len(detections), 1)
        self.assertEqual(detections[0].entity_type, "PERSON")
        events = classifier.consume_llm_events()
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0].mode, "high_security")

    def test_default_threshold_filters_low_confidence_detection(self) -> None:
        classifier = PrivacyClassifier(
            PrivacyConfig(enable_presidio=False, enabled_entities=["ADDRESS"], default_threshold=0.85)
        )

        detections = classifier.classify_regions(
            [TextRegion(text="\u9644\u8fd1\u5730\u56fe", score=0.82, bbox=(0, 0, 20, 10))]
        )

        self.assertEqual(detections, [])

    def test_entity_threshold_overrides_default_threshold(self) -> None:
        classifier = PrivacyClassifier(
            PrivacyConfig(
                enable_presidio=False,
                enabled_entities=["ADDRESS"],
                default_threshold=0.9,
                entity_thresholds={"ADDRESS": 0.8},
            )
        )

        detections = classifier.classify_regions(
            [TextRegion(text="\u9644\u8fd1\u5730\u56fe", score=0.79, bbox=(0, 0, 20, 10))]
        )

        self.assertEqual(len(detections), 1)
        self.assertEqual(detections[0].entity_type, "ADDRESS")

    def test_high_ocr_score_does_not_bypass_entity_threshold(self) -> None:
        classifier = PrivacyClassifier(
            PrivacyConfig(enable_presidio=False, enabled_entities=["ADDRESS"], default_threshold=0.85)
        )

        detections = classifier.classify_regions(
            [TextRegion(text="\u9644\u8fd1\u5730\u56fe", score=0.99, bbox=(0, 0, 20, 10))]
        )

        self.assertEqual(detections, [])


if __name__ == "__main__":
    unittest.main()

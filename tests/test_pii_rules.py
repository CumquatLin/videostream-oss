import unittest
from unittest import mock

from python.vsd_oss.config import LlmConfig, PrivacyConfig
from python.vsd_oss.llm_arbiter import ArbitrationDecision
from python.vsd_oss.models import TextRegion
from python.vsd_oss.pii import PrivacyClassifier, classify_text


class PiiRuleTests(unittest.TestCase):
    def test_phone_number_rule(self) -> None:
        match = classify_text("联系电话：13000000000")
        self.assertIsNotNone(match)
        self.assertEqual(match.entity_type, "PHONE_NUMBER")

    def test_id_card_rule(self) -> None:
        match = classify_text("身份证号：00000000000000000X")
        self.assertIsNotNone(match)
        self.assertEqual(match.entity_type, "ID_CARD")

    def test_name_keyword_rule(self) -> None:
        match = classify_text("姓名：张三")
        self.assertIsNotNone(match)
        self.assertEqual(match.entity_type, "PERSON")

    def test_contact_name_keyword_rule(self) -> None:
        match = classify_text("联系人：李四")
        self.assertIsNotNone(match)
        self.assertEqual(match.entity_type, "PERSON")

    def test_location_keyword_rule(self) -> None:
        match = classify_text("附近地图")
        self.assertIsNotNone(match)
        self.assertEqual(match.entity_type, "ADDRESS")

    def test_checkin_location_keyword_rule(self) -> None:
        match = classify_text("请前往签到地点", ["签到地点"])
        self.assertIsNotNone(match)
        self.assertEqual(match.entity_type, "ADDRESS")

    def test_region_chain_matches_address(self) -> None:
        match = classify_text("安徽省-合肥市-包河区")
        self.assertIsNotNone(match)
        self.assertEqual(match.entity_type, "ADDRESS")

    def test_non_location_city_word_does_not_match_address(self) -> None:
        self.assertIsNone(classify_text("市政公用工程"))
        self.assertIsNone(classify_text("只有市级复核"))

    def test_custom_mask_term_matches_generic_text(self) -> None:
        match = classify_text("这里是新增按钮", custom_mask_terms=["新增"])
        self.assertIsNotNone(match)
        self.assertEqual(match.entity_type, "CUSTOM_TEXT")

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

        detections = classifier.classify_regions([TextRegion(text="姓名：运营概览", score=0.92, bbox=(0, 0, 20, 10))])

        self.assertEqual(detections, [])
        mock_arbiter.review_text.assert_called_once()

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
                TextRegion(text="签到地点：万达广场", score=0.90, bbox=(0, 0, 20, 10)),
                TextRegion(text="亚培训学校三楼", score=0.94, bbox=(0, 12, 30, 22)),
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

        detections = classifier.classify_regions([TextRegion(text="普通按钮", score=0.95, bbox=(0, 0, 20, 10))])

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
                TextRegion(text="请前往签到地点", score=0.9, bbox=(0, 0, 20, 10)),
                TextRegion(text="附近地图", score=0.9, bbox=(0, 12, 20, 22)),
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

        detections = classifier.classify_regions([TextRegion(text="附近地图", score=0.95, bbox=(0, 0, 20, 10))])

        self.assertEqual(len(detections), 1)
        self.assertEqual(detections[0].entity_type, "ADDRESS")
        mock_arbiter.review_text.assert_called_once()

    def test_default_threshold_filters_low_confidence_detection(self) -> None:
        classifier = PrivacyClassifier(
            PrivacyConfig(enable_presidio=False, enabled_entities=["ADDRESS"], default_threshold=0.85)
        )

        detections = classifier.classify_regions([TextRegion(text="附近地图", score=0.82, bbox=(0, 0, 20, 10))])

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

        detections = classifier.classify_regions([TextRegion(text="附近地图", score=0.79, bbox=(0, 0, 20, 10))])

        self.assertEqual(len(detections), 1)
        self.assertEqual(detections[0].entity_type, "ADDRESS")

    def test_high_ocr_score_does_not_bypass_entity_threshold(self) -> None:
        classifier = PrivacyClassifier(
            PrivacyConfig(enable_presidio=False, enabled_entities=["ADDRESS"], default_threshold=0.85)
        )

        detections = classifier.classify_regions([TextRegion(text="附近地图", score=0.99, bbox=(0, 0, 20, 10))])

        self.assertEqual(detections, [])


if __name__ == "__main__":
    unittest.main()

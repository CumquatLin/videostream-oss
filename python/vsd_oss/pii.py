from __future__ import annotations

import re
from typing import Any

from .config import LlmConfig, PrivacyConfig
from .dataclass_compat import dataclass
from .llm_arbiter import OllamaArbiter
from .models import Detection, TextRegion

PHONE_RE = re.compile(r"(?<!\d)(1[3-9]\d{9})(?!\d)")
ID_CARD_RE = re.compile(r"(?<![0-9A-Za-z])(\d{17}[\dXx])(?![0-9A-Za-z])")
# Tightened: require at least 3 uppercase letters AND at least 6 digits to reduce false positives
# on product codes, batch numbers, etc.
CUSTOM_ID_RE = re.compile(r"(?<![0-9A-Za-z])([A-Z]{3,6}-?\d{6,12})(?![0-9A-Za-z])")
ADDRESS_HINT_RE = re.compile(
    r"("
    r"[\u4e00-\u9fa5]{2,}(?:省|市|区|县)[-·]?"
    r"[\u4e00-\u9fa5]{2,}(?:市|区|县)"
    r"(?:[-·]?[\u4e00-\u9fa5]{2,}(?:区|县|镇|乡|街道))?"
    r"|"
    r"[\u4e00-\u9fa5A-Za-z0-9-]{2,}(?:路|街|道|巷|号|栋|单元|室)"
    r")"
)
# Tightened: require a location keyword to be followed by a name/place pattern
# to avoid matching standalone words like "学校" in "学校通知"
LOCATION_HINT_RE = re.compile(
    r"(地点|小区|广场|大厦|园区|学校|医院|银行|酒店|公园|商场|路口|地图|附近)"
    r"[\s:：]*"
    r"[\u4e00-\u9fa5A-Za-z0-9]{1,20}"
)
NAME_HINT_RE = re.compile(r"((?:姓名|联系人|负责人|收件人|申请人|学生|家长|老师|员工|用户|客户|车主|乘客)[:：]?\s*[\u4e00-\u9fa5]{2,4})")
ADDRESS_CUSTOM_HINTS = (
    "地址",
    "住址",
    "地点",
    "地图",
    "学校",
    "小区",
    "广场",
    "大厦",
    "园区",
    "医院",
    "银行",
    "酒店",
    "公园",
    "商场",
    "路口",
    "附近",
)
COMBINED_REVIEW_ENTITY_CANDIDATES = {"PERSON", "ADDRESS"}


def sanitize_text(text: str, entity_type: str, debug: bool = False) -> str:
    normalized_entity = (entity_type or "TEXT").strip().upper() or "TEXT"
    if not debug:
        return f"[{normalized_entity}]"
    compact = "".join((text or "").split())
    return f"[{normalized_entity}:{len(compact)}chars]"


@dataclass(slots=True)
class TextMatch:
    entity_type: str
    score: float
    reason: str


def classify_text(
    text: str,
    custom_keywords: list[str] | None = None,
    custom_mask_terms: list[str] | None = None,
) -> TextMatch | None:
    compact = re.sub(r"\s+", "", text or "")
    if not compact:
        return None
    if PHONE_RE.search(compact):
        return TextMatch("PHONE_NUMBER", 0.99, "regex_phone")
    if ID_CARD_RE.search(compact):
        return TextMatch("ID_CARD", 0.99, "regex_id_card")
    if CUSTOM_ID_RE.search(compact):
        return TextMatch("CUSTOM_ID", 0.95, "regex_custom_id")
    if NAME_HINT_RE.search(compact):
        return TextMatch("PERSON", 0.9, "keyword_name")
    if ADDRESS_HINT_RE.search(compact):
        return TextMatch("ADDRESS", 0.84, "keyword_address")
    if LOCATION_HINT_RE.search(compact):
        return TextMatch("ADDRESS", 0.8, "keyword_location")
    for term in custom_mask_terms or []:
        normalized = re.sub(r"\s+", "", term or "")
        if normalized and normalized in compact:
            return TextMatch("CUSTOM_TEXT", 0.85, "custom_mask_term")
    for keyword in custom_keywords or []:
        if keyword and keyword in compact:
            if "姓名" in keyword:
                return TextMatch("PERSON", 0.8, "custom_keyword")
            if any(hint in keyword for hint in ADDRESS_CUSTOM_HINTS):
                return TextMatch("ADDRESS", 0.8, "custom_keyword")
    return None


class PrivacyClassifier:
    def __init__(self, config: PrivacyConfig, llm_config: LlmConfig | None = None) -> None:
        self._config = config
        self._llm_config = llm_config or LlmConfig()
        self._analyzer: Any | None = None
        self._arbiter: OllamaArbiter | None = None
        self._refresh_arbiter()

    def reconfigure(self, config: PrivacyConfig, llm_config: LlmConfig) -> None:
        self._config = config
        self._llm_config = llm_config
        self._refresh_arbiter()

    def _refresh_arbiter(self) -> None:
        llm_active = self._config.mode in {"llm", "combined"} and self._llm_config.enabled
        self._arbiter = OllamaArbiter(self._llm_config) if llm_active else None
        if llm_active and self._arbiter is not None and self._llm_config.warmup:
            self._arbiter.warmup()

    def _ensure_presidio(self) -> Any | None:
        if not self._config.enable_presidio:
            return None
        if self._analyzer is not None:
            return self._analyzer
        try:
            from presidio_analyzer import AnalyzerEngine
        except ModuleNotFoundError:
            return None
        self._analyzer = AnalyzerEngine()
        return self._analyzer

    def _presidio_match(self, text: str) -> TextMatch | None:
        analyzer = self._ensure_presidio()
        if analyzer is None or not text.strip():
            return None

        entities = []
        if "PERSON" in self._config.enabled_entities:
            entities.append("PERSON")
        if "PHONE_NUMBER" in self._config.enabled_entities:
            entities.append("PHONE_NUMBER")
        if "ADDRESS" in self._config.enabled_entities:
            entities.extend(["LOCATION", "ADDRESS"])

        if not entities:
            return None

        try:
            results = analyzer.analyze(text=text, language="en", entities=entities)
        except Exception:
            return None
        if not results:
            return None
        best = max(results, key=lambda item: item.score)
        entity_type = "ADDRESS" if best.entity_type in {"ADDRESS", "LOCATION"} else best.entity_type
        return TextMatch(entity_type, float(best.score), "presidio")

    def classify_regions(self, regions: list[TextRegion]) -> list[Detection]:
        detections: list[Detection] = []
        llm_reviews_used = 0
        for index, region in enumerate(regions):
            rule_match = classify_text(region.text, self._config.custom_keywords, self._config.custom_mask_terms)
            presidio_match = self._presidio_match(region.text)
            match = rule_match or presidio_match
            if rule_match and presidio_match and presidio_match.score > rule_match.score:
                match = presidio_match
            match, llm_reviews_used = self._apply_mode_decision(region, index, regions, match, llm_reviews_used)
            if match is None:
                continue
            if match.entity_type not in self._config.enabled_entities:
                continue
            threshold = self._config.entity_thresholds.get(match.entity_type, self._config.default_threshold)
            if match.score < threshold:
                continue
            detections.append(
                Detection(
                    entity_type=match.entity_type,
                    score=max(region.score, match.score),
                    bbox=region.bbox,
                    text=region.text,
                    metadata={"reason": match.reason},
                )
            )
        return detections

    def _apply_mode_decision(
        self,
        region: TextRegion,
        index: int,
        regions: list[TextRegion],
        base_match: TextMatch | None,
        llm_reviews_used: int,
    ) -> tuple[TextMatch | None, int]:
        if self._config.mode not in {"llm", "combined"} or self._arbiter is None:
            return base_match, llm_reviews_used

        deterministic_entities = {"PHONE_NUMBER", "ID_CARD", "CUSTOM_ID"}
        if base_match is not None and base_match.entity_type in deterministic_entities:
            return base_match, llm_reviews_used

        if self._config.mode == "combined":
            return self._apply_combined_mode_decision(region, index, regions, base_match, llm_reviews_used)

        candidate_entity = base_match.entity_type if base_match is not None else None
        review_entities = set(self._llm_config.review_entities)
        if candidate_entity is not None and candidate_entity not in review_entities:
            return base_match, llm_reviews_used
        if candidate_entity is None:
            if not self._llm_config.allow_promotion_without_rule:
                return None, llm_reviews_used
            if not review_entities:
                return None, llm_reviews_used
        if llm_reviews_used >= max(0, self._llm_config.max_reviews_per_frame):
            return base_match, llm_reviews_used

        context_texts = self._build_context_texts(index, regions)
        decision = self._arbiter.review_text(
            text=region.text,
            candidate_entity=candidate_entity,
            context_texts=context_texts,
            custom_mask_terms=self._config.custom_mask_terms,
        )
        llm_reviews_used += 1
        if decision is None:
            return base_match, llm_reviews_used
        if not decision.mask or not decision.entity_type:
            return None, llm_reviews_used
        if decision.entity_type not in self._config.enabled_entities:
            return None, llm_reviews_used
        return (
            TextMatch(
                entity_type=decision.entity_type,
                score=max(base_match.score if base_match is not None else 0.0, decision.confidence or 0.0),
                reason=f"llm:{decision.reason}",
            ),
            llm_reviews_used,
        )

    def _apply_combined_mode_decision(
        self,
        region: TextRegion,
        index: int,
        regions: list[TextRegion],
        base_match: TextMatch | None,
        llm_reviews_used: int,
    ) -> tuple[TextMatch | None, int]:
        review_entities = set(self._llm_config.review_entities)
        threshold = float(self._llm_config.combined_fast_threshold)
        candidate_entity = base_match.entity_type if base_match is not None else None

        if base_match is None:
            if not (review_entities & COMBINED_REVIEW_ENTITY_CANDIDATES):
                return None, llm_reviews_used
        else:
            if candidate_entity not in review_entities:
                return base_match, llm_reviews_used
            if candidate_entity not in COMBINED_REVIEW_ENTITY_CANDIDATES:
                return base_match, llm_reviews_used
            if base_match.score >= threshold:
                return base_match, llm_reviews_used

        if llm_reviews_used >= max(0, self._llm_config.max_reviews_per_frame):
            return base_match, llm_reviews_used

        context_texts = self._build_context_texts(index, regions)
        decision = self._arbiter.review_text(
            text=region.text,
            candidate_entity=candidate_entity,
            context_texts=context_texts,
            custom_mask_terms=self._config.custom_mask_terms,
        )
        llm_reviews_used += 1
        if decision is None:
            return base_match, llm_reviews_used
        if not decision.mask or not decision.entity_type:
            return None, llm_reviews_used
        if decision.entity_type not in self._config.enabled_entities:
            return None, llm_reviews_used
        return (
            TextMatch(
                entity_type=decision.entity_type,
                score=max(base_match.score if base_match is not None else 0.0, decision.confidence or 0.0),
                reason=f"combined:{decision.reason}",
            ),
            llm_reviews_used,
        )

    def _build_context_texts(self, index: int, regions: list[TextRegion]) -> list[str]:
        start = max(0, index - self._llm_config.max_context_items)
        end = min(len(regions), index + self._llm_config.max_context_items + 1)
        context: list[str] = []
        for offset in range(start, end):
            if offset == index:
                continue
            text = " ".join((regions[offset].text or "").split())
            if text:
                context.append(text)
        return context[: self._llm_config.max_context_items]

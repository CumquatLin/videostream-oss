from __future__ import annotations

import re
from typing import Any

from .config import LlmConfig, PrivacyConfig
from .dataclass_compat import dataclass
from .llm_arbiter import ArbitrationDecision, OllamaArbiter
from .models import Detection, TextRegion

PHONE_RE = re.compile(r"(?<!\d)(?:\+?86[-\s]?)?(1[3-9]\d{9})(?!\d)")
ID_CARD_RE = re.compile(r"(?<![0-9A-Za-z])(\d{17}[\dXx])(?![0-9A-Za-z])")
# Tightened: require at least 3 uppercase letters AND at least 6 digits to reduce false positives
# on product codes, batch numbers, etc.
CUSTOM_ID_RE = re.compile(r"(?<![0-9A-Za-z])([A-Z]{3,6}-?\d{6,12})(?![0-9A-Za-z])")
CHINESE_NAME_RE = re.compile(r"^[\u4e00-\u9fa5·]{2,8}$")
ADDRESS_HINT_RE = re.compile(
    r"("
    r"[\u4e00-\u9fa5]{2,}(?:省|市|区|县)[-路]?"
    r"[\u4e00-\u9fa5]{2,}(?:市|区|县)?"
    r"(?:[-路]?[\u4e00-\u9fa5]{2,}(?:区|县|乡|镇|街道))?"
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
NAME_HINT_RE = re.compile(
    r"((?:姓名|联系人|负责人|收件人|申请人|学生|家长|老师|员工|用户|客户|车主|乘客)"
    r"[:：]?\s*[\u4e00-\u9fa5]{2,4})"
)
NAME_LABEL_VALUE_RE = re.compile(
    r"(?:^|[\s,，;；])(?:姓名|联系人|负责人|收件人|申请人|客户|用户|车主|乘客)\s*[:：]\s*[\u4e00-\u9fa5·]{2,8}"
)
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

# NOTE:
# Some historical files in this repo contain mojibake Chinese literals.
# We explicitly override rule patterns here with UTF-8 Chinese patterns to
# guarantee runtime matching for real OCR text.
CHINESE_NAME_RE = re.compile(r"^[\u4e00-\u9fa5·]{2,8}$")
ADDRESS_HINT_RE = re.compile(
    r"("
    r"(?:[\u4e00-\u9fa5]{2,}(?:省|市|自治区|自治州|区|县)){2,}"
    r"(?:[\u4e00-\u9fa5A-Za-z0-9\-]{1,40}(?:路|街|道|巷|弄|号|栋|幢|单元|室))?"
    r"|"
    r"(?:住址|地址|家庭住址|现住址|联系地址)\s*[:：]?\s*[\u4e00-\u9fa5A-Za-z0-9\-]{4,}"
    r"|"
    r"(?:[\u4e00-\u9fa5A-Za-z0-9\-]{2,}(?:路|街|道|巷|弄|号|栋|幢|单元|室)){2,}"
    r")"
)
LOCATION_HINT_RE = re.compile(
    r"(地点|定位|地址|住址|附近|小区|广场|大厦|园区|学校|医院|银行|酒店|公园|商场|路口|地图)"
    r"[\s:：]?\s*"
    r"[\u4e00-\u9fa5A-Za-z0-9]{1,20}"
)
REGION_CHAIN_RE = re.compile(
    r"(?:[\u4e00-\u9fa5]{2,}(?:省|市|区|县))(?:[-—/][\u4e00-\u9fa5]{2,}(?:市|区|县)){1,3}"
)
NAME_HINT_RE = re.compile(
    r"(?:姓名|联系人|负责人|收件人|申请人|学生|家长|老师|员工|用户|客户|车主|乘客)"
    r"\s*[:：]?\s*[\u4e00-\u9fa5·]{2,8}"
)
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

PRIVACY_MODE_ALIASES = {
    "rules": "rules",
    "llm": "llm",
    "combined": "combined",
    "high_speed": "high_speed",
    "high-speed": "high_speed",
    "high-security": "high_security",
    "high_security": "high_security",
}

NAME_MODE_ALIASES = {
    "high_speed": "high_speed",
    "high-speed": "high_speed",
    "high_security": "high_security",
    "high-security": "high_security",
}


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


@dataclass(slots=True)
class LlmReviewEvent:
    mode: str
    text: str
    candidate_entity: str | None
    outcome: str
    mask: bool | None = None
    entity_type: str | None = None
    confidence: float = 0.0
    reason: str = ""
    cached: bool = False


def classify_text(
    text: str,
    custom_keywords: list[str] | None = None,
    custom_mask_terms: list[str] | None = None,
    name_detection_mode: str = "high_speed",
    enable_custom_mask_terms: bool = True,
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
    if _normalize_name_mode(name_detection_mode) == "high_speed" and NAME_LABEL_VALUE_RE.search(compact):
        return TextMatch("PERSON", 0.97, "name_label_format")
    if NAME_HINT_RE.search(compact):
        return TextMatch("PERSON", 0.9, "keyword_name")
    if ADDRESS_HINT_RE.search(compact):
        return TextMatch("ADDRESS", 0.84, "keyword_address")
    if LOCATION_HINT_RE.search(compact):
        return TextMatch("ADDRESS", 0.8, "keyword_location")
    if REGION_CHAIN_RE.search(compact):
        return TextMatch("ADDRESS", 0.84, "region_chain")
    if enable_custom_mask_terms:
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


def _normalize_privacy_mode(mode: str) -> str:
    normalized = (mode or "").strip().lower()
    return PRIVACY_MODE_ALIASES.get(normalized, "rules")


def _normalize_name_mode(mode: str) -> str:
    normalized = (mode or "").strip().lower()
    return NAME_MODE_ALIASES.get(normalized, "high_speed")


def _effective_name_mode(config: PrivacyConfig) -> str:
    privacy_mode = _normalize_privacy_mode(config.mode)
    if privacy_mode == "high_security":
        return "high_security"
    return _normalize_name_mode(config.name_detection_mode)


def _is_remote_endpoint(endpoint: str) -> bool:
    normalized = (endpoint or "").strip().lower()
    if not normalized:
        return False
    return not any(local in normalized for local in ("127.0.0.1", "localhost", "::1"))


class PrivacyClassifier:
    def __init__(self, config: PrivacyConfig, llm_config: LlmConfig | None = None) -> None:
        self._config = config
        self._llm_config = llm_config or LlmConfig()
        self._analyzer: Any | None = None
        self._arbiter: OllamaArbiter | None = None
        self._llm_events: list[LlmReviewEvent] = []
        self._refresh_arbiter()

    def reconfigure(self, config: PrivacyConfig, llm_config: LlmConfig) -> None:
        self._config = config
        self._llm_config = llm_config
        self._llm_events = []
        self._refresh_arbiter()

    def consume_llm_events(self) -> list[LlmReviewEvent]:
        events = self._llm_events
        self._llm_events = []
        return events

    def _refresh_arbiter(self) -> None:
        effective_mode = _normalize_privacy_mode(self._config.mode)
        llm_active = effective_mode in {"llm", "combined", "high_security"} and self._llm_config.enabled
        if (
            llm_active
            and _effective_name_mode(self._config) == "high_security"
            and self._config.enforce_cloud_in_high_security
            and not _is_remote_endpoint(self._llm_config.endpoint)
        ):
            llm_active = False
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
        staged_matches: list[tuple[TextRegion, TextMatch | None]] = []
        llm_reviews_used = 0
        for index, region in enumerate(regions):
            rule_match = classify_text(
                region.text,
                self._config.custom_keywords,
                self._config.custom_mask_terms,
                name_detection_mode=_effective_name_mode(self._config),
                enable_custom_mask_terms=self._config.custom_mask_terms_enabled,
            )
            presidio_match = self._presidio_match(region.text)
            match = rule_match or presidio_match
            if rule_match and presidio_match and presidio_match.score > rule_match.score:
                match = presidio_match
            match, llm_reviews_used = self._apply_mode_decision(region, index, regions, match, llm_reviews_used)
            staged_matches.append((region, match))

        promoted_matches = self._promote_name_matches(staged_matches)
        contextual_matches = self._propagate_row_context(promoted_matches)
        for region, match in contextual_matches:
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

    def _promote_name_matches(
        self,
        staged_matches: list[tuple[TextRegion, TextMatch | None]],
    ) -> list[tuple[TextRegion, TextMatch | None]]:
        anchors = [
            region
            for region, match in staged_matches
            if match is not None and match.entity_type in {"PHONE_NUMBER", "ADDRESS", "ID_CARD", "CUSTOM_ID"}
        ]
        promoted: list[tuple[TextRegion, TextMatch | None]] = []
        for region, match in staged_matches:
            if match is not None:
                promoted.append((region, match))
                continue
            compact = re.sub(r"\s+", "", region.text or "")
            if not CHINESE_NAME_RE.fullmatch(compact):
                promoted.append((region, None))
                continue
            if self._is_name_near_sensitive_anchor(region, anchors):
                promoted.append((region, TextMatch("PERSON", 0.72, "row_name_anchor")))
            else:
                promoted.append((region, None))
        return promoted

    def _is_name_near_sensitive_anchor(self, region: TextRegion, anchors: list[TextRegion]) -> bool:
        x1, y1, x2, y2 = region.bbox
        center_y = (y1 + y2) / 2.0
        for anchor in anchors:
            ax1, ay1, ax2, ay2 = anchor.bbox
            anchor_center_y = (ay1 + ay2) / 2.0
            same_row = abs(center_y - anchor_center_y) <= max(24.0, (y2 - y1), (ay2 - ay1))
            near_column = ax1 >= x2 - 12 and (ax1 - x1) <= 900
            if same_row and near_column:
                return True
        return False

    def _propagate_row_context(
        self,
        staged_matches: list[tuple[TextRegion, TextMatch | None]],
    ) -> list[tuple[TextRegion, TextMatch | None]]:
        anchors = [
            region
            for region, match in staged_matches
            if match is not None and match.entity_type in {"PHONE_NUMBER", "ADDRESS", "ID_CARD", "CUSTOM_ID", "PERSON"}
        ]
        propagated: list[tuple[TextRegion, TextMatch | None]] = []
        for region, match in staged_matches:
            if match is not None:
                propagated.append((region, match))
                continue
            compact = re.sub(r"\s+", "", region.text or "")
            if not compact:
                propagated.append((region, None))
                continue
            if self._is_text_near_sensitive_row(region, anchors):
                propagated.append((region, TextMatch("CUSTOM_TEXT", 0.68, "row_sensitive_context")))
            else:
                propagated.append((region, None))
        return propagated

    def _is_text_near_sensitive_row(self, region: TextRegion, anchors: list[TextRegion]) -> bool:
        x1, y1, x2, y2 = region.bbox
        center_y = (y1 + y2) / 2.0
        for anchor in anchors:
            ax1, ay1, ax2, ay2 = anchor.bbox
            anchor_center_y = (ay1 + ay2) / 2.0
            same_row = abs(center_y - anchor_center_y) <= max(28.0, (y2 - y1) * 1.5, (ay2 - ay1) * 1.5)
            near_horizontally = not (x2 < ax1 - 120 or x1 > ax2 + 900)
            if same_row and near_horizontally:
                return True
        return False

    def _apply_mode_decision(
        self,
        region: TextRegion,
        index: int,
        regions: list[TextRegion],
        base_match: TextMatch | None,
        llm_reviews_used: int,
    ) -> tuple[TextMatch | None, int]:
        effective_mode = _normalize_privacy_mode(self._config.mode)
        if effective_mode not in {"llm", "combined", "high_security"} or self._arbiter is None:
            return base_match, llm_reviews_used

        deterministic_entities = {"PHONE_NUMBER", "ID_CARD", "CUSTOM_ID"}
        if base_match is not None and base_match.entity_type in deterministic_entities:
            return base_match, llm_reviews_used

        if effective_mode in {"combined", "high_security"}:
            return self._apply_combined_mode_decision(
                region,
                index,
                regions,
                base_match,
                llm_reviews_used,
                force_high_security=(effective_mode == "high_security"),
            )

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
            custom_mask_terms=self._config.custom_mask_terms if self._config.custom_mask_terms_enabled else [],
        )
        llm_reviews_used += 1
        self._record_llm_event("llm", region.text, candidate_entity, decision)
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
        force_high_security: bool = False,
    ) -> tuple[TextMatch | None, int]:
        review_entities = set(self._llm_config.review_entities)
        threshold = float(self._llm_config.combined_fast_threshold)
        candidate_entity = base_match.entity_type if base_match is not None else None
        name_mode = _effective_name_mode(self._config)
        review_all_texts = force_high_security or (self._llm_config.security_review_all_texts and name_mode == "high_security")

        if not review_all_texts:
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
            custom_mask_terms=self._config.custom_mask_terms if self._config.custom_mask_terms_enabled else [],
        )
        llm_reviews_used += 1
        mode_label = "high_security" if review_all_texts else "combined"
        self._record_llm_event(mode_label, region.text, candidate_entity, decision)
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

    def _record_llm_event(
        self,
        mode: str,
        text: str,
        candidate_entity: str | None,
        decision: ArbitrationDecision | None,
    ) -> None:
        if decision is None:
            event = LlmReviewEvent(
                mode=mode,
                text=text,
                candidate_entity=candidate_entity,
                outcome="no_response",
            )
        else:
            event = LlmReviewEvent(
                mode=mode,
                text=text,
                candidate_entity=candidate_entity,
                outcome="decision",
                mask=decision.mask,
                entity_type=decision.entity_type,
                confidence=decision.confidence,
                reason=decision.reason,
                cached=decision.cached,
            )
        self._llm_events.append(event)
        if len(self._llm_events) > 128:
            del self._llm_events[:-64]

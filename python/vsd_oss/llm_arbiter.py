from __future__ import annotations

import json
from collections import OrderedDict
from typing import Any
from urllib import error, request

from .config import LlmConfig
from .dataclass_compat import dataclass


@dataclass(slots=True)
class ArbitrationDecision:
    mask: bool
    entity_type: str | None
    reason: str
    confidence: float
    cached: bool = False


class OllamaArbiter:
    def __init__(self, config: LlmConfig) -> None:
        self._config = config
        self._cache: OrderedDict[str, ArbitrationDecision] = OrderedDict()
        self._warmed = False

    def warmup(self) -> None:
        if not self._config.enabled or self._warmed:
            return
        payload = {
            "model": self._config.model,
            "stream": False,
            "think": False,
            "format": "json",
            "messages": [
                {"role": "system", "content": "你是一个只返回 JSON 的分类器。"},
                {"role": "user", "content": '{"text":"warmup","candidate_entity":"NONE","context_texts":[],"allowed_entities":["PERSON","ADDRESS","CUSTOM_TEXT","NONE"]}'},
            ],
            "options": {
                "num_predict": 16,
                "temperature": 0,
            },
        }
        self._post_json(payload, timeout=min(self._config.timeout_seconds, 8.0))
        self._warmed = True

    def review_text(
        self,
        text: str,
        candidate_entity: str | None,
        context_texts: list[str],
        custom_mask_terms: list[str] | None = None,
    ) -> ArbitrationDecision | None:
        normalized = " ".join((text or "").split())
        if not self._config.enabled or not normalized:
            return None
        trimmed_text = normalized[: self._config.max_text_length]
        trimmed_context = [item[: self._config.max_text_length] for item in context_texts[: self._config.max_context_items] if item.strip()]
        custom_terms = [item for item in (custom_mask_terms or []) if item.strip()]
        cache_key = json.dumps(
            {
                "text": trimmed_text,
                "candidate_entity": candidate_entity,
                "context": trimmed_context,
                "custom_terms": custom_terms,
            },
            ensure_ascii=False,
            sort_keys=True,
        )
        cached = self._cache.get(cache_key)
        if cached is not None:
            self._cache.move_to_end(cache_key)
            return ArbitrationDecision(
                mask=cached.mask,
                entity_type=cached.entity_type,
                reason=cached.reason,
                confidence=cached.confidence,
                cached=True,
            )

        if self._config.warmup and not self._warmed:
            self.warmup()

        payload = {
            "model": self._config.model,
            "stream": self._config.stream,
            "think": self._config.think,
            "format": "json",
            "messages": [
                {
                    "role": "system",
                    "content": (
                        "你是视频隐私遮盖判定器。"
                        "任务是判断当前 OCR 文本是否应该被遮盖。"
                        "手机号、身份证号等确定项不在这里处理。"
                        "你只判断 PERSON、ADDRESS、CUSTOM_TEXT 或 NONE。"
                        "必须只返回一行紧凑 JSON，字段为 mask(boolean), entity_type(string), confidence(number), reason(string)。"
                    ),
                },
                {
                    "role": "user",
                    "content": json.dumps(
                        {
                            "text": trimmed_text,
                            "candidate_entity": candidate_entity or "NONE",
                            "context_texts": trimmed_context,
                            "custom_mask_terms": custom_terms,
                            "allowed_entities": ["PERSON", "ADDRESS", "CUSTOM_TEXT", "NONE"],
                            "decision_rule": "普通业务文案/机构名/按钮/系统提示返回 NONE；只有明显属于人名、地点地址或命中自定义打码词时返回 mask=true。",
                            "examples": [
                                {"text": "姓名：张三", "result": {"mask": True, "entity_type": "PERSON"}},
                                {"text": "市政公用工程", "result": {"mask": False, "entity_type": "NONE"}},
                                {"text": "安徽省-合肥市-包河区", "result": {"mask": True, "entity_type": "ADDRESS"}},
                            ],
                        },
                        ensure_ascii=False,
                        separators=(",", ":"),
                    ),
                },
            ],
            "options": {
                "num_predict": self._config.num_predict,
                "temperature": self._config.temperature,
            },
        }

        raw = self._post_json(payload, timeout=self._config.timeout_seconds)
        if raw is None:
            return None

        decision = self._parse_response(raw)
        if decision is None:
            return None
        self._cache[cache_key] = decision
        while len(self._cache) > max(1, self._config.cache_size):
            self._cache.popitem(last=False)
        return decision

    def _post_json(self, payload: dict[str, Any], timeout: float) -> str | None:
        try:
            body = json.dumps(payload, separators=(",", ":")).encode("utf-8")
            req = request.Request(
                self._config.endpoint,
                data=body,
                headers=self._build_headers(),
                method="POST",
            )
            with request.urlopen(req, timeout=timeout) as response:
                return response.read().decode("utf-8")
        except (error.URLError, TimeoutError, OSError):
            return None

    def _build_headers(self) -> dict[str, str]:
        headers = {"Content-Type": "application/json"}
        api_key = (self._config.api_key or "").strip()
        if not api_key:
            return headers
        header_name = (self._config.api_key_header or "Authorization").strip() or "Authorization"
        prefix = self._config.api_key_prefix or ""
        if prefix and not api_key.startswith(prefix):
            api_key = f"{prefix}{api_key}"
        headers[header_name] = api_key
        return headers

    def _parse_response(self, raw: str) -> ArbitrationDecision | None:
        try:
            payload = json.loads(raw)
        except json.JSONDecodeError:
            return None
        content: str | None = None
        if isinstance(payload, dict):
            message = payload.get("message")
            if isinstance(message, dict):
                content = message.get("content")
            elif isinstance(payload.get("response"), str):
                content = payload.get("response")
        if not content:
            return None
        try:
            data = json.loads(content)
        except json.JSONDecodeError:
            return None
        if not isinstance(data, dict):
            return None
        entity_type = str(data.get("entity_type") or "NONE").upper()
        if entity_type == "NONE":
            entity_type = None
        return ArbitrationDecision(
            mask=bool(data.get("mask")),
            entity_type=entity_type,
            reason=str(data.get("reason") or "llm"),
            confidence=float(data.get("confidence") or 0.0),
        )

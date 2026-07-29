from __future__ import annotations

import json
from typing import Any, Callable

from diffmind.llm.base import ChatMessage, LLMResponse


class MockLLMClient:
    """Deterministic LLM for tests."""

    provider_name = "mock"
    model = "mock-1"

    def __init__(self, responder: Callable[[list[ChatMessage]], str] | None = None) -> None:
        self.responder = responder
        self.calls: list[list[ChatMessage]] = []

    def is_available(self) -> bool:
        return True

    def chat(
        self,
        messages: list[ChatMessage],
        *,
        temperature: float = 0.2,
        max_tokens: int | None = None,
        response_json: bool = False,
    ) -> LLMResponse:
        self.calls.append(messages)
        if self.responder:
            content = self.responder(messages)
        else:
            content = self._default(messages)
        return LLMResponse(content=content, model=self.model)

    def _default(self, messages: list[ChatMessage]) -> str:
        blob = " ".join(m.content for m in messages).lower()
        if "enrich" in blob or "memory" in blob or "fact_candidates" in blob:
            return json.dumps(
                {
                    "document_level": {"human_summary": "Mock enriched policy summary."},
                    "sections": [],
                }
            )
        if "compare" in blob or "pairs" in blob:
            return json.dumps({"changes": [], "confirmed_unchanged_section_ids": []})
        return json.dumps({"executive_summary": "Mock report.", "executive_bullets": [], "narrative_sections": []})

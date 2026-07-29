from __future__ import annotations

from typing import Any, Protocol

from pydantic import BaseModel, Field


class ChatMessage(BaseModel):
    role: str
    content: str


class LLMResponse(BaseModel):
    content: str
    model: str
    usage: dict[str, int] | None = None
    raw: dict[str, Any] | None = None


class LLMClient(Protocol):
    provider_name: str
    model: str

    def chat(
        self,
        messages: list[ChatMessage],
        *,
        temperature: float = 0.2,
        max_tokens: int | None = None,
        response_json: bool = False,
    ) -> LLMResponse: ...

    def is_available(self) -> bool: ...


class LLMError(Exception):
    pass


class LLMTimeoutError(LLMError):
    pass

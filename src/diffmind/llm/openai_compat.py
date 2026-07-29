from __future__ import annotations

from typing import Any

import httpx

from diffmind.llm.base import ChatMessage, LLMError, LLMResponse


class OpenAICompatClient:
    provider_name = "api"

    def __init__(
        self,
        *,
        api_key: str,
        base_url: str,
        model: str,
        provider_name: str = "api",
        timeout_s: float = 120.0,
    ) -> None:
        self.api_key = api_key
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.provider_name = provider_name
        self.timeout_s = timeout_s

    def is_available(self) -> bool:
        return bool(self.api_key)

    def chat(
        self,
        messages: list[ChatMessage],
        *,
        temperature: float = 0.2,
        max_tokens: int | None = None,
        response_json: bool = False,
    ) -> LLMResponse:
        url = f"{self.base_url}/chat/completions"
        body: dict[str, Any] = {
            "model": self.model,
            "messages": [m.model_dump() for m in messages],
            "temperature": temperature,
        }
        if max_tokens is not None:
            body["max_tokens"] = max_tokens
        if response_json:
            body["response_format"] = {"type": "json_object"}
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }
        try:
            with httpx.Client(timeout=self.timeout_s) as client:
                r = client.post(url, headers=headers, json=body)
                r.raise_for_status()
                data = r.json()
        except Exception as e:
            raise LLMError(str(e)) from e

        try:
            content = data["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError) as e:
            raise LLMError(f"Unexpected API response: {data!r}") from e
        usage = data.get("usage")
        return LLMResponse(content=content or "", model=data.get("model", self.model), usage=usage, raw=data)

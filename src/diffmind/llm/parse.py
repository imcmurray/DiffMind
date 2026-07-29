from __future__ import annotations

import json
import re
from typing import TypeVar

from pydantic import BaseModel, ValidationError

from diffmind.llm.base import ChatMessage, LLMClient, LLMError

T = TypeVar("T", bound=BaseModel)

_FENCE = re.compile(r"```(?:json)?\s*([\s\S]*?)```", re.I)


def strip_fences(text: str) -> str:
    text = text.strip()
    m = _FENCE.search(text)
    if m:
        return m.group(1).strip()
    return text


def parse_json_model(text: str, model: type[T]) -> T:
    raw = strip_fences(text)
    data = json.loads(raw)
    return model.model_validate(data)


def chat_json(
    client: LLMClient,
    messages: list[ChatMessage],
    model: type[T],
    *,
    temperature: float = 0.2,
    max_tokens: int | None = 4096,
) -> T:
    resp = client.chat(messages, temperature=temperature, max_tokens=max_tokens, response_json=True)
    try:
        return parse_json_model(resp.content, model)
    except (json.JSONDecodeError, ValidationError) as e:
        # one repair
        repair = [
            *messages,
            ChatMessage(role="assistant", content=resp.content),
            ChatMessage(
                role="user",
                content=(
                    f"Your previous response failed validation:\n{e}\n"
                    f"Original response:\n{resp.content[:2000]}\n"
                    f"Return corrected JSON only matching schema:\n{json.dumps(model.model_json_schema())[:3000]}"
                ),
            ),
        ]
        resp2 = client.chat(repair, temperature=0.0, max_tokens=max_tokens, response_json=True)
        try:
            return parse_json_model(resp2.content, model)
        except (json.JSONDecodeError, ValidationError) as e2:
            raise LLMError(f"JSON validation failed after repair: {e2}") from e2

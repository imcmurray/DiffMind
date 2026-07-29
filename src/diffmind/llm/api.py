from __future__ import annotations

from diffmind.config import DEFAULT_API_BASE, DEFAULT_API_MODEL
from diffmind.llm.openai_compat import OpenAICompatClient


def make_api_client(api_key: str, *, base_url: str | None = None, model: str | None = None) -> OpenAICompatClient:
    return OpenAICompatClient(
        api_key=api_key,
        base_url=base_url or DEFAULT_API_BASE,
        model=model or DEFAULT_API_MODEL,
        provider_name="api",
    )

from __future__ import annotations

from diffmind.config import DEFAULT_API_MODEL, DEFAULT_SESSION_MODEL, DiffmindSettings
from diffmind.llm.api import make_api_client
from diffmind.llm.base import LLMClient
from diffmind.llm.session import SessionLLMClient


def resolve_client(settings: DiffmindSettings, *, no_llm: bool = False) -> LLMClient | None:
    """Resolve LLM client. No Ollama.

    When --llm is used:
      - api key present → api
      - else → session (this Grok agent mailbox)
    """
    if no_llm:
        return None

    provider = (settings.provider or "").strip().lower() or None

    # Explicit api or key present
    if provider == "api" or (provider is None and settings.api_key):
        if not settings.api_key:
            raise RuntimeError(
                "provider=api but no API key (set DIFFMIND_API_KEY or: diffmind config set-api-key)"
            )
        return make_api_client(
            settings.api_key,
            base_url=settings.base_url,
            model=settings.model or DEFAULT_API_MODEL,
        )

    if provider in (None, "session") or settings.api_key is None:
        if provider == "api":
            raise RuntimeError("provider=api but no API key")
        # Prefer api if key exists even when provider unset
        if settings.api_key and provider is None:
            return make_api_client(
                settings.api_key,
                base_url=settings.base_url,
                model=settings.model or DEFAULT_API_MODEL,
            )
        settings.ensure_home()
        return SessionLLMClient(
            settings.resolved_home(),
            model=settings.model or DEFAULT_SESSION_MODEL,
            timeout_s=settings.session_timeout_s,
        )

    raise RuntimeError(f"Unknown provider {provider!r}; use session|api or --no-llm")

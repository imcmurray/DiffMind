from __future__ import annotations

import json
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

from diffmind.llm.base import ChatMessage, LLMResponse, LLMTimeoutError
from diffmind.store.paths import session_llm_dir


class SessionLLMClient:
    """Grok session as the API engine via file mailbox."""

    provider_name = "session"

    def __init__(self, home: Path, *, model: str = "session-grok", timeout_s: int = 600) -> None:
        self.home = home
        self.model = model
        self.timeout_s = timeout_s
        root = session_llm_dir(home)
        (root / "pending").mkdir(parents=True, exist_ok=True)
        (root / "done").mkdir(parents=True, exist_ok=True)
        (root / "failed").mkdir(parents=True, exist_ok=True)
        self.root = root

    def is_available(self) -> bool:
        return True

    def chat(
        self,
        messages: list[ChatMessage],
        *,
        temperature: float = 0.2,
        max_tokens: int | None = None,
        response_json: bool = False,
        purpose: str | None = None,
    ) -> LLMResponse:
        rid = uuid.uuid4().hex
        req = {
            "request_id": rid,
            "created_at": datetime.now(timezone.utc).isoformat(),
            "model": self.model,
            "response_json": response_json,
            "temperature": temperature,
            "max_tokens": max_tokens,
            "messages": [m.model_dump() for m in messages],
            "purpose": purpose,
        }
        pending = self.root / "pending" / f"{rid}.json"
        done = self.root / "done" / f"{rid}.json"
        pending.write_text(json.dumps(req, indent=2), encoding="utf-8")

        deadline = time.time() + self.timeout_s
        while time.time() < deadline:
            if done.is_file():
                data = json.loads(done.read_text(encoding="utf-8"))
                try:
                    pending.unlink(missing_ok=True)
                except OSError:
                    pass
                content = data.get("content") if isinstance(data, dict) else None
                if content is None and isinstance(data, dict) and "response" in data:
                    content = data["response"]
                if content is None:
                    content = json.dumps(data)
                return LLMResponse(
                    content=content if isinstance(content, str) else json.dumps(content),
                    model=data.get("model", self.model) if isinstance(data, dict) else self.model,
                    usage=data.get("usage") if isinstance(data, dict) else None,
                    raw=data if isinstance(data, dict) else None,
                )
            time.sleep(0.25)

        failed = self.root / "failed" / f"{rid}.json"
        try:
            pending.replace(failed)
        except OSError:
            pass
        raise LLMTimeoutError(
            f"Session LLM timeout after {self.timeout_s}s waiting for {done}. "
            "Agent should write response to session_llm/done/{request_id}.json"
        )

from __future__ import annotations

import json
import logging

from diffmind.llm.base import ChatMessage, LLMClient, LLMError
from diffmind.llm.parse import chat_json
from diffmind.memory.map_llm import apply_memory_fragment
from diffmind.memory.prompts import MEMORY_EXTRACT_SYSTEM
from diffmind.models.llm_io import LLMMemoryFragment
from diffmind.models.memory import DocumentMemory

log = logging.getLogger(__name__)


def enrich_memory(
    mem: DocumentMemory,
    client: LLMClient,
    *,
    batch_size: int = 4,
) -> DocumentMemory:
    """LLM enrich in section batches. On failure, keep structure-only sections."""
    sections = sorted(mem.sections.values(), key=lambda s: s.order_index)
    errors: list[str] = []

    for i in range(0, len(sections), batch_size):
        batch = sections[i : i + batch_size]
        payload = {
            "document_title": mem.profile.title,
            "sections": [
                {
                    "section_id": s.section_id,
                    "title": s.title,
                    "level": s.level,
                    "body_text": s.body_text,
                    "fact_candidates": [
                        {
                            "candidate_key": f.fact_key,
                            "fact_type": f.fact_type.value,
                            "label": f.label,
                            "value_raw": f.value_raw,
                            "context_snippet": f.context_snippet,
                        }
                        for f in mem.fact_ledger
                        if f.section_id == s.section_id
                    ],
                }
                for s in batch
            ],
        }
        user = (
            "Enrich these sections into JSON matching LLMMemoryFragment "
            "(document_level optional, sections array).\n\n"
            + json.dumps(payload)[:38000]
        )
        messages = [
            ChatMessage(role="system", content=MEMORY_EXTRACT_SYSTEM),
            ChatMessage(role="user", content=user),
        ]
        try:
            frag = chat_json(client, messages, LLMMemoryFragment, max_tokens=4096)
            mem = apply_memory_fragment(mem, frag)
        except (LLMError, Exception) as e:
            log.warning("enrich batch failed: %s", e)
            errors.append(f"batch {i}: {e}")
            continue

    mem.meta.llm_provider = getattr(client, "provider_name", None)
    mem.meta.llm_model = getattr(client, "model", None)
    if errors:
        mem.extras.setdefault("enrich_errors", errors)
        if mem.meta.enrich_mode != "llm":
            mem.meta.enrich_mode = "structure_only"
    else:
        mem.meta.enrich_mode = "llm"
    return mem

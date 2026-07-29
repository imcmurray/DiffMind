# How to test DiffMind

## 1. Install (once)

```bash
cd /home/ianm/Development/DiffMind
# needs uv (https://docs.astral.sh/uv/) — or: curl -LsSf https://astral.sh/uv/install.sh | sh
export PATH="$HOME/.local/bin:$PATH"
uv sync --group dev
```

## 2. One-command smoke test

```bash
./scripts/smoke_test.sh
```

Expect: all pytest green + demo report showing **14→21 days**, **$350→$400**, **date change**, **Fax section removed**, **Electronic Service added**.

## 3. Web UI (browser)

```bash
uv run diffmind serve
# → http://127.0.0.1:8787/
```

Click **Run demo**, or upload your own PDFs (Ingest → Compare).

## 3b. CLI demo (no API key)

```bash
uv run diffmind doctor
uv run diffmind demo
```

## 4. Your own PDFs

```bash
# Use a private store so you don't pollute ~/.diffmind
STORE="$HOME/.diffmind-test"
mkdir -p "$STORE"

uv run diffmind ingest /path/to/old.pdf --store "$STORE"
# prints memory_id like: a1b2c3d4e5f6

uv run diffmind compare a1b2c3d4e5f6 /path/to/new.pdf --store "$STORE" --force \
  --out /tmp/diffmind-report.md

uv run diffmind list --store "$STORE"
uv run diffmind show a1b2c3d4e5f6 --store "$STORE"
```

Default is **offline** (structure + fact/table/entity + heuristic semantic). No hang, no API key.

## 5. Optional: your API key later

```bash
export DIFFMIND_API_KEY="xai-..."
uv run diffmind config set provider api
uv run diffmind ingest doc.pdf --llm --store "$STORE"
uv run diffmind compare MEM new.pdf --llm --store "$STORE" --force
```

## 6. Optional: Grok session as LLM (`--llm` without key)

1. Terminal A: `uv run diffmind session-serve --watch --store "$STORE"`
2. Terminal B: `uv run diffmind compare MEM new.pdf --llm --store "$STORE"`
3. In this Grok session (or Terminal A), fulfill files under  
   `$STORE/session_llm/pending/` → write JSON to `session_llm/done/{same_id}.json`  
   with `{"content": "{...json...}", "model": "session-grok"}`.

If nothing answers within ~30s, DiffMind falls back to offline heuristics.

## Commands cheat sheet

| Command | What it does |
|---------|----------------|
| `diffmind demo` | Built-in policy v1→v2 walkthrough |
| `diffmind doctor` | Check deps + store |
| `diffmind ingest FILE` | Create memory (`--llm` optional) |
| `diffmind compare MEM FILE` | Change report (`--force` if docs look different) |
| `diffmind list` / `show` / `delete` | Manage memories |
| `diffmind config set-api-key` | Store user API key (mode 0600) |

## Exit codes

| Code | Meaning |
|------|---------|
| 0 | OK |
| 1 | General error |
| 2 | Empty / scan-only PDF |
| 3 | Corrupt memory |
| 4 | `--require-llm` unmet |

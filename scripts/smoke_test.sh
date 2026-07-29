#!/usr/bin/env bash
# End-to-end smoke test — offline path, no API key required.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"
export PATH="${HOME}/.local/bin:${PATH}"

echo "== DiffMind smoke test =="
uv sync --group dev -q
uv run python scripts/gen_fixture_pdfs.py
uv run pytest -q

STORE="${TMPDIR:-/tmp}/diffmind-smoke-$$"
mkdir -p "$STORE"
trap 'rm -rf "$STORE"' EXIT

echo
echo "== doctor =="
uv run diffmind doctor --store "$STORE"

echo
echo "== demo =="
uv run diffmind demo --store "$STORE"

echo
echo "== ingest + compare =="
JSON=$(uv run diffmind ingest tests/fixtures/pdfs/policy_v1.pdf --store "$STORE" --no-llm --json)
MID=$(echo "$JSON" | python3 -c "import sys,json; print(json.load(sys.stdin)['memory_id'])")
echo "memory_id=$MID"
uv run diffmind compare "$MID" tests/fixtures/pdfs/policy_v2.pdf --store "$STORE" --no-llm --force \
  --out "$STORE/report.md"
echo "report: $STORE/report.md"
head -30 "$STORE/report.md"

echo
echo "[OK] Smoke test passed — ready for manual testing."

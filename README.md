# DiffMind

**Local-first semantic PDF memory and comparison** — plus batch **candidate/resume normalization** into an LLM-ready corpus.

Ingest a PDF into a durable memory, then compare a later version — without re-reading the old PDF. First high-value use case: **judge anticipated-hearing calendars** (hour-apart PDFs → entry-level text + visual diffs).

```bash
diffmind ingest old.pdf
diffmind compare <memory_id> new.pdf --force

# Batch resumes → standardized LLM pack
diffmind candidates ./resumes/ -o ./corpus
```

---

## How to test (start here after a break)

### One-time setup

```bash
cd /home/ianm/Development/DiffMind
export PATH="$HOME/.local/bin:$PATH"

# install uv if needed: curl -LsSf https://astral.sh/uv/install.sh | sh
uv sync --group dev
uv run python scripts/gen_fixture_pdfs.py   # policy demo PDFs under tests/fixtures/pdfs/
```

### Fastest confidence check (automated)

```bash
./scripts/smoke_test.sh
# or:
uv run pytest -q
```

Expect: all tests green + demo report with **14→21 days**, **$350→$400**, date change, section add/remove.

### Web UI (recommended for calendar work)

```bash
uv run diffmind serve
# open http://127.0.0.1:8787/
```

| Step | What to do |
|------|------------|
| 1 | Click **Run demo** — policy v1→v2 text report (sanity) |
| 2 | **Ingest** older calendar PDF (optional title). This stores `document.pdf` with the memory (needed for visual) |
| 3 | **Ingest** newer calendar, *or* compare by uploading the new PDF |
| 4 | **Compare**: set **Old memory** + **New memory** (or new PDF). Use **Old** / **New** buttons on memory cards |
| 5 | Scroll **Change report** (side-by-side text) and **Where calendar entries moved** (visual cards with insert/remove callouts) |

**Hard-refresh** the browser (Ctrl+Shift+R) if CSS/JS looks stale after a pull.

### CLI paths

```bash
# Health
uv run diffmind doctor

# Built-in offline demo (no browser)
uv run diffmind demo

# Your PDFs in an isolated store (recommended while testing)
STORE="$HOME/.diffmind-test"
mkdir -p "$STORE"

uv run diffmind ingest /path/to/calendar_v1.pdf --store "$STORE" --json
# → note memory_id from JSON

uv run diffmind compare <memory_id> /path/to/calendar_v2.pdf \
  --store "$STORE" --force --out /tmp/diffmind-report.md

uv run diffmind list --store "$STORE"
uv run diffmind show <memory_id> --store "$STORE"
```

Memory-vs-memory (after both are ingested):

```bash
uv run diffmind compare <old_id> <new_id> --store "$STORE" --force
```

### Candidate corpus (resumes + vacancy → ranked shortlist)

Drop a folder of PDF/DOCX/TXT resumes **and a vacancy announcement** to get a standardized candidate view **plus offline scores** (skills / years / title / education). Output is ready for a hiring panel or an LLM follow-up.

```bash
# Resumes only → normalized corpus
uv run diffmind candidates ./resumes/ -o ./candidate-corpus

# Resumes + vacancy announcement → ranked shortlist (recommended)
uv run diffmind candidates ./resumes/ \
  --vacancy ./vacancy_announcement.pdf \
  -o ./corpus

# Same with --job alias, or inline text
uv run diffmind candidates a.pdf b.docx \
  --job ./jd.md -o ./corpus

uv run diffmind candidates ./resumes/ \
  --job-text "Senior Python engineer, 5+ years, FastAPI, PostgreSQL, AWS" \
  -o ./corpus
```

| Output | Purpose |
|--------|---------|
| `corpus.json` | Full structured corpus + vacancy + ratings |
| `rankings.md` / `rankings.json` | **Scored shortlist** (when vacancy given) |
| `candidates.md` | Overview table + per-candidate detail |
| `llm_pack.md` | Vacancy + rankings + candidates — **paste into an LLM** to refine |
| `by_candidate/*.json` | One file per candidate (includes `rating` when scored) |

**Scoring (offline, no API key):** required-skill match 45% · years 20% · title/role keywords 20% · education 15%. Bands: `strong` ≥80 · `good` ≥60 · `partial` ≥40 · `weak` &lt;40.

Vacancy parser mines title, GS series/grade, required years, required/preferred skills, education, and duties from USAJobs-style or plain JD text (PDF/DOCX/TXT).

### What “good” looks like

| Check | Expect |
|-------|--------|
| Policy demo | High-impact `fact_changed` for duration/money/date; section add/remove |
| Calendar compare | Text diffs only show real deltas (not whole sections); visual cards show **both** previous + updated snippets |
| Visual add | Green hearing on **Updated**; green band + “NEW → … inserts here” on **Previous** |
| Visual remove | Red hearing on **Previous**; gap band on **Updated** |
| Store | `~/.diffmind/memories/<id>/memory.json` + `document.pdf` after ingest |

### Gotchas (will save time)

1. **Re-ingest the baseline** if the memory was created before visual support — old memories may lack `document.pdf` and visual will say it’s unavailable.
2. **Offline is default** — no API key, no hang. `--llm` is optional (session/API); **no Ollama**.
3. **Court PDFs are sensitive** — treat `~/.diffmind/` like the source calendars.
4. **Same docket, multiple matters** can still occasionally show as remove+add; docket matching is the primary identity rule.
5. Full dual-calendar visual on **80+ pages** is slower than text-only compare — that’s expected.

### Optional LLM later

```bash
export DIFFMIND_API_KEY="..."
uv run diffmind config set-api-key   # or env only
uv run diffmind ingest doc.pdf --llm
uv run diffmind compare MEM new.pdf --llm --force
```

Session (Grok agent mailbox): `diffmind session-serve --watch` + compare with `--llm` (no key).

More detail: **[HOW_TO_TEST.md](HOW_TO_TEST.md)** · design: **[docs/DESIGN.md](docs/DESIGN.md)** · DevBrain: `Projects/DiffMind.md`

---

## What works now (M1)

| Feature | Status |
|---------|--------|
| PDF text extract (PyMuPDF) | ✅ |
| Outline (numbered / bookmarks / font / page chunks) | ✅ |
| Rule fact harvest (money, dates, durations, %) | ✅ |
| Stable `fact_key` cross-version matching | ✅ |
| Section alignment + fact/table/entity diff | ✅ |
| Heuristic semantic + compact text snips | ✅ |
| Terminal + Markdown/JSON reports | ✅ |
| Local store (`~/.diffmind` or `--store`) | ✅ |
| `diffmind demo` + smoke script | ✅ |
| Web UI (ingest, compare PDF or memory, titles) | ✅ |
| **Visual calendar scenes** (paired old/new + insert/remove callouts) | ✅ |
| Session / user API LLM paths | ✅ wired (`--llm`) |
| Ollama | ❌ not used |

---

## CLI cheat sheet

```bash
diffmind doctor
diffmind demo
diffmind serve [--host 127.0.0.1] [--port 8787]
diffmind ingest DOCUMENT.pdf [--store DIR] [--llm] [--json] [--title "..."]
diffmind compare MEMORY_ID NEW.pdf|MEMORY_ID [--store DIR] [--force] [--out report.md]
diffmind list | show ID | delete ID
diffmind config show | set KEY VAL | set-api-key
diffmind session-serve [--watch]
```

---

## Privacy

Memories under the store root are **as sensitive as the source PDFs**. Prefer offline mode or an API key you control for court-adjacent material.

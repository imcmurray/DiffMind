const $ = (sel) => document.querySelector(sel);

function toast(msg, isError = false) {
  const el = $("#toast");
  el.textContent = msg;
  el.classList.toggle("error", isError);
  el.classList.remove("hidden");
  clearTimeout(toast._t);
  toast._t = setTimeout(() => el.classList.add("hidden"), 3500);
}

function impactClass(impact) {
  const i = (impact || "unknown").toLowerCase();
  if (i === "critical" || i === "high") return "high";
  if (i === "medium") return "medium";
  return "low";
}

async function api(path, opts = {}) {
  const res = await fetch(path, opts);
  const ct = res.headers.get("content-type") || "";
  const data = ct.includes("application/json") ? await res.json() : await res.text();
  if (!res.ok) {
    const msg = data?.detail || data?.message || (typeof data === "string" ? data : res.statusText);
    throw new Error(typeof msg === "string" ? msg : JSON.stringify(msg));
  }
  return data;
}

function wireDrop(zoneId, inputId, nameId) {
  const zone = $(zoneId);
  const input = $(inputId);
  const name = $(nameId);
  zone.addEventListener("click", () => input.click());
  zone.addEventListener("dragover", (e) => {
    e.preventDefault();
    zone.classList.add("drag");
  });
  zone.addEventListener("dragleave", () => zone.classList.remove("drag"));
  zone.addEventListener("drop", (e) => {
    e.preventDefault();
    zone.classList.remove("drag");
    if (e.dataTransfer.files?.[0]) {
      input.files = e.dataTransfer.files;
      name.textContent = e.dataTransfer.files[0].name;
    }
  });
  input.addEventListener("change", () => {
    name.textContent = input.files?.[0]?.name || "No file selected";
  });
}

async function loadHealth() {
  try {
    const h = await api("/api/health");
    $("#health").textContent = `v${h.version} · ${h.memory_count} mem`;
    $("#health").classList.add("ok");
    $("#store-path").textContent = h.store;
  } catch (e) {
    $("#health").textContent = "offline";
  }
}

function fillMemorySelect(sel, rows, emptyLabel, current) {
  sel.innerHTML = "";
  const blank = document.createElement("option");
  blank.value = "";
  blank.textContent = emptyLabel;
  sel.appendChild(blank);
  for (const r of rows) {
    const opt = document.createElement("option");
    opt.value = r.memory_id;
    opt.textContent = `${r.title || "(untitled)"} · ${r.memory_id}`;
    sel.appendChild(opt);
  }
  if (current && [...sel.options].some((o) => o.value === current)) {
    sel.value = current;
  }
}

async function loadMemories() {
  const list = $("#memory-list");
  try {
    const rows = await api("/api/memories");
    const oldSel = $("#old-memory");
    const newSel = $("#new-memory");
    const oldCur = oldSel.value;
    const newCur = newSel.value;

    fillMemorySelect(oldSel, rows, "— select memory —", oldCur);
    fillMemorySelect(newSel, rows, "— or upload a PDF below —", newCur);

    if (!rows.length) {
      list.innerHTML = '<p class="hint">No memories yet. Ingest a PDF or run the demo.</p>';
      return;
    }
    list.innerHTML = "";
    for (const r of rows) {
      const card = document.createElement("div");
      card.className = "mem-card";
      card.innerHTML = `
        <div>
          <strong>${escapeHtml(r.title || "(untitled)")}</strong>
        </div>
        <div class="mem-actions">
          <button type="button" class="btn sm ghost use-old-btn" title="Use as old (baseline)">Old</button>
          <button type="button" class="btn sm ghost use-new-btn" title="Use as new (compare target)">New</button>
          <button type="button" class="btn sm danger del-btn">Del</button>
        </div>
        <div class="mem-meta">${r.memory_id} · ${r.page_count || "?"}p · ${(r.created_at || "").slice(0, 19)}</div>
      `;
      card.querySelector(".use-old-btn").onclick = () => {
        oldSel.value = r.memory_id;
        toast(`Old baseline: ${r.title || r.memory_id}`);
      };
      card.querySelector(".use-new-btn").onclick = () => {
        newSel.value = r.memory_id;
        // clear file so memory wins
        const fi = $("#file-compare");
        if (fi) {
          fi.value = "";
          $("#name-compare").textContent = "No file selected";
        }
        toast(`New side: ${r.title || r.memory_id}`);
      };
      card.querySelector(".del-btn").onclick = async () => {
        if (!confirm(`Delete memory ${r.memory_id}?`)) return;
        await api(`/api/memories/${r.memory_id}`, { method: "DELETE" });
        toast("Deleted");
        loadMemories();
        loadHealth();
      };
      list.appendChild(card);
    }
  } catch (e) {
    list.innerHTML = `<p class="hint">Failed to load: ${escapeHtml(e.message)}</p>`;
  }
}

function escapeHtml(s) {
  return String(s)
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;");
}

function changeKind(c) {
  const cls = (c.change_class || "").toLowerCase();
  if (cls.includes("removed") || cls.includes("deleted")) return "removed";
  if (cls.includes("added")) return "added";
  if (cls.includes("changed") || cls.includes("modified") || cls.includes("renamed") || cls.includes("shift") || cls.includes("moved") || cls.includes("reordered")) {
    return "changed";
  }
  return "changed";
}

/**
 * Client-side safety net: if before/after look like whole sections (long + mostly same),
 * shrink to only differing lines / character spans.
 */
function compactDiffClient(before, after) {
  const a = (before || "").replace(/\r\n/g, "\n").replace(/\r/g, "\n");
  const b = (after || "").replace(/\r\n/g, "\n").replace(/\r/g, "\n");
  if (!a && !b) return { before: "", after: "" };
  if (a === b) return { before: "", after: "" };

  // Already short → keep
  if (a.length <= 220 && b.length <= 220) return { before: a, after: b };

  const al = a.split("\n");
  const bl = b.split("\n");
  // Simple LCS-ish via set of equal lines walk
  const onlyA = [];
  const onlyB = [];
  const bCount = new Map();
  for (const line of bl) bCount.set(line, (bCount.get(line) || 0) + 1);
  for (const line of al) {
    const n = bCount.get(line) || 0;
    if (n > 0) bCount.set(line, n - 1);
    else onlyA.push(line);
  }
  const aCount = new Map();
  for (const line of al) aCount.set(line, (aCount.get(line) || 0) + 1);
  for (const line of bl) {
    const n = aCount.get(line) || 0;
    if (n > 0) aCount.set(line, n - 1);
    else onlyB.push(line);
  }

  if (onlyA.length || onlyB.length) {
    let left = onlyA.join("\n").trim();
    let right = onlyB.join("\n").trim();
    // If still one long almost-equal line, focus on char delta
    if (onlyA.length === 1 && onlyB.length === 1 && onlyA[0].length > 80) {
      const focused = focusCharDelta(onlyA[0], onlyB[0]);
      left = focused.left;
      right = focused.right;
    }
    if (left.length > 400) left = left.slice(0, 399) + "…";
    if (right.length > 400) right = right.slice(0, 399) + "…";
    return { before: left, after: right };
  }

  // Fallback character focus on whole block
  const focused = focusCharDelta(a.replace(/\s+/g, " ").trim(), b.replace(/\s+/g, " ").trim());
  return { before: focused.left, after: focused.right };
}

function focusCharDelta(oldLine, newLine, pad = 48) {
  if (!oldLine) return { left: "", right: newLine || "" };
  if (!newLine) return { left: oldLine, right: "" };
  let start = 0;
  const minLen = Math.min(oldLine.length, newLine.length);
  while (start < minLen && oldLine[start] === newLine[start]) start++;
  let oEnd = oldLine.length - 1;
  let nEnd = newLine.length - 1;
  while (oEnd >= start && nEnd >= start && oldLine[oEnd] === newLine[nEnd]) {
    oEnd--;
    nEnd--;
  }
  const o0 = Math.max(0, start - pad);
  const o1 = Math.min(oldLine.length, oEnd + 1 + pad);
  const n0 = Math.max(0, start - pad);
  const n1 = Math.min(newLine.length, nEnd + 1 + pad);
  let left = oldLine.slice(o0, o1);
  let right = newLine.slice(n0, n1);
  if (o0 > 0) left = "…" + left;
  if (o1 < oldLine.length) left = left + "…";
  if (n0 > 0) right = "…" + right;
  if (n1 < newLine.length) right = right + "…";
  return { left, right };
}

function sideCells(c) {
  const kind = changeKind(c);
  let before = c.before;
  let after = c.after;
  // Section add/remove often only have title/description
  if (!before && !after) {
    if (kind === "removed") {
      before = c.description || c.title || "—";
      after = "";
    } else if (kind === "added") {
      before = "";
      after = c.description || c.title || "—";
    } else {
      before = c.description || "";
      after = c.description || "";
    }
  }
  // Shrink whole-section dumps to real deltas
  if (
    (before && after && (before.length > 180 || after.length > 180)) ||
    (before && after && before.length > 40 && after.length > 40)
  ) {
    const compact = compactDiffClient(before, after);
    // Only use compact if it actually shortened something or found a delta
    if (compact.before !== before || compact.after !== after) {
      if (compact.before || compact.after) {
        before = compact.before;
        after = compact.after;
      }
    }
  }
  return { kind, before: before || "", after: after || "" };
}

function collectVisualScenes(visual) {
  if (!visual) return [];
  let scenes = visual.scenes || [];
  if (!scenes.length && visual.pages?.length) {
    const byScene = new Map();
    for (const p of visual.pages) {
      const sid = p.scene_id || `p${p.page}`;
      if (!byScene.has(sid)) {
        byScene.set(sid, {
          scene_id: sid,
          kind: p.scene_kind || "changed",
          callout: p.callout || "",
          detail: "",
          bullets: [],
          label: (p.labels && p.labels[0]) || "",
          old_page: null,
          new_page: null,
          old_url: null,
          new_url: null,
        });
      }
      const sc = byScene.get(sid);
      if (p.side === "old") {
        sc.old_url = p.url;
        sc.old_page = p.page;
      } else {
        sc.new_url = p.url;
        sc.new_page = p.page;
      }
      if (p.callout) sc.callout = p.callout;
    }
    scenes = [...byScene.values()];
  }
  return scenes;
}

function renderTextDiffPanel(changes) {
  if (!changes.length) {
    return `<p class="hint">No text-level differences detected.</p>`;
  }
  let html = `
    <div class="acc-toolbar">
      <button type="button" class="btn ghost sm" data-acc-action="expand-all" data-acc-group="text">Expand all</button>
      <button type="button" class="btn ghost sm" data-acc-action="collapse-all" data-acc-group="text">Collapse all</button>
      <span class="hint" style="margin:0">${changes.length} item${changes.length === 1 ? "" : "s"}</span>
    </div>
    <div class="accordion" data-acc-group="text">
  `;
  changes.forEach((c, i) => {
    const { kind, before, after } = sideCells(c);
    const open = i === 0 ? " open" : "";
    html += `
      <details class="acc-item kind-${kind}"${open} data-acc-kind="${kind}">
        <summary class="acc-summary">
          <span class="acc-chevron" aria-hidden="true"></span>
          <span class="mono acc-idx">#${i + 1}</span>
          <span class="impact ${impactClass(c.impact)}">${escapeHtml(c.impact || "—")}</span>
          <code class="type-tag">${escapeHtml(c.change_class || "")}</code>
          <span class="acc-title">${escapeHtml(c.title || "Change")}</span>
        </summary>
        <div class="acc-body">
          <div class="sbs-pair">
            <div class="sbs-pane before">
              <div class="sbs-pane-label">OLD</div>
              <pre class="sbs-text">${before ? escapeHtml(before) : '<span class="empty-mark">(not present)</span>'}</pre>
            </div>
            <div class="sbs-pane after">
              <div class="sbs-pane-label">NEW</div>
              <pre class="sbs-text">${after ? escapeHtml(after) : '<span class="empty-mark">(not present)</span>'}</pre>
            </div>
          </div>
        </div>
      </details>
    `;
  });
  html += `</div>`;
  return html;
}

/** Last compare payload — view switches re-render without re-compare */
let lastReport = null;
let lastMeta = {};
// Prefer visual crops when available — they worked best for "see the change"
let preferredView = localStorage.getItem("diffmind_view") || "visual";
let activeLenses = new Set(); // empty = all
let tourIndex = 0;
let tourReviewed = new Set();

function pageUrl(memoryId, page, zoom = 1.5, opts = {}) {
  if (!memoryId || !page) return "";
  let url = `/api/memories/${encodeURIComponent(memoryId)}/page/${page}?zoom=${zoom}`;
  if (opts.q) url += `&q=${encodeURIComponent(String(opts.q).slice(0, 180))}`;
  if (opts.crop) url += `&crop=true`;
  if (opts.kind) url += `&kind=${encodeURIComponent(opts.kind)}`;
  return url;
}

function itemPassesLens(item) {
  if (!activeLenses.size) return true;
  const lenses = item.lenses || [];
  for (const L of activeLenses) {
    if (lenses.includes(L)) return true;
    if (L === "high" && ["high", "critical"].includes((item.impact || "").toLowerCase())) return true;
    if (L === item.kind) return true;
  }
  return false;
}

function renderLensBar(views) {
  const lenses = views?.lenses || [];
  if (!lenses.length) return "";
  let html = `<div class="lens-bar" aria-label="Filter by what you care about">
    <span class="lens-label">Focus</span>
    <button type="button" class="lens-chip${!activeLenses.size ? " active" : ""}" data-lens="__all">All</button>`;
  for (const L of lenses) {
    const on = activeLenses.has(L.id);
    html += `<button type="button" class="lens-chip${on ? " active" : ""}" data-lens="${escapeHtml(L.id)}">
      ${escapeHtml(L.label)} <span class="tab-count">${L.count}</span>
    </button>`;
  }
  html += `</div>`;
  return html;
}

function evidenceBtn(item) {
  const hasPage =
    item.old_page ||
    item.new_page ||
    item.old_context_page ||
    item.new_context_page;
  const hasText = item.before || item.after;
  const hasCrop = item.old_url || item.new_url;
  if (!hasPage && !hasText && !hasCrop) return "";
  const b = (item.before || "").slice(0, 160).replace(/"/g, "'");
  const a = (item.after || "").slice(0, 160).replace(/"/g, "'");
  return `<button type="button" class="btn ghost sm evidence-btn"
    data-evidence-id="${escapeHtml(item.id || "")}"
    data-old-page="${item.old_page || ""}"
    data-new-page="${item.new_page || ""}"
    data-old-context-page="${item.old_context_page || ""}"
    data-new-context-page="${item.new_context_page || ""}"
    data-before="${escapeHtml(b)}"
    data-after="${escapeHtml(a)}"
    data-kind="${escapeHtml(item.kind || "changed")}"
    data-old-url="${escapeHtml(item.old_url || "")}"
    data-new-url="${escapeHtml(item.new_url || "")}"
    data-title="${escapeHtml(item.title || item.claim || "")}">Show where</button>`;
}

function renderBaPair(before, after, kind = "") {
  let beforeHtml, afterHtml;
  if (kind === "removed") {
    beforeHtml = before
      ? escapeHtml(before)
      : '<span class="empty-mark">(no text captured)</span>';
    afterHtml = '<span class="empty-mark">Removed from updated document</span>';
  } else if (kind === "added") {
    beforeHtml = '<span class="empty-mark">Not on previous document</span>';
    afterHtml = after
      ? escapeHtml(after)
      : '<span class="empty-mark">(no text captured)</span>';
  } else {
    beforeHtml = before
      ? escapeHtml(before)
      : '<span class="empty-mark">(not present)</span>';
    afterHtml = after
      ? escapeHtml(after)
      : '<span class="empty-mark">(not present)</span>';
  }
  return `<div class="sbs-pair">
    <div class="sbs-pane before">
      <div class="sbs-pane-label">Before</div>
      <pre class="sbs-text">${beforeHtml}</pre>
    </div>
    <div class="sbs-pane after">
      <div class="sbs-pane-label">After</div>
      <pre class="sbs-text">${afterHtml}</pre>
    </div>
  </div>`;
}

function renderBriefView(views) {
  const b = views?.brief || { material: [], cosmetic: [], counts: {}, bottom_line: "" };
  const material = (b.material || []).filter(itemPassesLens);
  const cosmetic = (b.cosmetic || []).filter(itemPassesLens);
  let html = `
    <div class="view-intro">
      <p class="hint">A decision brief — what matters first. Evidence is optional, not the default.</p>
      ${renderLensBar(views)}
    </div>
    <div class="brief-bottom-line">
      <div class="brief-bl-label">Bottom line</div>
      <p>${escapeHtml(b.bottom_line || b.executive_summary || "—")}</p>
    </div>
  `;
  if (!material.length && !cosmetic.length) {
    return html + `<p class="hint">No differences match the current focus filters.</p>`;
  }
  const section = (title, items, cls) => {
    if (!items.length) return "";
    let s = `<section class="brief-section ${cls}"><h3>${escapeHtml(title)} <span class="tab-count">${items.length}</span></h3><ol class="brief-list">`;
    items.forEach((it, i) => {
      s += `<li class="brief-item kind-${escapeHtml(it.kind)}" data-item-id="${escapeHtml(it.id)}">
        <div class="brief-item-head">
          <span class="brief-num">${i + 1}</span>
          <span class="impact ${impactClass(it.impact)}">${escapeHtml(it.impact || "—")}</span>
          <span class="kind-pill kind-${escapeHtml(it.kind)}">${escapeHtml(kindLabel(it.kind))}</span>
        </div>
        <p class="brief-claim">${escapeHtml(it.claim || it.title || "")}</p>
        ${it.why ? `<p class="brief-why">${escapeHtml(it.why)}</p>` : ""}
        <div class="brief-actions">
          <button type="button" class="btn ghost sm" data-toggle-proof="${escapeHtml(it.id)}">Toggle proof</button>
          ${evidenceBtn(it)}
        </div>
        <div class="brief-proof hidden" data-proof="${escapeHtml(it.id)}">
          ${renderBaPair(it.before, it.after, it.kind)}
        </div>
      </li>`;
    });
    s += `</ol></section>`;
    return s;
  };
  html += section("Needs attention", material, "material");
  html += section("Lower priority", cosmetic, "cosmetic");
  return html;
}

function renderTourView(views) {
  const t = views?.tour || { steps: [], total: 0 };
  let steps = (t.steps || []).filter(itemPassesLens);
  if (tourIndex >= steps.length) tourIndex = Math.max(0, steps.length - 1);
  const step = steps[tourIndex];
  let html = `
    <div class="view-intro">
      <p class="hint">${escapeHtml(t.hint || "One change at a time. Finish the path to complete review.")}</p>
      ${renderLensBar(views)}
    </div>
  `;
  if (!step) {
    return html + `<p class="hint">No steps match the current focus.</p>`;
  }
  const reviewed = tourReviewed.has(step.id);
  html += `
    <div class="tour-shell" data-tour-total="${steps.length}">
      <div class="tour-progress">
        <div class="tour-progress-bar" style="width:${((tourIndex + 1) / steps.length) * 100}%"></div>
      </div>
      <div class="tour-meta">
        <span class="mono">Step ${tourIndex + 1} of ${steps.length}</span>
        <span class="impact ${impactClass(step.impact)}">${escapeHtml(step.impact || "—")}</span>
        <span class="kind-pill kind-${escapeHtml(step.kind)}">${escapeHtml(kindLabel(step.kind))}</span>
        ${reviewed ? '<span class="pill ok">Reviewed</span>' : ""}
      </div>
      <h3 class="tour-headline">${escapeHtml(step.headline || step.title || "")}</h3>
      ${step.detail ? `<p class="tour-detail">${escapeHtml(step.detail)}</p>` : ""}
      ${step.why ? `<p class="brief-why">${escapeHtml(step.why)}</p>` : ""}
      ${renderBaPair(step.before, step.after, step.kind)}
      <div class="tour-actions">
        <button type="button" class="btn ghost" data-tour="back" ${tourIndex === 0 ? "disabled" : ""}>← Back</button>
        <button type="button" class="btn ghost" data-tour="skip">Skip</button>
        <button type="button" class="btn primary" data-tour="review">${reviewed ? "Next →" : "Mark reviewed →"}</button>
        ${evidenceBtn(step)}
      </div>
      <p class="hint tour-foot">${tourReviewed.size} marked reviewed · ${steps.length - tourReviewed.size} remaining in full set</p>
    </div>
  `;
  return html;
}

function renderSamelessView(views) {
  const s = views?.sameless || { blocks: [], counts: {} };
  const blocks = s.blocks || [];
  let html = `
    <div class="view-intro">
      <p class="hint">${escapeHtml(s.hint || "Only differences are shown. Unchanged stretches collapse.")}</p>
      ${renderLensBar(views)}
      <p class="mono dim">deltas=${s.counts?.deltas ?? 0} · spacers=${s.counts?.spacers ?? 0}</p>
    </div>
    <div class="sameless-doc">
  `;
  let any = false;
  for (const b of blocks) {
    if (b.type === "spacer") {
      html += `<div class="sameless-spacer">${escapeHtml(b.label || "··· unchanged ···")}</div>`;
      continue;
    }
    if (!itemPassesLens(b)) continue;
    any = true;
    const mark = b.kind === "added" ? "+" : b.kind === "removed" ? "−" : "~";
    html += `
      <article class="sameless-block kind-${escapeHtml(b.kind)}" data-item-id="${escapeHtml(b.id || "")}">
        <div class="sameless-head">
          <span class="sameless-mark">${mark}</span>
          <span class="kind-pill kind-${escapeHtml(b.kind)}">${escapeHtml(kindLabel(b.kind))}</span>
          <span class="impact ${impactClass(b.impact)}">${escapeHtml(b.impact || "—")}</span>
          <strong>${escapeHtml(b.section_title || b.title || "")}</strong>
          ${evidenceBtn(b)}
        </div>
        <p class="sameless-claim">${escapeHtml(b.claim || "")}</p>
        ${
          b.kind === "removed"
            ? `<div class="sameless-removed"><pre>${escapeHtml(b.before || "")}</pre></div>`
            : b.kind === "added"
              ? `<div class="sameless-added"><pre>${escapeHtml(b.after || "")}</pre></div>`
              : renderBaPair(b.before, b.after, b.kind)
        }
      </article>`;
  }
  if (!any) html += `<p class="hint">No delta blocks match the current focus.</p>`;
  html += `</div>`;
  return html;
}

function renderEvidenceModalShell() {
  return `
    <div id="evidence-modal" class="evidence-modal hidden" role="dialog" aria-label="Where to look">
      <div class="evidence-backdrop" data-evidence-close></div>
      <div class="evidence-panel">
        <div class="evidence-panel-head">
          <div>
            <strong data-ev-title>Where to look</strong>
            <p class="hint evidence-look-hint" data-ev-hint style="margin:0.25rem 0 0">
              Highlighted box = the change. Scroll the pane if needed.
            </p>
          </div>
          <button type="button" class="btn ghost sm" data-evidence-close>Close</button>
        </div>
        <div data-ev-claim class="evidence-claim"></div>
        <div data-ev-text class="evidence-text"></div>
        <div class="reader-pair evidence-pages">
          <div class="reader-pane">
            <div class="reader-pane-head">
              <strong>Previous</strong>
              <span class="mono" data-ev-old-label></span>
              <span class="pill chrome" data-ev-old-badge hidden>look for highlight</span>
            </div>
            <div class="reader-img-wrap"><img data-ev-old-img alt="Previous — change highlighted" /></div>
            <p class="hint" data-ev-old-empty hidden>No previous page / snippet for this side.</p>
          </div>
          <div class="reader-pane">
            <div class="reader-pane-head">
              <strong>Updated</strong>
              <span class="mono" data-ev-new-label></span>
              <span class="pill chrome" data-ev-new-badge hidden>look for highlight</span>
            </div>
            <div class="reader-img-wrap"><img data-ev-new-img alt="Updated — change highlighted" /></div>
            <p class="hint" data-ev-new-empty hidden>No updated page / snippet for this side.</p>
          </div>
        </div>
      </div>
    </div>
  `;
}

function renderReport(report, meta = {}) {
  const el = $("#report");
  if (!report) {
    el.className = "report empty";
    el.innerHTML = '<p class="hint">No report.</p>';
    return;
  }
  lastReport = report;
  lastMeta = meta;
  el.className = "report";

  const views = report.views || {};
  const n = (report.changes || []).length;
  const high = (report.changes || []).filter((c) =>
    ["high", "critical"].includes((c.impact || "").toLowerCase())
  ).length;
  const briefC = views.brief?.counts || {};
  const tourN = (views.tour?.steps || []).length;
  const sameN = views.sameless?.counts?.deltas ?? 0;
  const scenes = collectVisualScenes(report.visual);
  const hasVisual = scenes.length > 0;
  const visualSummary = report.visual?.summary || report.executive_summary || views.brief?.executive_summary || "";

  // Prefer Visual when crops exist; fall back if user forced another mode that isn't available
  let defaultView = preferredView;
  if (!["visual", "brief", "tour", "sameless"].includes(defaultView)) {
    defaultView = hasVisual ? "visual" : "brief";
  }
  if (defaultView === "visual" && !hasVisual) {
    defaultView = "brief";
  }

  let html = `
    <div class="exec">
      <div class="exec-top">
        <strong>See the differences</strong>
        <span class="pill ok">${hasVisual ? `${scenes.length} visual` : `${n} text`} change${(hasVisual ? scenes.length : n) === 1 ? "" : "s"}${high ? ` · ${high} high-impact` : ""}</span>
      </div>
      <div class="exec-sum">${escapeHtml(visualSummary)}</div>
      <div class="mem-meta" style="margin-top:0.5rem">
        old=${escapeHtml(report.old_memory_id || meta.old_memory_id || "")}
        → new=${escapeHtml(report.new_memory_id || meta.new_memory_id || "")}
        · similarity=${report.fingerprint_similarity != null ? Number(report.fingerprint_similarity).toFixed(2) : "?"}
      </div>
    </div>
  `;
  if (report.identity_warning) {
    html += `<p class="hint" style="color:var(--med)">⚠ Identity warning — documents may be unrelated.</p>`;
  }

  html += `
    <div class="view-mode-bar view-mode-bar-4" role="tablist" aria-label="How to see differences">
      <button type="button" class="view-mode-btn${defaultView === "visual" ? " active" : ""}" data-view="visual" role="tab"
        ${hasVisual ? "" : "disabled"} title="${hasVisual ? "Highlighted crops of each change" : "No visual crops for this compare"}">
        <span class="vm-title">Visual</span>
        <span class="vm-desc">Images of what changed</span>
        <span class="tab-count">${scenes.length}</span>
      </button>
      <button type="button" class="view-mode-btn${defaultView === "brief" ? " active" : ""}" data-view="brief" role="tab">
        <span class="vm-title">Brief</span>
        <span class="vm-desc">Decide what matters</span>
        <span class="tab-count">${briefC.material ?? n}</span>
      </button>
      <button type="button" class="view-mode-btn${defaultView === "tour" ? " active" : ""}" data-view="tour" role="tab">
        <span class="vm-title">Tour</span>
        <span class="vm-desc">One change at a time</span>
        <span class="tab-count">${tourN}</span>
      </button>
      <button type="button" class="view-mode-btn${defaultView === "sameless" ? " active" : ""}" data-view="sameless" role="tab">
        <span class="vm-title">Sameless</span>
        <span class="vm-desc">Read only the deltas</span>
        <span class="tab-count">${sameN}</span>
      </button>
    </div>
  `;

  // Visual first — primary “see the change” surface
  html += `<div class="tab-panel view-panel${defaultView === "visual" ? " active" : ""}" data-panel="visual">`;
  if (hasVisual) {
    html += renderVisual(report.visual, { scenes, openFirst: Math.min(5, scenes.length) });
  } else {
    html += `<p class="hint">No visual crops for this compare (need stored PDFs with detectable layout changes). Try Brief or Sameless, or re-ingest both PDFs.</p>`;
    if (report.visual?.error) {
      html += `<p class="hint" style="color:var(--med)">${escapeHtml(report.visual.error)}</p>`;
    }
  }
  html += `</div>`;

  html += `<div class="tab-panel view-panel${defaultView === "brief" ? " active" : ""}" data-panel="brief">${renderBriefView(views)}</div>`;
  html += `<div class="tab-panel view-panel${defaultView === "tour" ? " active" : ""}" data-panel="tour">${renderTourView(views)}</div>`;
  html += `<div class="tab-panel view-panel${defaultView === "sameless" ? " active" : ""}" data-panel="sameless">${renderSamelessView(views)}</div>`;
  html += renderEvidenceModalShell();

  el.innerHTML = html;
  bindReportUi(el, views);
}

function openEvidence(views, opts = {}) {
  const modal = $("#evidence-modal");
  if (!modal) return;
  const report = lastReport || {};
  const ev = views.evidence || views.dual_reader || {};
  const oldMid = ev.old_memory_id;
  const newMid = ev.new_memory_id;
  const kind = opts.kind || "changed";
  const before = opts.before || "";
  const after = opts.after || "";
  const title = opts.title || "Where to look";

  // Prefer pre-built visual crops when we have them for this change
  const scenes = collectVisualScenes(report.visual);
  let scene = null;
  if (opts.id) {
    scene = scenes.find((s) => s.scene_id === opts.id || s.label === opts.id);
  }
  if (!scene && (opts.old_url || opts.new_url)) {
    scene = {
      old_url: opts.old_url,
      new_url: opts.new_url,
      old_page: opts.old_page,
      new_page: opts.new_page,
    };
  }
  if (!scene && scenes.length && (opts.old_page || opts.new_page)) {
    scene =
      scenes.find(
        (s) =>
          (opts.old_page && s.old_page === opts.old_page) ||
          (opts.new_page && s.new_page === opts.new_page)
      ) || null;
  }

  // Content pages vs orientation-only pages (add/remove when one side has no section)
  let oldPage = opts.old_page || scene?.old_page || null;
  let newPage = opts.new_page || scene?.new_page || null;
  const oldContextOnly = !oldPage && !!opts.old_context_page;
  const newContextOnly = !newPage && !!opts.new_context_page;
  if (!oldPage && opts.old_context_page) oldPage = opts.old_context_page;
  if (!newPage && opts.new_context_page) newPage = opts.new_context_page;

  modal.classList.remove("hidden");
  const t = modal.querySelector("[data-ev-title]");
  if (t) t.textContent = title;
  const hint = modal.querySelector("[data-ev-hint]");
  const claim = modal.querySelector("[data-ev-claim]");
  const text = modal.querySelector("[data-ev-text]");
  const oldImg = modal.querySelector("[data-ev-old-img]");
  const newImg = modal.querySelector("[data-ev-new-img]");
  const oldLab = modal.querySelector("[data-ev-old-label]");
  const newLab = modal.querySelector("[data-ev-new-label]");
  const oldBadge = modal.querySelector("[data-ev-old-badge]");
  const newBadge = modal.querySelector("[data-ev-new-badge]");
  const oldEmpty = modal.querySelector("[data-ev-old-empty]");
  const newEmpty = modal.querySelector("[data-ev-new-empty]");

  if (claim) {
    claim.innerHTML = `<div class="evidence-claim-box">
      <span class="kind-pill kind-${escapeHtml(kind)}">${escapeHtml(kindLabel(kind))}</span>
      <strong>${escapeHtml(title)}</strong>
    </div>`;
  }
  if (text) {
    text.innerHTML =
      `<p class="evidence-instruction"><strong>What changed (text):</strong></p>` +
      renderBaPair(before, after, kind);
  }

  const useCrops = !!(scene && (scene.old_url || scene.new_url));
  if (hint) {
    if (kind === "removed") {
      hint.textContent =
        "Removed content is highlighted on Previous. Updated side intentionally has no matching section — that is the change.";
    } else if (kind === "added") {
      hint.textContent =
        "New content is highlighted on Updated. Previous side has no matching section — that is the change.";
    } else if (useCrops) {
      hint.textContent = "Pre-cropped around the change — left previous, right updated.";
    } else {
      hint.textContent =
        "Colored box marks where the change is. Images are cropped around the match when possible.";
    }
  }

  function setSide(side, page, snippet, cropUrl, contextOnly) {
    const img = side === "old" ? oldImg : newImg;
    const lab = side === "old" ? oldLab : newLab;
    const badge = side === "old" ? oldBadge : newBadge;
    const empty = side === "old" ? oldEmpty : newEmpty;
    const mid = side === "old" ? oldMid : newMid;
    const hasPdf = side === "old" ? ev.has_old_pdf : ev.has_new_pdf;
    const k = side === "old" ? (kind === "added" ? "changed" : kind === "removed" ? "removed" : kind) : kind;

    // Intentional absence (removed from updated / added vs previous)
    if (!page && !cropUrl) {
      if (img) img.style.display = "none";
      if (badge) {
        badge.hidden = false;
        badge.textContent =
          kind === "removed" && side === "new"
            ? "not on updated"
            : kind === "added" && side === "old"
              ? "not on previous"
              : "n/a";
      }
      if (lab) lab.textContent = "—";
      if (empty) {
        empty.hidden = false;
        if (kind === "removed" && side === "new") {
          empty.innerHTML =
            "<strong>Removed from the updated document.</strong><br/>That absence is the difference — there is no “after” location to highlight.";
        } else if (kind === "added" && side === "old") {
          empty.innerHTML =
            "<strong>Not on the previous document.</strong><br/>That absence is the difference — there is no “before” location to highlight.";
        } else {
          empty.textContent = "No page for this side.";
        }
      }
      return;
    }

    if (lab) {
      lab.textContent = page ? `p.${page}${contextOnly ? " (nearby)" : ""}` : cropUrl ? "crop" : "—";
    }

    if (cropUrl) {
      if (img) {
        img.style.display = "";
        img.src = cropUrl;
      }
      if (badge) {
        badge.hidden = false;
        badge.textContent = "change crop";
      }
      if (empty) empty.hidden = true;
      return;
    }

    if (hasPdf && mid && page) {
      // Only search-highlight when this side owns the content (not mere context)
      const q = contextOnly ? "" : snippet || (side === "old" ? before : after) || "";
      if (img) {
        img.style.display = "";
        img.src = pageUrl(mid, page, 1.7, {
          q: q || undefined,
          crop: !!q,
          kind: k,
        });
      }
      if (badge) {
        badge.hidden = false;
        if (contextOnly) {
          badge.textContent =
            kind === "removed" && side === "new"
              ? "section gone (nearby page)"
              : kind === "added" && side === "old"
                ? "section not here yet"
                : "context page";
        } else {
          badge.textContent = q ? "highlight = change" : "full page";
        }
      }
      if (empty) empty.hidden = true;
      return;
    }

    if (img) img.style.display = "none";
    if (badge) badge.hidden = true;
    if (empty) {
      empty.hidden = false;
      empty.textContent = "No PDF stored for this side — re-ingest the document.";
    }
  }

  // Removals: only previous has the content. Don't force a fake "updated" highlight.
  // Additions: only updated has the content.
  const oldSnippet = kind === "added" ? "" : before;
  const newSnippet = kind === "removed" ? "" : after;
  const showOldPage = kind === "added" ? oldPage || opts.old_context_page : oldPage;
  const showNewPage = kind === "removed" ? null : newPage; // no "where" on new for pure remove
  // If user wants orientation on updated for a removal, use context page with clear badge
  const newOrientPage = kind === "removed" ? opts.new_context_page || null : showNewPage;
  const newIsContext = kind === "removed" && !!newOrientPage;

  setSide(
    "old",
    kind === "added" ? opts.old_context_page || null : oldPage,
    oldSnippet,
    scene?.old_url || opts.old_url || "",
    kind === "added" && !!opts.old_context_page && !oldPage
  );
  setSide(
    "new",
    kind === "removed" ? null : newPage, // intentionally empty for pure removals
    newSnippet,
    scene?.new_url || opts.new_url || "",
    false
  );

  // Optional: if we have a context page for removed→new, show it under empty message? 
  // Prefer clear empty over confusing full page. User already found full-page confusing.
}

function bindReportUi(root, views = {}) {
  const reRender = () => {
    if (lastReport) renderReport(lastReport, lastMeta);
  };

  root.querySelectorAll(".view-mode-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      if (btn.disabled) return;
      preferredView = btn.dataset.view;
      try {
        localStorage.setItem("diffmind_view", preferredView);
      } catch (_) {}
      root.querySelectorAll(".view-mode-btn").forEach((b) => b.classList.toggle("active", b === btn));
      root.querySelectorAll(".view-panel").forEach((p) => {
        p.classList.toggle("active", p.dataset.panel === preferredView);
      });
    });
  });

  // Visual scene filters + expand/collapse
  root.querySelectorAll("[data-filter-kind]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const kind = btn.dataset.filterKind;
      const group = root.querySelector('.accordion[data-acc-group="calendar"]');
      if (!group) return;
      root.querySelectorAll("[data-filter-kind]").forEach((b) => b.classList.toggle("active", b === btn));
      group.querySelectorAll(".acc-item").forEach((item) => {
        item.hidden = !(kind === "all" || item.dataset.accKind === kind);
      });
    });
  });
  root.querySelectorAll("[data-acc-action]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const group = btn.dataset.accGroup;
      const open = btn.dataset.accAction === "expand-all";
      root.querySelectorAll(`.accordion[data-acc-group="${group}"] .acc-item`).forEach((d) => {
        if (d.hidden) return;
        d.open = open;
      });
    });
  });

  // Lens chips — re-render active view with filter
  root.querySelectorAll("[data-lens]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const id = btn.dataset.lens;
      if (id === "__all") {
        activeLenses.clear();
      } else if (activeLenses.has(id)) {
        activeLenses.delete(id);
      } else {
        activeLenses.add(id);
      }
      tourIndex = 0;
      reRender();
    });
  });

  // Toggle proof in brief
  root.querySelectorAll("[data-toggle-proof]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const id = btn.dataset.toggleProof;
      const box = root.querySelector(`[data-proof="${CSS.escape(id)}"]`);
      if (box) box.classList.toggle("hidden");
    });
  });

  // Evidence peek — always pass snippets so the page can highlight where to look
  root.querySelectorAll(".evidence-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      const id = btn.dataset.evidenceId;
      const oldP = parseInt(btn.dataset.oldPage || "0", 10) || null;
      const newP = parseInt(btn.dataset.newPage || "0", 10) || null;
      const title = btn.dataset.title || "Where to look";
      const all = [
        ...(views.brief?.material || []),
        ...(views.brief?.cosmetic || []),
        ...(views.tour?.steps || []),
        ...(views.sameless?.blocks || []).filter((b) => b.type === "delta"),
        ...(views.evidence?.anchors || []),
      ];
      const item = all.find((x) => x.id === id) || {};
      openEvidence(views, {
        id,
        kind: btn.dataset.kind || item.kind || "changed",
        old_page: oldP || item.old_page,
        new_page: newP || item.new_page,
        old_context_page:
          parseInt(btn.dataset.oldContextPage || "0", 10) || item.old_context_page || null,
        new_context_page:
          parseInt(btn.dataset.newContextPage || "0", 10) || item.new_context_page || null,
        title: title || item.claim || item.title,
        // Prefer full text from the item (for heading+body highlight); data-* is truncated
        before: item.before || btn.dataset.before || "",
        after: item.after || btn.dataset.after || "",
        old_url: btn.dataset.oldUrl || item.old_url || "",
        new_url: btn.dataset.newUrl || item.new_url || "",
      });
    });
  });
  root.querySelectorAll("[data-evidence-close]").forEach((el) => {
    el.addEventListener("click", () => {
      $("#evidence-modal")?.classList.add("hidden");
    });
  });

  // Tour navigation
  const steps = (views.tour?.steps || []).filter(itemPassesLens);
  root.querySelectorAll("[data-tour]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const act = btn.dataset.tour;
      const step = steps[tourIndex];
      if (act === "back") {
        tourIndex = Math.max(0, tourIndex - 1);
        reRender();
      } else if (act === "skip") {
        tourIndex = Math.min(steps.length - 1, tourIndex + 1);
        reRender();
      } else if (act === "review") {
        if (step) tourReviewed.add(step.id);
        if (tourIndex < steps.length - 1) tourIndex += 1;
        reRender();
      }
    });
  });
}

function sceneArrow(kind) {
  if (kind === "added")
    return { symbol: "⟶", text: "new on updated →" };
  if (kind === "removed")
    return { symbol: "⟵", text: "← only on previous" };
  return { symbol: "⟷", text: "same hearing, text differs" };
}

function kindLabel(kind) {
  if (kind === "added") return "Added";
  if (kind === "removed") return "Removed";
  if (kind === "changed") return "Changed";
  if (kind === "same") return "Same";
  if (kind === "muted") return "—";
  return kind || "Change";
}

function renderLayerMeta(layers) {
  if (!layers || typeof layers !== "object") return "";
  const chromeOnly = layers.template_only_delta;
  const chromeChanged = layers.template_changed;
  const structureChanged = layers.structure_changed;
  if (!chromeChanged && !structureChanged && !layers.summary) return "";

  const fieldRows = (layers.template_field_changes || [])
    .map(
      (f) =>
        `<tr><td class="mono">${escapeHtml(f.field)}</td>` +
        `<td>${escapeHtml(f.before || "—")}</td>` +
        `<td>${escapeHtml(f.after || "—")}</td></tr>`
    )
    .join("");

  const badge = chromeOnly
    ? `<span class="pill chrome">template-only delta</span>`
    : chromeChanged
      ? `<span class="pill chrome">page chrome differs</span>`
      : `<span class="pill ok">layers</span>`;

  let body = `<p class="hint">${escapeHtml(layers.summary || "")}</p>`;
  if (fieldRows) {
    body += `
      <table class="chrome-table">
        <thead><tr><th>Chrome field</th><th>Previous</th><th>Updated</th></tr></thead>
        <tbody>${fieldRows}</tbody>
      </table>`;
  }
  if (structureChanged && (layers.structure_notes || []).length) {
    body += `<p class="hint">${escapeHtml((layers.structure_notes || []).join(" "))}</p>`;
  }
  body += `<p class="hint dim-note">
    Page elements are split into <strong>content</strong> (hearings),
    <strong>structure</strong> (headers/banners), and <strong>template</strong>
    (print stamp, page N of M, parameters). Only content drives the cards below.
  </p>`;

  return `
    <div class="layer-meta ${chromeOnly ? "layer-meta-chrome-only" : ""}">
      <div class="exec-top" style="margin-bottom:0.35rem">
        <h4 style="margin:0;font-size:0.95rem">Page layers</h4>
        ${badge}
      </div>
      ${body}
    </div>`;
}

function renderVisual(visual, opts = {}) {
  if (visual.error && !visual.pages?.length && !visual.scenes?.length) {
    return `<div class="visual-block"><p class="hint" style="color:var(--med)">${escapeHtml(visual.error)}</p></div>`;
  }
  const stats = visual.stats || {};
  const nRem = stats.removed ?? 0;
  const nAdd = stats.added ?? 0;
  const nChg = stats.changed ?? 0;
  const nUn = stats.unchanged ?? 0;
  const scenes = opts.scenes || collectVisualScenes(visual);
  const openFirst = opts.openFirst ?? Math.min(5, scenes.length);

  let html = `
    <div class="visual-block">
      <p class="hint" style="margin-top:0">
        <strong>Previous</strong> (left) · <strong>Updated</strong> (right).
        Highlighted crops of each change — expand a row if collapsed.
      </p>
      <div class="change-count-strip" aria-label="Change counts">
        <button type="button" class="count-chip filter-chip muted active" data-filter-kind="all"><strong>${scenes.length}</strong> all</button>
        <button type="button" class="count-chip filter-chip removed" data-filter-kind="removed"><strong>${nRem}</strong> removed</button>
        <button type="button" class="count-chip filter-chip added" data-filter-kind="added"><strong>${nAdd}</strong> added</button>
        <button type="button" class="count-chip filter-chip changed" data-filter-kind="changed"><strong>${nChg}</strong> text</button>
        <span class="count-chip muted"><strong>${nUn}</strong> unchanged</span>
      </div>
  `;

  if (!scenes.length) {
    const chromeNote = visual.layers?.template_only_delta
      ? `<p class="hint">No content visual changes — only print chrome differs.</p>`
      : `<p class="hint">No visual change crops to show.</p>`;
    html += `${chromeNote}</div>`;
    return html;
  }

  html += `
    <div class="acc-toolbar">
      <button type="button" class="btn ghost sm" data-acc-action="expand-all" data-acc-group="calendar">Expand all</button>
      <button type="button" class="btn ghost sm" data-acc-action="collapse-all" data-acc-group="calendar">Collapse all</button>
      <span class="hint" style="margin:0">${escapeHtml(visual.summary || "")}</span>
    </div>
    <div class="accordion visual-scene-list" data-acc-group="calendar">
  `;

  scenes.forEach((sc, i) => {
    const kind = sc.kind || "changed";
    const arrow = sceneArrow(kind);
    const pages =
      sc.old_page || sc.new_page
        ? `p.${sc.old_page ?? "—"} → p.${sc.new_page ?? "—"}`
        : "";
    const bullets = (sc.bullets || [])
      .map((b) => `<li>${escapeHtml(b)}</li>`)
      .join("");
    const detailBlock =
      sc.detail || bullets
        ? `<div class="scene-detail">
            ${sc.detail ? `<p class="scene-detail-lead">${escapeHtml(sc.detail)}</p>` : ""}
            ${bullets ? `<ul class="scene-bullets">${bullets}</ul>` : ""}
          </div>`
        : "";
    // Open first N so images are immediately visible (what worked best)
    const open = i < openFirst ? " open" : "";
    html += `
      <details class="acc-item visual-scene kind-${escapeHtml(kind)}"${open} data-acc-kind="${kind}">
        <summary class="acc-summary visual-summary">
          <span class="acc-chevron" aria-hidden="true"></span>
          <span class="impact ${kind === "removed" ? "high" : kind === "added" ? "high" : "medium"}">${escapeHtml(kindLabel(kind))}</span>
          <span class="acc-title">${escapeHtml(sc.callout || sc.label || kind)}</span>
          <span class="mono dim acc-pages">${escapeHtml(pages)}</span>
        </summary>
        <div class="acc-body">
          ${detailBlock}
          <div class="visual-scene-pair">
            <div class="visual-pane visual-pane-old">
              <div class="visual-pane-label prev">Previous</div>
              ${
                sc.old_url
                  ? `<a href="${sc.old_url}" target="_blank" rel="noopener"><img src="${sc.old_url}" alt="Previous: ${escapeHtml(sc.label || "")}" loading="lazy" /></a>`
                  : `<p class="hint">—</p>`
              }
            </div>
            <div class="visual-bridge" title="${escapeHtml(arrow.text)}">
              <div class="bridge-arrow">${arrow.symbol}</div>
              <div class="bridge-text">${escapeHtml(arrow.text)}</div>
            </div>
            <div class="visual-pane visual-pane-new">
              <div class="visual-pane-label next">Updated</div>
              ${
                sc.new_url
                  ? `<a href="${sc.new_url}" target="_blank" rel="noopener"><img src="${sc.new_url}" alt="Updated: ${escapeHtml(sc.label || "")}" loading="lazy" /></a>`
                  : `<p class="hint">—</p>`
              }
            </div>
          </div>
        </div>
      </details>
    `;
  });

  html += `</div></div>`;
  return html;
}

$("#form-ingest").addEventListener("submit", async (e) => {
  e.preventDefault();
  const file = $("#file-ingest").files?.[0];
  const box = $("#ingest-result");
  if (!file) {
    toast("Choose a PDF first", true);
    return;
  }
  const fd = new FormData();
  fd.append("file", file);
  const title = $("#title-ingest").value.trim();
  if (title) fd.append("title", title);
  try {
    box.classList.remove("hidden", "error");
    box.textContent = "Ingesting…";
    const data = await api("/api/ingest", { method: "POST", body: fd });
    box.innerHTML = `Stored <code>${escapeHtml(data.memory_id)}</code>
      · ${data.sections} sections · ${data.facts} facts
      · ${escapeHtml(data.outline_strategy)}
      ${data.deduped ? " · <em>deduped existing</em>" : ""}`;
    toast(data.deduped ? "Already stored (identical content)" : "Memory created");
    $("#old-memory").value = data.memory_id;
    loadMemories();
    loadHealth();
  } catch (err) {
    box.classList.add("error");
    box.textContent = err.message;
    toast(err.message, true);
  }
});

// Prefer stored memory over file when both set; clear the other for clarity
$("#new-memory")?.addEventListener("change", () => {
  if ($("#new-memory").value) {
    const fi = $("#file-compare");
    if (fi) {
      fi.value = "";
      $("#name-compare").textContent = "Using stored memory (file cleared)";
    }
  }
});
$("#file-compare")?.addEventListener("change", () => {
  if ($("#file-compare").files?.[0] && $("#new-memory")) {
    $("#new-memory").value = "";
  }
});
$("#file-old")?.addEventListener("change", () => {
  if ($("#file-old").files?.[0] && $("#old-memory")) {
    $("#old-memory").value = "";
  }
});
$("#old-memory")?.addEventListener("change", () => {
  if ($("#old-memory").value) {
    const fi = $("#file-old");
    if (fi) {
      fi.value = "";
      $("#name-old").textContent = "Using stored memory (file cleared)";
    }
  }
});

$("#form-compare").addEventListener("submit", async (e) => {
  e.preventDefault();
  const oldId = $("#old-memory")?.value || "";
  const newId = $("#new-memory")?.value || "";
  const oldFile = $("#file-old")?.files?.[0];
  const file = $("#file-compare")?.files?.[0];

  if (!oldId && !oldFile) return toast("Select previous PDF or old memory", true);
  if (!newId && !file) return toast("Select updated PDF or new memory", true);
  if (newId && oldId && newId === oldId) return toast("Old and new memory must be different", true);

  const fd = new FormData();
  if (oldFile) {
    fd.append("old_file", oldFile);
  } else {
    fd.append("old_memory_id", oldId);
  }
  if (newId) {
    fd.append("new_memory_id", newId);
  } else {
    fd.append("file", file);
  }
  fd.append("force", $("#force").checked ? "true" : "false");
  fd.append("save_new", "true");
  fd.append("visual", "true");
  fd.append("visual_context", "true");
  const title = $("#title-compare")?.value?.trim();
  if (title && !newId) fd.append("title", title);
  try {
    $("#report").innerHTML = '<p class="hint">Comparing — building change list, outline, and page views…</p>';
    const report = await api("/api/compare", { method: "POST", body: fd });
    renderReport(report);
    toast("Compare complete — pick a view mode above");
    loadMemories();
    loadHealth();
  } catch (err) {
    $("#report").innerHTML = `<p class="hint" style="color:var(--high)">${escapeHtml(err.message)}</p>`;
    toast(err.message, true);
  }
});

$("#btn-demo").addEventListener("click", async () => {
  try {
    toast("Running demo…");
    $("#report").innerHTML = '<p class="hint">Running built-in policy v1→v2 demo…</p>';
    const data = await api("/api/demo", { method: "POST" });
    renderReport(data.report, data);
    toast("Demo complete");
    loadMemories();
    loadHealth();
    if (data.old_memory_id) $("#old-memory").value = data.old_memory_id;
  } catch (err) {
    toast(err.message, true);
  }
});

$("#btn-refresh").addEventListener("click", () => {
  loadMemories();
  loadHealth();
});

wireDrop("#drop-ingest", "#file-ingest", "#name-ingest");
wireDrop("#drop-compare", "#file-compare", "#name-compare");
wireDrop("#drop-old", "#file-old", "#name-old");
loadHealth();
loadMemories();

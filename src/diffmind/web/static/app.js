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

function renderReport(report, meta = {}) {
  const el = $("#report");
  if (!report) {
    el.className = "report empty";
    el.innerHTML = '<p class="hint">No report.</p>';
    return;
  }
  el.className = "report";
  const changes = report.changes || [];
  const n = changes.length;
  const high = changes.filter((c) => ["high", "critical"].includes((c.impact || "").toLowerCase())).length;

  let html = `
    <div class="exec">
      <div class="exec-top">
        <strong>Side-by-side differences</strong>
        <span class="pill ok">${n} change${n === 1 ? "" : "s"}${high ? ` · ${high} high-impact` : ""}</span>
      </div>
      <div class="exec-sum">${escapeHtml(report.executive_summary || "")}</div>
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

  if (!changes.length) {
    html += `<p class="hint">No differences detected.</p>`;
    el.innerHTML = html;
    return;
  }

  // Sticky dual headers: OLD | NEW always left-right
  html += `
    <div class="sbs-shell">
      <div class="sbs-header">
        <div class="sbs-h before">Before (old)</div>
        <div class="sbs-h after">After (new)</div>
      </div>
      <div class="sbs-list">
  `;

  changes.forEach((c, i) => {
    const { kind, before, after } = sideCells(c);
    html += `
      <article class="sbs-card kind-${kind}">
        <div class="sbs-meta">
          <span class="mono">#${i + 1}</span>
          <span class="impact ${impactClass(c.impact)}">${escapeHtml(c.impact || "—")}</span>
          <code class="type-tag">${escapeHtml(c.change_class || "")}</code>
          <span class="sbs-title">${escapeHtml(c.title || "")}</span>
        </div>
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
      </article>
    `;
  });

  html += `</div></div>`;

  // Visual page images (highlighted calendars)
  const visual = report.visual;
  if (visual) {
    html += renderVisual(visual);
  }

  el.innerHTML = html;
}

function sceneArrow(kind) {
  if (kind === "added") return { symbol: "⟶", text: "inserts into previous at arrow band" };
  if (kind === "removed") return { symbol: "⟵", text: "was here on previous; gap on updated" };
  return { symbol: "⟷", text: "same slot, text changed" };
}

function renderVisual(visual) {
  if (visual.error && !visual.pages?.length && !visual.scenes?.length) {
    return `<div class="visual-block"><h3>Visual diff</h3><p class="hint" style="color:var(--med)">${escapeHtml(visual.error)}</p></div>`;
  }
  const stats = visual.stats || {};
  const legend = `
    <div class="diff-legend visual-legend">
      <span class="lg removed">removed hearing</span>
      <span class="lg added">added hearing</span>
      <span class="lg changed">changed hearing</span>
      <span class="lg context">nearby hearings (where it fits)</span>
    </div>`;
  let html = `
    <div class="visual-block">
      <div class="exec-top" style="margin-bottom:0.5rem">
        <h3 style="margin:0">Where calendar entries moved</h3>
        <span class="pill ok">${escapeHtml(visual.summary || "Visual diff")}</span>
      </div>
      <p class="hint">
        Each card is one hearing change. Left = previous calendar, right = updated.
        Green/red <strong>bands with arrows</strong> show where a new hearing inserts or an old one was removed.
      </p>
      ${legend}
      <div class="visual-stats mono">
        removed=${stats.removed ?? 0}
        · added=${stats.added ?? 0}
        · changed=${stats.changed ?? 0}
        · unchanged=${stats.unchanged ?? 0}
      </div>
  `;

  // Prefer scene pairs (always try to show both sides)
  let scenes = visual.scenes || [];
  if (!scenes.length && visual.pages?.length) {
    // fallback: group pages by scene_id from page objects
    const byScene = new Map();
    for (const p of visual.pages) {
      const sid = p.scene_id || `p${p.page}`;
      if (!byScene.has(sid)) {
        byScene.set(sid, {
          scene_id: sid,
          kind: p.scene_kind || "changed",
          callout: p.callout || "",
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

  if (!scenes.length) {
    html += `<p class="hint">No entry-level visual changes detected.</p></div>`;
    return html;
  }

  for (const sc of scenes) {
    const kind = sc.kind || "changed";
    const arrow = sceneArrow(kind);
    const pages =
      sc.old_page || sc.new_page
        ? `p.${sc.old_page ?? "—"} → p.${sc.new_page ?? "—"}`
        : "";
    html += `
      <article class="visual-scene kind-${escapeHtml(kind)}">
        <div class="visual-scene-head">
          <span class="impact ${kind === "removed" ? "high" : kind === "added" ? "high" : "medium"}">${escapeHtml(kind)}</span>
          <strong>${escapeHtml(sc.callout || sc.label || kind)}</strong>
          <span class="mono dim">${escapeHtml(pages)}</span>
        </div>
        <div class="visual-scene-pair">
          <div class="visual-pane visual-pane-old">
            <div class="visual-pane-label prev">Previous calendar</div>
            ${
              sc.old_url
                ? `<a href="${sc.old_url}" target="_blank" rel="noopener"><img src="${sc.old_url}" alt="Previous: ${escapeHtml(sc.label || "")}" loading="lazy" /></a>`
                : `<p class="hint">No anchor on previous calendar</p>`
            }
          </div>
          <div class="visual-bridge" title="${escapeHtml(arrow.text)}">
            <div class="bridge-arrow">${arrow.symbol}</div>
            <div class="bridge-text">${escapeHtml(arrow.text)}</div>
          </div>
          <div class="visual-pane visual-pane-new">
            <div class="visual-pane-label next">Updated calendar</div>
            ${
              sc.new_url
                ? `<a href="${sc.new_url}" target="_blank" rel="noopener"><img src="${sc.new_url}" alt="Updated: ${escapeHtml(sc.label || "")}" loading="lazy" /></a>`
                : `<p class="hint">No anchor on updated calendar</p>`
            }
          </div>
        </div>
      </article>`;
  }
  html += `</div>`;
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

$("#form-compare").addEventListener("submit", async (e) => {
  e.preventDefault();
  const oldId = $("#old-memory").value;
  const newId = $("#new-memory")?.value || "";
  const file = $("#file-compare").files?.[0];
  if (!oldId) return toast("Select an old memory", true);
  if (!newId && !file) return toast("Select a new memory or upload a PDF", true);
  if (newId && newId === oldId) return toast("Old and new memory must be different", true);

  const fd = new FormData();
  fd.append("old_memory_id", oldId);
  if (newId) {
    fd.append("new_memory_id", newId);
  } else {
    fd.append("file", file);
  }
  fd.append("force", $("#force").checked ? "true" : "false");
  fd.append("save_new", newId ? "false" : "true");
  fd.append("visual", "true");
  fd.append("visual_context", "true");
  const title = $("#title-compare")?.value?.trim();
  if (title && !newId) fd.append("title", title);
  try {
    $("#report").innerHTML = '<p class="hint">Comparing (text + visual highlights)…</p>';
    const report = await api("/api/compare", { method: "POST", body: fd });
    renderReport(report);
    toast("Compare complete");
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
loadHealth();
loadMemories();

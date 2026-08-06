"use strict";

/* TimeTracker dashboard.
 *
 * The visual layer. Everything it shows is the AI/heuristic estimate with the
 * user's overlay replayed on top; every edit it makes is appended as an op via
 * the API, never written into the estimate itself. So "Re-resolve" is always
 * safe to press.
 */

/* The day runs left to right. An hour is never allowed to get narrower than
 * this, so a long day scrolls horizontally rather than compressing into
 * unreadable slivers. */
const MIN_HOUR_PX = 62;
const TRACK_H = 132;

const state = {
  view: "day",
  day: null,          // "YYYY-MM-DD"
  config: null,
  dayData: null,
  weekData: null,
  colorBy: "category",
  editing: null,      // block being edited
  creating: false,    // same panel, adding a block instead
};

const $ = (id) => document.getElementById(id);

/* ---------------------------------------------------------------- utils */

const pad = (n) => String(n).padStart(2, "0");
const isoDay = (d) => `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;

function fmtHours(h) {
  if (!h) return "0.0h";
  return `${h.toFixed(1)}h`;
}

/** Hours+minutes, which reads better than decimals for short blocks. */
function fmtDuration(hours) {
  const total = Math.round(hours * 60);
  const h = Math.floor(total / 60), m = total % 60;
  if (h && m) return `${h}h ${m}m`;
  if (h) return `${h}h`;
  return `${m}m`;
}

/** Local wall-clock time from an ISO string carrying an offset. */
function clock(iso) {
  const d = new Date(iso);
  return `${pad(d.getHours())}:${pad(d.getMinutes())}`;
}

function minutesInto(iso) {
  const d = new Date(iso);
  return d.getHours() * 60 + d.getMinutes() + d.getSeconds() / 60;
}

function timeToMinutes(hhmm) {
  const [h, m] = hhmm.split(":").map(Number);
  return h * 60 + m;
}

/** Build an ISO timestamp for `day` at wall-clock hh:mm, in local offset. */
function isoAt(day, hhmm) {
  const [y, mo, d] = day.split("-").map(Number);
  const [h, mi] = hhmm.split(":").map(Number);
  const dt = new Date(y, mo - 1, d, h, mi, 0);
  const off = -dt.getTimezoneOffset();
  const sign = off >= 0 ? "+" : "-";
  const abs = Math.abs(off);
  return `${isoDay(dt)}T${pad(h)}:${pad(mi)}:00${sign}${pad(Math.floor(abs / 60))}:${pad(abs % 60)}`;
}

const catOf = (id) => state.config.categories.find((c) => c.id === id)
  || { id, label: id, color: "#94a3b8", billable: false };
const projOf = (id) => state.config.projects.find((p) => p.id === id)
  || { id, label: id, color: "#94a3b8", client: "" };

const blockColor = (b) =>
  state.colorBy === "project" ? projOf(b.project).color : catOf(b.category).color;

async function api(path, opts) {
  const res = await fetch(path, opts);
  const body = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(body.error || `${res.status} ${res.statusText}`);
  return body;
}

async function postOp(op) {
  try {
    state.dayData = await api(`/api/day/${state.day}/op`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(op),
    });
    renderDay();
  } catch (err) {
    alert(`Could not apply that edit:\n\n${err.message}`);
  }
}

/* ------------------------------------------------------------- rendering */

function renderBanner() {
  const el = $("banner");
  const d = state.dayData;
  if (!d || state.view !== "day") { el.hidden = true; return; }

  // One line per item. These are things to check before billing, so they are
  // listed and countable rather than run together into a paragraph.
  const msgs = [];
  if (d.backfill) msgs.push("Backfilled — no ActivityWatch data; blocks inferred from calendar and mail.");
  (d.warnings || []).forEach((w) => msgs.push(w));

  const notes = [];
  if (d.overlay && d.overlay.op_count) {
    notes.push(`${d.overlay.op_count} manual edit${d.overlay.op_count === 1 ? "" : "s"} applied`);
  }

  if (!msgs.length && !notes.length) { el.hidden = true; return; }
  el.hidden = false;
  el.className = "banner " + (msgs.length ? "warn" : "info");
  el.innerHTML =
    (msgs.length
      ? `<b class="banner-count">${msgs.length} to check</b>
         <ul>${msgs.map((m) => `<li>${escapeHtml(m)}</li>`).join("")}</ul>` : "") +
    (notes.length ? `<ul class="banner-notes">${notes.map((n) =>
      `<li>${escapeHtml(n)}</li>`).join("")}</ul>` : "");
}

function renderDay() {
  const d = state.dayData;
  const tl = $("timeline");
  tl.innerHTML = "";
  tl.style.minWidth = "";

  const dateObj = new Date(state.day + "T12:00:00");
  $("dayTitle").textContent = dateObj.toLocaleDateString(undefined, {
    weekday: "long", month: "long", day: "numeric", year: "numeric",
  });

  if (!d || !d.resolved) {
    $("dayEmpty").hidden = false;
    $("dayEmpty").textContent = d ? d.message : "Nothing here yet.";
    renderTotals(null);
    renderSources([]);
    renderBanner();
    return;
  }

  $("dayEmpty").hidden = d.blocks.length > 0;
  if (!d.blocks.length) $("dayEmpty").textContent = "No blocks for this day.";

  // Horizontal extent: the working day, widened to cover anything outside it.
  const cfg = state.config;
  const workLo = timeToMinutes(cfg.work_day_start);
  const workHi = timeToMinutes(cfg.work_day_end);
  let lo = workLo, hi = workHi;
  d.blocks.forEach((b) => {
    lo = Math.min(lo, minutesInto(b.start));
    hi = Math.max(hi, minutesInto(b.end));
  });
  lo = Math.floor(lo / 60) * 60;
  hi = Math.ceil(hi / 60) * 60;
  const span = Math.max(60, hi - lo);

  // Percentage positioning, with a min-width on the track: the day stretches to
  // fill a wide window and scrolls on a narrow one, with no relayout maths.
  const pct = (mins) => ((mins - lo) / span) * 100;
  tl.style.minWidth = `${Math.round((span / 60) * MIN_HOUR_PX)}px`;

  const axis = document.createElement("div");
  axis.className = "tl-axis";
  const track = document.createElement("div");
  track.className = "tl-track";
  track.style.height = `${TRACK_H}px`;

  // Shade outside the configured working day, so a 22:00 block reads as
  // unusual at a glance rather than only via its badge.
  [[lo, Math.min(workLo, hi)], [Math.max(workHi, lo), hi]].forEach(([a, b]) => {
    if (b <= a) return;
    const shade = document.createElement("div");
    shade.className = "tl-offhours";
    shade.style.left = `${pct(a)}%`;
    shade.style.width = `${pct(b) - pct(a)}%`;
    track.appendChild(shade);
  });

  for (let m = lo; m <= hi; m += 60) {
    const x = pct(m);

    const grid = document.createElement("div");
    grid.className = "tl-grid" + (m === workLo || m === workHi ? " workedge" : "");
    grid.style.left = `${x}%`;
    track.appendChild(grid);

    const tick = document.createElement("div");
    tick.className = "tl-tick";
    if (m === lo) tick.classList.add("at-start");
    if (m === hi) tick.classList.add("at-end");
    tick.style.left = `${x}%`;
    tick.innerHTML = `<span>${pad(Math.floor(m / 60) % 24)}:00</span>`;
    axis.appendChild(tick);
  }

  const lowThreshold = cfg.tunables.low_confidence_below ?? 0.45;
  const placed = [];

  d.blocks.forEach((b) => {
    const left = pct(minutesInto(b.start));
    const width = Math.max(0.4, pct(minutesInto(b.end)) - left);

    const el = document.createElement("div");
    el.className = "tl-block";
    if (b.confidence < lowThreshold) el.classList.add("low-conf");
    if (b.origin === "manual") el.classList.add("is-edited");
    el.style.left = `${left}%`;
    el.style.width = `${width}%`;
    el.style.background = blockColor(b);

    const badges = [];
    if (b.flags.includes("stub")) badges.push('<span class="badge">STUB</span>');
    if (b.origin === "manual") badges.push('<span class="badge">EDITED</span>');
    if (b.flags.includes("backfill")) badges.push('<span class="badge">EST</span>');
    if (b.flags.includes("off_hours")) badges.push('<span class="badge">OFF-HRS</span>');

    el.innerHTML =
      `<div class="b-title">${escapeHtml(b.title || catOf(b.category).label)}${badges.join("")}</div>` +
      `<div class="b-time">${clock(b.start)}–${clock(b.end)}</div>` +
      `<div class="b-meta">${fmtDuration(b.hours)} · ${Math.round(b.confidence * 100)}%</div>`;

    el.addEventListener("mouseenter", (e) => showTooltip(e, b));
    el.addEventListener("mousemove", moveTooltip);
    el.addEventListener("mouseleave", hideTooltip);
    el.addEventListener("click", () => openEditor(b));

    track.appendChild(el);
    placed.push(el);
  });

  // "Now", when looking at today — the one thing a horizontal day makes obvious
  // that a vertical one did not.
  const now = new Date();
  if (state.day === isoDay(now)) {
    const mins = now.getHours() * 60 + now.getMinutes();
    if (mins >= lo && mins <= hi) {
      const marker = document.createElement("div");
      marker.className = "tl-now";
      marker.style.left = `${pct(mins)}%`;
      marker.title = `now — ${pad(now.getHours())}:${pad(now.getMinutes())}`;
      track.appendChild(marker);
    }
  }

  tl.appendChild(axis);
  tl.appendChild(track);

  // A 12-minute block is a few pixels wide however the day is scaled, so text
  // is dropped by measured width rather than guessed at from duration.
  requestAnimationFrame(() => placed.forEach((el) => {
    const w = el.offsetWidth;
    el.classList.toggle("is-narrow", w < 112);
    el.classList.toggle("is-tiny", w < 38);
  }));

  renderTotals(d.totals, d.edited_hours);
  renderSources(d.sources || []);
  renderBanner();
}

function renderTotals(totals, editedHours) {
  const t = totals || { hours: 0, billable_hours: 0, unassigned_hours: 0, low_confidence_hours: 0, by_project: {}, by_category: {} };
  $("statHours").textContent = (t.hours || 0).toFixed(1);
  $("statBillable").textContent = fmtHours(t.billable_hours);
  $("statUnassigned").textContent = fmtHours(t.unassigned_hours);
  $("statLowConf").textContent = fmtHours(t.low_confidence_hours);
  $("statEdited").textContent = fmtHours(editedHours || 0);

  renderBreakdown($("dayByProject"), t.by_project, projOf, t.hours);
  renderBreakdown($("dayByCategory"), t.by_category, catOf, t.hours);
}

function renderBreakdown(el, data, lookup, total) {
  el.innerHTML = "";
  const entries = Object.entries(data || {}).sort((a, b) => b[1] - a[1]);
  if (!entries.length) {
    el.innerHTML = '<p class="subtle" style="margin:0">Nothing yet.</p>';
    return;
  }
  entries.forEach(([id, hours]) => {
    const meta = lookup(id);
    const pct = total ? (hours / total) * 100 : 0;
    const row = document.createElement("div");
    row.className = "row";
    row.innerHTML =
      `<div class="row-head">
         <span class="name">
           <span class="dot" style="background:${meta.color}"></span>
           <em>${escapeHtml(meta.label)}</em>
         </span>
         <b>${fmtHours(hours)}</b>
       </div>
       <div class="bar"><i style="width:${pct.toFixed(1)}%;background:${meta.color}"></i></div>`;
    el.appendChild(row);
  });
}

function renderSources(sources) {
  const el = $("daySources");
  el.innerHTML = "";
  if (!sources.length) {
    el.innerHTML = '<p class="subtle" style="margin:0">No source data.</p>';
    return;
  }
  sources.forEach((s) => {
    let pill = "off", label = "n/a";
    if (s.available && s.mode === "stub") { pill = "stub"; label = "stub"; }
    else if (s.available) { pill = "ok"; label = "ok"; }

    // A healthy source says everything it needs to with a span count; the
    // adapter's prose is only worth the room when it explains a problem.
    const note = !s.available ? s.reason
      : s.mode === "stub" ? (s.detail || "synthetic data — do not bill")
      : `${s.span_count} span${s.span_count === 1 ? "" : "s"}`;
    const row = document.createElement("div");
    row.className = "src";
    row.innerHTML =
      `<span class="pill ${pill}">${label}</span>
       <span class="txt"><b>${escapeHtml(s.name)}</b> — ${escapeHtml(note || "")}</span>`;
    el.appendChild(row);
  });
}

/* -------------------------------------------------------------- tooltip */

function showTooltip(evt, block) {
  const tip = $("tooltip");
  const prov = block.provenance || [];

  const rows = prov.map((p) => {
    const bits = [];
    if (p.duration_s) bits.push(fmtDuration(p.duration_s / 3600));
    if (p.event_count) bits.push(`${p.event_count} event${p.event_count === 1 ? "" : "s"}`);
    bits.push(`weight ${p.weight.toFixed(2)}`);
    return `<div class="prov">
        <span class="p-src">${escapeHtml(p.source)}<br><span style="font-weight:400;opacity:.7">${escapeHtml(p.kind)}</span></span>
        <span class="p-detail">${escapeHtml(p.detail)}<small>${bits.join(" · ")}</small></span>
      </div>`;
  }).join("");

  const flags = block.flags.length
    ? `<div class="t-note">flags: ${block.flags.join(", ")}</div>` : "";
  const notes = block.notes
    ? `<div class="t-note">“${escapeHtml(block.notes)}”</div>` : "";

  tip.innerHTML =
    `<div class="t-head">${escapeHtml(block.title || catOf(block.category).label)}</div>
     <div class="t-sub">${clock(block.start)}–${clock(block.end)} · ${fmtDuration(block.hours)} ·
       ${Math.round(block.confidence * 100)}% confidence · ${escapeHtml(block.origin)}</div>
     <div class="t-label">Where this came from</div>
     ${rows || '<div class="prov"><span class="p-detail">No provenance recorded.</span></div>'}
     ${notes}${flags}`;

  tip.hidden = false;
  moveTooltip(evt);
}

function moveTooltip(evt) {
  const tip = $("tooltip");
  if (tip.hidden) return;
  const pad = 14;
  const r = tip.getBoundingClientRect();
  let x = evt.clientX + pad;
  let y = evt.clientY + pad;
  if (x + r.width > window.innerWidth - 8) x = evt.clientX - r.width - pad;
  if (y + r.height > window.innerHeight - 8) y = window.innerHeight - r.height - 8;
  tip.style.left = `${Math.max(8, x)}px`;
  tip.style.top = `${Math.max(8, y)}px`;
}

const hideTooltip = () => { $("tooltip").hidden = true; };

/* --------------------------------------------------------------- editor */

/* The panel does double duty: adding a block is the same four fields as
 * editing one, so create mode is the edit panel with the parts that need an
 * existing block (split, delete, provenance) taken away. */
function openCreator() {
  state.editing = null;
  state.creating = true;
  hideTooltip();

  // Start where the day left off, which is usually where the missing time is.
  const blocks = (state.dayData && state.dayData.blocks) || [];
  const last = blocks[blocks.length - 1];
  const startMin = last ? Math.min(minutesInto(last.end), 23 * 60) : 9 * 60;
  const hhmm = (m) => `${pad(Math.floor(m / 60))}:${pad(Math.round(m) % 60)}`;

  $("editTitle").textContent = "Add block";
  $("editStart").value = hhmm(startMin);
  $("editEnd").value = hhmm(Math.min(startMin + 60, 23 * 60 + 59));
  $("editNotes").value = "";
  fillSelect($("editCategory"), state.config.categories, "cad");
  fillSelect($("editProject"), state.config.projects, "unassigned");

  $("editSplitRow").hidden = true;
  $("editDelete").hidden = true;
  $("editProvenance").innerHTML = "";
  $("editSave").textContent = "Add block";

  $("editor").hidden = false;
  $("scrim").hidden = false;
  $("editStart").focus();
}

function openEditor(block) {
  state.editing = block;
  state.creating = false;
  hideTooltip();

  $("editSplitRow").hidden = false;
  $("editDelete").hidden = false;
  $("editSave").textContent = "Save changes";
  $("editTitle").textContent = block.title || "Edit block";
  $("editStart").value = clock(block.start);
  $("editEnd").value = clock(block.end);
  $("editNotes").value = block.notes || "";
  $("editSplitAt").value = clock(block.start);
  fillSelect($("editCategory"), state.config.categories, block.category);
  fillSelect($("editProject"), state.config.projects, block.project);

  $("editProvenance").innerHTML =
    '<div class="t-label">Where this came from</div>' +
    (block.provenance || []).map((p) =>
      `<div class="prov">
         <span class="p-src">${escapeHtml(p.source)}</span>
         <span class="p-detail">${escapeHtml(p.detail)}<small>${p.duration_s ? fmtDuration(p.duration_s / 3600) + " · " : ""}weight ${p.weight.toFixed(2)}</small></span>
       </div>`).join("");

  $("editor").hidden = false;
  $("scrim").hidden = false;
}

function closeEditor() {
  state.editing = null;
  state.creating = false;
  $("editor").hidden = true;
  $("scrim").hidden = true;
}

async function saveEditor() {
  const newCat = $("editCategory").value;
  const newProj = $("editProject").value;
  const newNotes = $("editNotes").value;
  const newStart = $("editStart").value;
  const newEnd = $("editEnd").value;

  if (timeToMinutes(newEnd) <= timeToMinutes(newStart)) {
    alert("End time must be after start time.");
    return;
  }

  if (state.creating) {
    closeEditor();
    await postOp({
      op: "create",
      start: isoAt(state.day, newStart), end: isoAt(state.day, newEnd),
      category: newCat, project: newProj,
      notes: newNotes,
      reason: "added by hand in the dashboard",
    });
    return;
  }

  const b = state.editing;
  if (!b) return;

  const ops = [];
  if (newCat !== b.category) ops.push({ op: "set_category", block_id: b.id, category: newCat });
  if (newProj !== b.project) ops.push({ op: "set_project", block_id: b.id, project: newProj });
  if (newNotes !== (b.notes || "")) ops.push({ op: "set_notes", block_id: b.id, notes: newNotes });
  if (newStart !== clock(b.start) || newEnd !== clock(b.end)) {
    if (timeToMinutes(newEnd) <= timeToMinutes(newStart)) {
      alert("End time must be after start time.");
      return;
    }
    ops.push({
      op: "set_times", block_id: b.id,
      start: isoAt(state.day, newStart), end: isoAt(state.day, newEnd),
    });
  }

  closeEditor();
  for (const op of ops) await postOp(op);
}

function fillSelect(sel, items, value) {
  sel.innerHTML = items.map((i) =>
    `<option value="${i.id}"${i.id === value ? " selected" : ""}>${escapeHtml(i.label)}</option>`
  ).join("");
}

/* ----------------------------------------------------------------- week */

async function loadWeek() {
  state.weekData = await api(`/api/week/${state.day}`);
  renderWeek();
}

function renderWeek() {
  const w = state.weekData;
  if (!w) return;

  $("weekTitle").textContent = `Week of ${new Date(w.start + "T12:00:00")
    .toLocaleDateString(undefined, { month: "long", day: "numeric" })}`;
  $("weekSummary").textContent =
    `${fmtHours(w.totals.hours)} tracked · ${fmtHours(w.totals.billable_hours)} billable · ` +
    `${fmtHours(w.daily_average)} average across ${w.resolved_day_count} resolved day(s)` +
    (w.unresolved_days.length ? ` · ${w.unresolved_days.length} day(s) not yet resolved` : "");

  // Stacked bars, segmented by project.
  const bars = $("weekBars");
  bars.innerHTML = "";
  const peak = Math.max(8, ...w.days.map((d) => d.hours));
  const today = isoDay(new Date());

  w.days.forEach((d) => {
    const wrap = document.createElement("div");
    wrap.className = "weekbar" + (d.day === today ? " is-today" : "");
    const barH = Math.round((d.hours / peak) * 150);

    const segs = Object.entries(d.by_project || {})
      .sort((a, b) => b[1] - a[1])
      .map(([pid, h]) => {
        const share = d.hours ? (h / d.hours) * barH : 0;
        return `<i style="height:${share}px;background:${projOf(pid).color}" title="${escapeHtml(projOf(pid).label)}: ${fmtHours(h)}"></i>`;
      }).join("");

    wrap.innerHTML =
      `<div class="stack" style="height:${Math.max(barH, 3)}px" data-day="${d.day}">${segs}</div>
       <div class="lab"><b>${d.hours ? d.hours.toFixed(1) : "–"}</b>${d.weekday || ""}${d.backfill ? "<br><span style='font-size:9px'>est</span>" : ""}</div>`;

    wrap.querySelector(".stack").addEventListener("click", () => {
      state.day = d.day;
      $("datePicker").value = d.day;
      switchView("day");
      loadDay();
    });
    bars.appendChild(wrap);
  });

  renderBreakdown($("weekByProject"), w.totals.by_project, projOf, w.totals.hours);
  renderBreakdown($("weekByCategory"), w.totals.by_category, catOf, w.totals.hours);
  renderMatrix(w.matrix);
}

function renderMatrix(matrix) {
  const table = $("weekMatrix");
  const projects = Object.keys(matrix || {});
  if (!projects.length) {
    table.innerHTML = '<tbody><tr><td class="zero">No data in this range.</td></tr></tbody>';
    return;
  }
  const cats = [...new Set(projects.flatMap((p) => Object.keys(matrix[p])))]
    .sort((a, b) => catOf(a).label.localeCompare(catOf(b).label));

  const head = `<thead><tr><th>Project</th>${cats.map((c) =>
    `<th>${escapeHtml(catOf(c).label)}</th>`).join("")}<th>Total</th></tr></thead>`;

  const rows = projects.map((p) => {
    const total = cats.reduce((s, c) => s + (matrix[p][c] || 0), 0);
    return `<tr>
      <td><span class="dot" style="display:inline-block;background:${projOf(p).color};margin-right:6px"></span>${escapeHtml(projOf(p).label)}</td>
      ${cats.map((c) => {
        const v = matrix[p][c] || 0;
        return `<td class="${v ? "" : "zero"}">${v ? v.toFixed(1) : "–"}</td>`;
      }).join("")}
      <td><b>${total.toFixed(1)}</b></td></tr>`;
  }).sort().join("");

  const foot = `<tfoot><tr><td>Total</td>${cats.map((c) => {
    const v = projects.reduce((s, p) => s + (matrix[p][c] || 0), 0);
    return `<td>${v.toFixed(1)}</td>`;
  }).join("")}<td>${projects.reduce((s, p) =>
    s + cats.reduce((t, c) => t + (matrix[p][c] || 0), 0), 0).toFixed(1)}</td></tr></tfoot>`;

  table.innerHTML = head + `<tbody>${rows}</tbody>` + foot;
}

/* ------------------------------------------------------------- projects */

async function loadProjects() {
  const start = $("projFrom").value, end = $("projTo").value;
  const data = await api(`/api/range?start=${start}&end=${end}`);
  $("projectsRange").textContent =
    `${start} to ${end} · ${fmtHours(data.totals.hours)} tracked · ${fmtHours(data.totals.billable_hours)} billable`;

  const wrap = $("projectCards");
  wrap.innerHTML = "";
  const entries = Object.entries(data.totals.by_project).sort((a, b) => b[1] - a[1]);

  if (!entries.length) {
    wrap.innerHTML = '<p class="empty">No resolved days in this range.</p>';
    $("projectDetail").hidden = true;
    return;
  }

  entries.forEach(([pid, hours]) => {
    const p = projOf(pid);
    const billable = Object.entries(data.matrix[pid] || {})
      .filter(([c]) => catOf(c).billable)
      .reduce((s, [, h]) => s + h, 0);

    const card = document.createElement("div");
    card.className = "pcard";
    card.style.borderTopColor = p.color;
    card.innerHTML =
      `<div class="ptitle">${escapeHtml(p.label)}</div>
       <div class="pclient">${escapeHtml(p.client || "—")}</div>
       <div class="phours">${hours.toFixed(1)}<span style="font-size:13px;font-weight:500">h</span></div>
       <div class="pbill">${billable.toFixed(1)}h billable</div>`;
    card.addEventListener("click", () => loadProjectDetail(pid, start, end));
    wrap.appendChild(card);
  });
}

async function loadProjectDetail(pid, start, end) {
  const d = await api(`/api/project/${pid}?start=${start}&end=${end}`);
  const el = $("projectDetail");
  el.hidden = false;

  const byDay = Object.entries(d.by_day);
  const peak = Math.max(1, ...byDay.map(([, h]) => h));

  el.innerHTML =
    `<h3>${escapeHtml(d.project.label)} — ${fmtHours(d.hours)} (${fmtHours(d.billable_hours)} billable)</h3>
     <div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(240px,1fr));gap:18px;margin-top:12px">
       <div><div class="t-label" style="margin-bottom:8px">By category</div><div id="pdCat" class="breakdown"></div></div>
       <div><div class="t-label" style="margin-bottom:8px">By day</div>
         <div style="display:flex;align-items:flex-end;gap:5px;height:110px">
           ${byDay.map(([day, h]) =>
             `<div style="flex:1;display:flex;flex-direction:column;align-items:center;gap:4px" title="${day}: ${fmtHours(h)}">
                <div style="width:100%;height:${Math.round((h / peak) * 84)}px;background:${d.project.color};border-radius:4px 4px 2px 2px"></div>
                <small style="font-size:9px;color:var(--ink-3)">${day.slice(8)}</small>
              </div>`).join("")}
         </div>
       </div>
     </div>`;

  renderBreakdown($("pdCat"), d.by_category, catOf, d.hours);
  el.scrollIntoView({ behavior: "smooth", block: "nearest" });
}

/* ------------------------------------------------------------ navigation */

function switchView(view) {
  state.view = view;
  document.querySelectorAll(".tab").forEach((t) =>
    t.classList.toggle("is-active", t.dataset.view === view));
  document.querySelectorAll(".view").forEach((v) =>
    v.classList.toggle("is-active", v.id === `view-${view}`));
  renderBanner();

  if (view === "week") loadWeek();
  if (view === "projects") loadProjects();
}

async function loadDay() {
  try {
    state.dayData = await api(`/api/day/${state.day}`);
  } catch (err) {
    state.dayData = { resolved: false, message: err.message, blocks: [] };
  }
  renderDay();
}

function shiftDay(delta) {
  const d = new Date(state.day + "T12:00:00");
  d.setDate(d.getDate() + delta);
  state.day = isoDay(d);
  $("datePicker").value = state.day;
  if (state.view === "day") loadDay(); else loadWeek();
}

function escapeHtml(s) {
  return String(s ?? "").replace(/[&<>"']/g, (c) =>
    ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}

/* ----------------------------------------------------------------- boot */

async function boot() {
  state.config = await api("/api/config");

  const overview = await api("/api/overview");
  const today = isoDay(new Date());
  // Land on today when it has been resolved, otherwise the most recent day
  // that has -- an empty screen on first load teaches nothing.
  state.day = overview.resolved_days.includes(today)
    ? today : (overview.last || today);

  $("datePicker").value = state.day;
  $("projFrom").value = overview.first || state.day;
  $("projTo").value = overview.last || state.day;

  // nav
  $("tabs").addEventListener("click", (e) => {
    if (e.target.dataset.view) switchView(e.target.dataset.view);
  });
  $("prevDay").addEventListener("click", () => shiftDay(-1));
  $("nextDay").addEventListener("click", () => shiftDay(1));
  $("todayBtn").addEventListener("click", () => {
    state.day = isoDay(new Date());
    $("datePicker").value = state.day;
    state.view === "day" ? loadDay() : loadWeek();
  });
  $("datePicker").addEventListener("change", (e) => {
    state.day = e.target.value;
    state.view === "day" ? loadDay() : loadWeek();
  });
  $("colorBy").addEventListener("change", (e) => {
    state.colorBy = e.target.value;
    renderDay();
  });

  // day actions
  // Re-gathers evidence only. The dashboard cannot produce an estimate: that
  // requires reading the practice brief and judging ambiguous window titles,
  // which happens in the /day skill, not here.
  $("collectBtn").addEventListener("click", async () => {
    $("collectBtn").disabled = true;
    $("collectBtn").textContent = "Gathering…";
    try {
      state.dayData = await api(`/api/day/${state.day}/collect`, { method: "POST" });
      renderDay();
      const c = state.dayData.collected;
      if (c) alert(`${c.spans} spans gathered.\n\n${c.message}`);
    } catch (err) { alert(err.message); }
    $("collectBtn").disabled = false;
    $("collectBtn").textContent = "Refresh evidence";
  });

  $("undoBtn").addEventListener("click", async () => {
    try {
      state.dayData = await api(`/api/day/${state.day}/undo`, { method: "POST" });
      renderDay();
    } catch (err) { alert(err.message); }
  });

  $("resetBtn").addEventListener("click", async () => {
    if (!confirm("Discard every manual edit for this day? The AI estimate is kept.")) return;
    state.dayData = await api(`/api/day/${state.day}/overlay`, { method: "DELETE" });
    renderDay();
  });

  $("addBlockBtn").addEventListener("click", openCreator);

  // editor
  $("editClose").addEventListener("click", closeEditor);
  $("scrim").addEventListener("click", closeEditor);
  $("editSave").addEventListener("click", saveEditor);
  $("editDelete").addEventListener("click", () => {
    const b = state.editing;
    if (!b || !confirm("Delete this block?")) return;
    closeEditor();
    postOp({ op: "delete", block_id: b.id });
  });
  $("editSplit").addEventListener("click", () => {
    const b = state.editing;
    if (!b) return;
    const at = $("editSplitAt").value;
    const mins = timeToMinutes(at);
    if (mins <= minutesInto(b.start) || mins >= minutesInto(b.end)) {
      alert("Split point must fall inside the block.");
      return;
    }
    closeEditor();
    postOp({ op: "split", block_id: b.id, at: isoAt(state.day, at) });
  });

  $("projApply").addEventListener("click", loadProjects);

  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape") { closeEditor(); hideTooltip(); }
    if (e.target.tagName === "INPUT" || e.target.tagName === "TEXTAREA") return;
    if (e.key === "ArrowLeft") shiftDay(-1);
    if (e.key === "ArrowRight") shiftDay(1);
  });

  await loadDay();
}

boot().catch((err) => {
  document.body.innerHTML =
    `<p style="padding:40px;font-family:system-ui">Could not start: ${escapeHtml(err.message)}</p>`;
});

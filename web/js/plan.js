import { el, swap } from "./dom.js";
import { todayIso, addDays, weekStart, fmtDay } from "./dates.js";
import { loadToday, loadCal, loadSettings } from "./store.js";
import { quickPane } from "./quick.js";
import { loadSteps, stepInput } from "./steps.js";
import { dateField, onFormatChange } from "./datefmt.js";

const host = () => document.querySelector(".plan-host");
const nextMonday = () => addDays(weekStart(todayIso()), 7);
let files = [];          // {file, schedule, anchor_date}
let text = { schedule: "in_text", anchor_date: nextMonday(), per_day: 4, value: "", step: "" };
let planCfg = { capacity: 4, weekends: false };
let draft = null;        // preview response, edited in place
let autoView = "questions"; // "questions" | "preview" when draft.auto is true
let dragIdx = null;
let msg = "";
let busy = false;

function sel(id, label, opts, value, onchange) {
  const s = el("select", { id, onchange: (e) => onchange(e.target.value) },
    opts.map(([v, t]) => el("option", { value: v, selected: v === value }, t)));
  return el("div", { class: "fld" }, el("label", { for: id }, label), s);
}
function dateInput(id, label, value, onchange) {
  return el("div", { class: "fld" }, el("label", { for: id }, label),
    dateField({ id, value, label, onchange }));
}

function setFileSchedule(i, v) {
  if (v === "auto") {
    files.forEach((x) => { x.schedule = "auto"; });
    if (text.value.trim()) text.schedule = "auto";
  } else {
    const wasAuto = files[i].schedule === "auto";
    files[i].schedule = v;
    if (wasAuto) {
      files.forEach((x, idx) => { if (idx !== i && x.schedule === "auto") x.schedule = "week"; });
      if (text.schedule === "auto") text.schedule = "in_text";
    }
  }
  render();
}

function setTextSchedule(v) {
  if (v === "auto") {
    text.schedule = "auto";
    files.forEach((x) => { x.schedule = "auto"; });
  } else {
    const wasAuto = text.schedule === "auto";
    text.schedule = v;
    if (wasAuto) files.forEach((x) => { if (x.schedule === "auto") x.schedule = "week"; });
  }
  render();
}

function fileRow(f, i) {
  const needs = f.schedule === "week";
  return el("li", { class: "plan-file" },
    el("strong", {}, f.file.name),
    sel(`fs-${i}`, "Schedule", [["week", "Week starting"], ["in_text", "Dates inside the file"], ["auto", "Auto"]],
      f.schedule, (v) => setFileSchedule(i, v)),
    needs ? dateInput(`fd-${i}`, "Date", f.anchor_date, (v) => { f.anchor_date = v; }) : null,
    el("button", { type: "button", class: "set-btn", onclick: () => { files.splice(i, 1); render(); } }, "Remove"));
}

function inputs() {
  const anyAuto = files.some((f) => f.schedule === "auto") || (text.value.trim() && text.schedule === "auto");
  const pick = el("input", { id: "plan-files", type: "file", multiple: true, accept: ".md,.markdown,.txt",
    onchange: (e) => {
      const defSched = anyAuto ? "auto" : "week";
      for (const f of e.target.files) files.push({ file: f, schedule: defSched, anchor_date: nextMonday() });
      render();
    } });
  const ts = text.schedule;
  return el("div", { class: "plan-left" },
    el("h2", {}, "01 Upload plans"),
    el("div", { class: "fld" }, el("label", { for: "plan-files" }, ".md files (several at once)"), pick),
    files.length ? el("ul", { class: "plan-files" }, files.map(fileRow)) : null,
    el("p", { class: "plan-hint" }, "Tags: each ", el("code", {}, "## heading"), " tags the tasks under it. ",
      el("code", {}, "## Step 1: Domain (this week)"), " → Domain"),
    el("h2", {}, "02 Paste text"),
    el("div", { class: "fld" }, el("label", { for: "plan-text" }, "Plan text"),
      el("textarea", { id: "plan-text", rows: 6, oninput: (e) => { text.value = e.target.value; } }, text.value)),
    sel("ts", "Schedule", [["in_text", "Use dates in the text"], ["week", "Week starting"], ["day", "A single day"], ["auto", "Auto"]],
      ts, setTextSchedule),
    ts !== "in_text" && ts !== "auto" ? dateInput("td", "Date", text.anchor_date, (v) => { text.anchor_date = v; }) : null,
    ts !== "auto" ? el("div", { class: "fld" }, el("label", { for: "tpd" }, "Tasks per day"),
      el("input", { id: "tpd", type: "number", min: 1, max: 20, value: text.per_day, onchange: (e) => { text.per_day = +e.target.value || 4; } })) : null,
    el("div", { class: "fld" }, el("label", { for: "tstep" }, "Step (tag)"),
      stepInput({ id: "tstep", placeholder: "e.g. Domain" }, text.step, (v) => { text.step = v; })),
    el("p", { class: "plan-hint" }, "Tags: same rule as files. Lines with no ", el("code", {}, "## heading"),
      " get the Step above, or no tag."),
    el("button", { type: "button", class: "set-btn primary", disabled: busy, onclick: generate }, busy ? "Working…" : "Generate plan →"));
}

async function generate() {
  const fd = new FormData();
  for (const f of files) fd.append("files", f.file);
  fd.append("text", text.value);
  fd.append("meta", JSON.stringify({
    files: files.map((f) => ({ schedule: f.schedule, anchor_date: f.anchor_date })),
    text: { schedule: text.schedule, anchor_date: text.anchor_date, per_day: text.per_day },
    capacity: planCfg.capacity,
    weekends: planCfg.weekends,
  }));
  busy = true; msg = "Reading your plan…"; render();
  try {
    const r = await fetch("/api/ingest/preview", { method: "POST", body: fd });
    const j = await r.json();
    if (!r.ok) throw new Error(j.error || "Preview failed");
    for (const t of j.tasks) if (!t.step && j.sources[t.source]?.kind === "text") t.step = text.step;
    if (j.auto && j.plans) {
      for (const p of j.plans) {
        if (j.sources[p.source]?.kind === "text") {
          for (const t of (p.raw_tasks || [])) if (!t.step) t.step = text.step;
        }
      }
      autoView = "questions";
    }
    draft = j;
    msg = `${j.tasks.length} tasks ready to review.` + (j.ai.fallback ? " The AI was unavailable, so check the dates and priorities." : "");
  } catch (e) { msg = e.message; }
  busy = false; render();
}

async function reschedule(opts = {}) {
  if (!draft || !draft.auto) return;
  const o = draft.schedule_opts;
  const body = {
    plans: draft.plans,
    capacity: o.capacity,
    weekends: o.weekends,
    granularity: o.granularity,
    today: draft.today,
    rerank: !!opts.rerank,
    save_config: opts.save_config !== false,
  };
  busy = true; render();
  try {
    const r = await fetch("/api/ingest/reschedule", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
    const j = await r.json();
    if (!r.ok) throw new Error(j.error || "Reschedule failed");
    draft.tasks = j.tasks;
    draft.plans = j.plans;
    draft.schedule_opts = j.schedule_opts;
    planCfg = { capacity: j.schedule_opts.capacity, weekends: j.schedule_opts.weekends };
    msg = `${j.tasks.length} tasks scheduled.`;
  } catch (e) { msg = e.message; }
  busy = false; render();
}

function fmtRange(s, e) {
  if (!s) return "Not scheduled";
  return s === e ? fmtDay(s) : `${fmtDay(s)} – ${fmtDay(e)}`;
}

function planRankRow(p, i) {
  const move = (d) => {
    const j = i + d;
    if (j < 0 || j >= draft.plans.length) return;
    [draft.plans[i], draft.plans[j]] = [draft.plans[j], draft.plans[i]];
    reschedule({ save_config: false });
  };
  return el("li", {
    class: "plan-rank-item" + (p.include ? "" : " muted"),
    draggable: true,
    ondragstart: (ev) => { dragIdx = i; ev.dataTransfer.effectAllowed = "move"; },
    ondragover: (ev) => { ev.preventDefault(); ev.currentTarget.classList.add("drop-hover"); },
    ondragleave: (ev) => { ev.currentTarget.classList.remove("drop-hover"); },
    ondrop: (ev) => {
      ev.preventDefault();
      ev.currentTarget.classList.remove("drop-hover");
      if (dragIdx === null || dragIdx === i) return;
      const [moved] = draft.plans.splice(dragIdx, 1);
      draft.plans.splice(i, 0, moved);
      dragIdx = null;
      reschedule({ save_config: false });
    },
  },
    el("div", { class: "rank-main" },
      el("span", { class: "rank-num" }, p.include ? `#${p.rank || i + 1}` : "Off"),
      el("strong", {}, p.title || p.name),
      el("span", { class: `badge urg-badge urg-${p.urgency}` }, p.urgency),
      el("span", { class: "plan-meta" }, `est. ${p.total_days} d · ${fmtRange(p.date_start, p.date_end)}`),
      p.kind === "checklist-tracked-elsewhere"
        ? el("label", { class: "plan-inc" },
          el("input", { type: "checkbox", checked: !!p.include, onchange: (e) => { p.include = e.target.checked; reschedule({ save_config: false }); } }),
          " Include (tracked elsewhere)")
        : null),
    el("div", { class: "rank-btns" },
      el("button", { type: "button", class: "set-btn", disabled: i === 0 || busy, "aria-label": `Move ${p.title} up`, onclick: () => move(-1) }, "↑"),
      el("button", { type: "button", class: "set-btn", disabled: i === draft.plans.length - 1 || busy, "aria-label": `Move ${p.title} down`, onclick: () => move(1) }, "↓")),
    (p.warnings || []).length ? el("p", { class: "plan-warn", role: "alert" }, p.warnings.join(" ")) : null);
}

function lowConfidenceFields(cr) {
  const items = [];
  draft.plans.forEach((p, idx) => {
    if ((p.urgency_conf ?? 1) < cr) {
      items.push(sel(`q-urg-${idx}`, `${p.title}: urgency`,
        [["critical", "critical"], ["normal", "normal"], ["someday", "someday"]],
        p.urgency, (v) => { p.urgency = v; reschedule({ rerank: true, save_config: false }); }));
    }
    if ((p.kind_conf ?? 1) < cr) {
      items.push(sel(`q-kind-${idx}`, `${p.title}: kind`,
        [["do-it-myself", "do-it-myself"], ["instructions-for-an-agent", "instructions-for-an-agent"],
         ["checklist-tracked-elsewhere", "checklist-tracked-elsewhere"]],
        p.kind, (v) => {
          p.kind = v;
          p.include = v !== "checklist-tracked-elsewhere";
          reschedule({ save_config: false });
        }));
    }
    if ((p.deadline_conf ?? 1) < cr) {
      items.push(dateInput(`q-dl-${idx}`, `${p.title}: deadline`, p.deadline || "",
        (v) => { p.deadline = v || null; reschedule({ rerank: true, save_config: false }); }));
    }
    (p.steps || []).forEach((s, si) => {
      if ((s.effort_conf ?? 1) < cr) {
        items.push(sel(`q-eff-${idx}-${si}`, `${p.title} · ${s.heading}: effort (days)`,
          [["0.25", "0.25 d"], ["0.5", "0.5 d"], ["1", "1 d"], ["2", "2 d"], ["3", "3 d"]],
          String(s.effort), (v) => { s.effort = parseFloat(v); reschedule({ save_config: false }); }));
      }
    });
  });
  return items;
}

function questionsPanel() {
  const o = draft.schedule_opts;
  const low = lowConfidenceFields(o.confidence_review ?? 0.6);
  return el("div", { class: "plan-preview plan-questions" },
    el("h2", {}, "Auto schedule"),
    draft.ai.notes.length ? el("p", { class: "hint" }, draft.ai.notes.join(" ")) : null,
    el("h3", { class: "plan-sub" }, "Is this order right?"),
    el("p", { class: "plan-hint" }, "Drag plans or use ↑ / ↓ to change priority order."),
    el("ul", { class: "plan-rank-list" }, draft.plans.map(planRankRow)),
    el("div", { class: "plan-opts-grid" },
      el("div", { class: "fld" }, el("label", { for: "auto-cap" }, "Capacity (tasks per day)"),
        el("input", { id: "auto-cap", type: "number", min: 1, max: 20, value: o.capacity,
          onchange: (e) => { o.capacity = Math.max(1, Math.min(20, parseInt(e.target.value, 10) || 4)); reschedule({ save_config: true }); } })),
      el("div", { class: "fld" }, el("label", {},
        el("input", { id: "auto-wk", type: "checkbox", checked: !!o.weekends,
          onchange: (e) => { o.weekends = e.target.checked; reschedule({ save_config: true }); } }),
        " Include weekends")),
      sel("auto-gran", "Task granularity", [["per_item", "One task per item"], ["per_step", "One task per step"]],
        o.granularity, (v) => { o.granularity = v; reschedule({ save_config: false }); })),
    el("h3", { class: "plan-sub" }, "Questions to double-check"),
    low.length ? el("div", { class: "plan-low-qs" }, ...low)
      : el("p", { class: "plan-hint" }, "All AI estimates are high-confidence."),
    el("div", { class: "set-actions" },
      el("button", { type: "button", class: "set-btn primary", disabled: busy, onclick: () => { autoView = "preview"; render(); } }, "Preview tasks →"),
      el("button", { type: "button", class: "set-btn", disabled: busy, onclick: () => { autoView = "preview"; render(); } }, "Skip"),
      el("button", { type: "button", class: "set-btn", onclick: () => { draft = null; msg = ""; render(); } }, "Discard")));
}

function taskRow(t) {
  const flagged = t.flags.length > 0 && !t.confirmed;
  return el("li", { class: "plan-task" + (flagged ? " flagged" : "") },
    el("input", { type: "text", "aria-label": "Title", value: t.title, onchange: (e) => { t.title = e.target.value; } }),
    stepInput({ class: "step", "aria-label": "Step (tag)", placeholder: "Step" }, t.step, (v) => { t.step = v; }),
    el("select", { "aria-label": "Priority", onchange: (e) => { t.priority = e.target.value; } },
      ["High", "Medium", "Low"].map((p) => el("option", { value: p, selected: p === t.priority }, p))),
    dateField({ "aria-label": "Due date", label: "due date", value: t.due_date || "", onchange: (v) => { t.due_date = v; } }),
    el("button", { type: "button", class: "set-btn", onclick: () => { draft.tasks.splice(draft.tasks.indexOf(t), 1); render("Removed."); } }, "Remove"),
    t.flags.length ? el("span", { class: "flag" }, t.flags.join(" · "),
      el("button", { type: "button", class: "set-btn", onclick: () => { t.confirmed = true; render("Confirmed."); } }, "Looks right")) : null);
}

function autoGroupedTasks() {
  const nodes = [];
  for (const p of draft.plans) {
    if (!p.include) continue;
    const ptasks = draft.tasks.filter((t) => t.source === p.source);
    if (!ptasks.length) continue;
    nodes.push(el("div", { class: "plan-group-head" },
      el("span", { class: "rank-num" }, `#${p.rank || ""}`),
      el("strong", {}, p.title || p.name),
      el("span", { class: `badge urg-badge urg-${p.urgency}` }, p.urgency),
      el("span", { class: "plan-meta" }, `est. ${p.total_days} d · ${fmtRange(p.date_start, p.date_end)}`)));
    if ((p.warnings || []).length) nodes.push(el("p", { class: "plan-warn", role: "alert" }, p.warnings.join(" ")));
    const effById = Object.fromEntries((p.steps || []).map((s) => [s.id, s.effort]));
    const effByName = Object.fromEntries((p.steps || []).map((s) => [s.step, s.effort]));
    let curKey = null;
    let ul = null;
    for (const t of ptasks) {
      const k = t.step_id || t.step || "";
      if (k !== curKey || !ul) {
        curKey = k;
        const eff = effById[t.step_id] ?? effByName[t.step];
        nodes.push(el("div", { class: "plan-step-head" },
          el("span", {}, t.step || "General"),
          eff != null ? el("span", { class: "plan-meta" }, `est. ${eff} d`) : null));
        ul = el("ul", { class: "plan-tasks" });
        nodes.push(ul);
      }
      ul.append(taskRow(t));
    }
  }
  return nodes;
}

function preview() {
  const tasks = draft.tasks, sk = draft.skipped;
  return el("div", { class: "plan-preview" },
    el("h2", {}, "Review"),
    draft.ai.notes.length ? el("p", { class: "hint" }, draft.ai.notes.join(" ")) : null,
    tasks.length
      ? (draft.auto ? el("div", { class: "plan-groups" }, ...autoGroupedTasks()) : el("ul", { class: "plan-tasks" }, tasks.map(taskRow)))
      : el("p", { class: "empty" }, "No tasks found."),
    sk.length ? el("details", { class: "plan-skipped" }, el("summary", {}, `${sk.length} skipped lines`),
      el("ul", {}, sk.map((s) => el("li", {}, el("span", {}, s.text),
        el("button", { type: "button", class: "set-btn", onclick: () => {
          draft.skipped.splice(draft.skipped.indexOf(s), 1);
          draft.tasks.push({ id: s.id, source: s.source, step: s.step, title: s.text, priority: "Medium", type: "task",
            due_date: draft.auto ? draft.today : null, due_time: null, ai_conf: s.t, effort_days: null, flags: [] });
          render("Restored.");
        } }, "Restore"))))) : null,
    el("div", { class: "set-actions" },
      el("button", { type: "button", class: "set-btn primary", disabled: busy || !tasks.length, onclick: commit }, `Add ${tasks.length} tasks to plan`),
      draft.auto ? el("button", { type: "button", class: "set-btn", onclick: () => { autoView = "questions"; render(); } }, "← Questions") : null,
      el("button", { type: "button", class: "set-btn", onclick: () => { draft = null; msg = ""; render(); } }, "Discard")));
}

async function commit() {
  const body = {
    sources: draft.sources.map(({ kind, name, content_sha, schedule, anchor_date, per_day }) => ({ kind, name, content_sha, schedule, anchor_date, per_day })),
    tasks: draft.tasks.map((t) => ({ source: t.source, title: t.title, step: t.step, priority: t.priority, type: t.type,
      due_date: t.due_date || null, due_time: t.due_time, ai_conf: t.ai_conf, effort_days: t.effort_days ?? null,
      reviewed: !(t.flags.length && !t.confirmed) })),
  };
  busy = true; render();
  try {
    const r = await fetch("/api/ingest/commit", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
    const j = await r.json();
    if (!r.ok) throw new Error(j.error || "Could not save");
    msg = `Added ${j.created} tasks.`; draft = null; files = []; text.value = "";
    await Promise.all([loadToday(), loadCal(), loadSteps()]);
  } catch (e) { msg = e.message; }
  busy = false; render();
}

let started = false;
let domDirty = false;

function render(note) {
  if (typeof note === "string") msg = note;
  const page = document.getElementById("page-new");
  if (page && page.hidden) { domDirty = true; return; }
  domDirty = false;
  const h = host();
  if (!h) return;
  const left = !draft ? inputs() : (draft.auto && autoView === "questions" ? questionsPanel() : preview());
  swap(h, el("div", { class: "plan-cols" }, left, quickPane()),
    el("p", { role: "status", class: "plan-status" }, msg));
}

async function loadPlanCfg() {
  try {
    const s = await loadSettings();
    if (s.plan) planCfg = s.plan;
  } catch { /* defaults stay */ }
}

export function showPlan() {
  if (!started) {
    started = true;
    loadPlanCfg();
    loadSteps();
    onFormatChange(() => render());
    render();
    return;
  }
  loadPlanCfg();
  if (domDirty) render();
}

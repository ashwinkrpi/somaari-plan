"""Candidates -> decisions. Code parses, Jev answers typed questions, code applies thresholds
and resolves dates. The LLM chain is used only for prose rewrite and mode=llm extraction."""
from datetime import date
import functools
import hashlib
import json
import re

from .. import dates, quickparse
from ..ai import questions as Q
from ..ai import router
from ..db import now_iso
from ..config import ROOT

PROMPTS = ROOT / "app" / "prompts"
PRI = {"H": "High", "M": "Medium", "L": "Low"}
_ISO_DATE_RE = re.compile(r"\d{4}-\d{2}-\d{2}")
_PARENS_RE = re.compile(r"\([^)]*\)")


@functools.lru_cache(maxsize=8)
def _prompt(name):
    return "\n".join(l for l in (PROMPTS / name).read_text().splitlines() if not l.startswith("# v"))


def _val(ans, qid, key):
    a = (ans or {}).get(qid) or {}
    return a.get(key)


def _prose_blocks(lines):
    """Groups (by step) of prose candidates worth rewriting."""
    by = {}
    for l in lines:
        by.setdefault(l["step"], []).append(l)
    out = []
    for block in by.values():
        prose = [l for l in block if l["from"] == "prose"]
        if prose and (len(prose) * 2 > len(block) or any(len(l["text"].split()) > 20 for l in prose)):
            out.append(prose)
    return out


def _rewrite(lines, cfg, notes):
    for block in _prose_blocks(lines):
        numbered = "\n".join(f"{i}. {l['text']}" for i, l in enumerate(block, 1))
        r = router.generate(_prompt("rewrite.txt") + "\n" + numbered, expect_json=True, version="rewrite-v1", cfg=cfg)
        res = (r.get("data") or {}).get("r") if r["ok"] and isinstance(r.get("data"), dict) else None
        if not isinstance(res, list) or len(res) != len(block):
            notes.append("Prose rewrite was unavailable; sentences are used as written.")
            continue
        for l, t in zip(block, res):
            if t is None:
                l["not_task"] = True
            elif isinstance(t, str) and t.strip():
                l["text"] = t.strip()[:120]


def _valid_iso(v):
    if not isinstance(v, str) or len(v) != 10 or not _ISO_DATE_RE.fullmatch(v):
        return None
    try:
        date.fromisoformat(v)
        return v
    except ValueError:
        return None


def _valid_effort(v):
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    for opt in (0.25, 0.5, 1.0, 2.0, 3.0):
        if abs(f - opt) < 1e-6:
            return opt
    return None


def _extract(text, today, cfg, notes, meta_out=None):
    """mode=llm: full extraction in one LLM call. Returns lines or None."""
    r = router.generate(_prompt("extract.txt") + f"\n\nTODAY={today}\n" + text[:12000], expect_json=True,
                        version="extract-v2", cfg=cfg)
    data = r.get("data") if r["ok"] and isinstance(r.get("data"), dict) else None
    items = data.get("t") if data else None
    if not isinstance(items, list):
        notes.append("The LLM could not extract tasks.")
        return None
    if meta_out is not None:
        u = data.get("u")
        meta_out["urgency"] = u if u in Q.URGENCIES else "normal"
        meta_out["deadline"] = _valid_iso(data.get("dl"))
        meta_out["step_efforts"] = {}
    out = []
    for i, it in enumerate(items[:40], 1):
        if not isinstance(it, dict) or not str(it.get("n", "")).strip():
            continue
        step = str(it.get("s") or "")[:30]
        if meta_out is not None and step not in meta_out["step_efforts"]:
            meta_out["step_efforts"][step] = _valid_effort(it.get("e")) or 1.0
        d = _valid_iso(it.get("d"))
        out.append({"id": f"L{i}", "step": step, "text": str(it["n"]).strip()[:120],
                    "notes": "", "from": "llm", "t": None, "p": PRI.get(it.get("p"), "Medium"), "pc": None,
                    "m": 1.0 if it.get("m") else 0.0, "d": None, "date": d,
                    "effort": _valid_effort(it.get("e")) or 1.0})
    return out


def _code_date(text, today):
    """Rule-based date/time for a plan line. Text in (brackets) is a side note, e.g. "(open till 11pm)", so it is ignored."""
    day, clock, _, _ = quickparse.find(_PARENS_RE.sub(" ", text), today)
    return day, clock


def _jev_lines(lines, today, cfg, need_dates, notes):
    """Returns (lines, ok, fallback). Mutates a copy with t/p/pc/m/d/parts."""
    out = [dict(l, t=0.0, p="Medium", pc=None, m=0.0, d=0.0) if l.get("not_task") else dict(l) for l in lines]
    ask = [l for l in out if "t" not in l]
    for batch in router.chunk(ask, 40):
        r = router.decide(Q.line_state(batch, today), Q.line_questions(batch), "lines", Q.VERSION, cfg)
        if not r["ok"]:
            return lines, False, r.get("fallback") or "off"
        for l in batch:
            i, a = l["id"], r["answers"]
            l["t"] = float(_val(a, "t_" + i, "noul") or 0.0)
            l["p"] = _val(a, "p_" + i, "choice") or "Medium"
            l["pc"] = _val(a, "p_" + i, "confidence")
            l["m"] = float(_val(a, "m_" + i, "noul") or 0.0)
            l["d"] = float(_val(a, "d_" + i, "noul") or 0.0)
    if need_dates:   # code reads dates first (finalise); Jev date parts only for lines the rules can't read
        today_date = date.fromisoformat(today)
        dated = [l for l in out if l.get("d", 0) >= 0.5 and l["t"] >= cfg["thresholds"]["task_review"]
                 and _code_date(l["text"], today_date)[0] is None]
        for batch in router.chunk(dated, 40):
            r = router.decide(Q.line_state(batch, today), Q.date_questions(batch), "dates", Q.VERSION, cfg)
            if not r["ok"]:
                notes.append("Dates could not be read; those tasks are scheduled by the plan rule.")
                break
            for l in batch:
                l["parts"] = {p: [_val(r["answers"], f"{p}_{l['id']}", "choice") or "none",
                                  _val(r["answers"], f"{p}_{l['id']}", "confidence") or 1.0] for p in dates.PARTS}
    return out, True, None


def _cache_key(content_sha, kind, need_dates, cfg):
    prov = "mock_jev" if router.mocking() else "jev"
    return hashlib.sha256(json.dumps([prov, cfg["jev_model"], Q.VERSION, content_sha, kind, need_dates,
                                      cfg["rewrite_prose"]]).encode()).hexdigest()


def analyse(candidates, text, kind, content_sha, today, cfg, need_dates, conn):
    """Returns (raw_lines, ai_info). raw_lines are JSON-safe and independent of thresholds."""
    notes = []
    info = {"mode": cfg["mode"], "provider": None, "fallback": None, "cached": False, "notes": notes}
    lines = [dict(c) for c in candidates]
    if not lines and cfg["mode"] != "llm":
        return [], info
    if cfg["mode"] == "jev":
        key = _cache_key(content_sha, kind, need_dates, cfg)
        row = conn.execute("SELECT response FROM ai_cache WHERE key=?", (key,)).fetchone()
        if row:
            info.update(provider="mock_jev" if router.mocking() else "jev", cached=True)
            return json.loads(row["response"]), info
        if cfg["rewrite_prose"]:
            _rewrite(lines, cfg, notes)
        out, ok, fb = _jev_lines(lines, today, cfg, need_dates, notes)
        if ok:
            info["provider"] = "mock_jev" if router.mocking() else "jev"
            conn.execute("INSERT OR REPLACE INTO ai_cache (key, provider, model, response, created_at) VALUES (?,?,?,?,?)",
                         (key, info["provider"], cfg["jev_model"], json.dumps(out), now_iso()))
            conn.commit()
            return out, info
        info["fallback"] = fb
        notes.append("Jev is unavailable; " + ("falling back to the LLM." if fb == "llm" else "tasks are listed without AI."))
        mode = fb
    else:
        mode = cfg["mode"]
    if mode == "llm" and cfg["generate_chain"]:
        llm_meta = {}
        ex = _extract(text, today, cfg, notes, llm_meta)
        if ex is not None:
            info["provider"] = "llm"
            info["llm_meta"] = llm_meta
            return ex, info
    return lines, info    # off: code-only, no scores


_DEADLINE_CUE = re.compile(r"\b(deadline|due|before|by|removes?|expires?|cutoff|cut-off|until|must\s+finish)\b", re.I)


def _plan_deadline_by_rules(title, text, today_date):
    """Scan title and text lines with deadline cues using quickparse rules. Returns (iso|None, best_snippet)."""
    lines = [ln.strip() for ln in ([title] + text.splitlines()) if ln and ln.strip()]
    cue_lines = [ln for ln in lines if _DEADLINE_CUE.search(ln)]
    for ln in cue_lines:
        day, _ = _code_date(ln, today_date)
        if day:
            return day.isoformat(), ln[:200]
    snippet = cue_lines[0][:200] if cue_lines else (lines[0][:200] if lines else "")
    return None, snippet


def _plan_cache_key(content_sha, cfg):
    prov = "mock_jev" if router.mocking() else "jev"
    return hashlib.sha256(json.dumps(["plan", prov, cfg["jev_model"], Q.VERSION, content_sha]).encode()).hexdigest()


_UNSET = object()


def _default_plan_meta(parsed, text, today, llm_meta=None, dl_rule=_UNSET):
    if dl_rule is _UNSET:
        today_date = date.fromisoformat(today)
        dl_rule, _ = _plan_deadline_by_rules(parsed.get("title") or "", text, today_date)
    llm_meta = llm_meta or {}
    eff_map = llm_meta.get("step_efforts") or {}
    steps = []
    for s in parsed.get("steps") or []:
        eff = eff_map.get(s["step"], 1.0)
        steps.append({"id": s["id"], "step": s["step"], "heading": s["heading"], "count": s["count"],
                      "effort": eff, "effort_conf": 1.0})
    return {
        "title": parsed.get("title") or "",
        "urgency": llm_meta.get("urgency") or "normal",
        "urgency_conf": 1.0,
        "kind": "do-it-myself",
        "kind_conf": 1.0,
        "deadline": dl_rule or llm_meta.get("deadline"),
        "deadline_conf": 1.0,
        "steps": steps,
    }


def analyse_plan(parsed, text, content_sha, today, cfg, conn, ai_info=None):
    """Plan-level urgency, kind, deadline and step effort (cached like line questions)."""
    steps = parsed.get("steps") or []
    ai_info = ai_info or {}
    if ai_info.get("llm_meta"):
        return _default_plan_meta(parsed, text, today, ai_info["llm_meta"]), False
    if cfg["mode"] != "jev" or ai_info.get("fallback"):
        note = "Auto schedule defaulted to normal urgency and 1 d per step."
        if cfg["mode"] == "off" and note not in (ai_info.get("notes") or []):
            ai_info.setdefault("notes", []).append(note)
        return _default_plan_meta(parsed, text, today), False
    key = _plan_cache_key(content_sha, cfg)
    row = conn.execute("SELECT response FROM ai_cache WHERE key=?", (key,)).fetchone()
    if row:
        return json.loads(row["response"]), True
    today_date = date.fromisoformat(today)
    excerpt = "\n".join(l.strip() for l in text.splitlines() if l.strip())[:1200]
    first_steps = steps[:35]
    state = Q.plan_state(parsed.get("title") or "", first_steps, excerpt, today)
    r = router.decide(state, Q.plan_questions(first_steps, include_meta=True), "plan", Q.VERSION, cfg)
    dl_rule, snippet = _plan_deadline_by_rules(parsed.get("title") or "", text, today_date)
    if not r["ok"]:
        note = "Jev is unavailable; Auto schedule defaulted to normal urgency and 1 d per step."
        if note not in (ai_info.get("notes") or []):
            ai_info.setdefault("notes", []).append(note)
        return _default_plan_meta(parsed, text, today, dl_rule=dl_rule), False
    ans = dict(r["answers"])
    for extra in router.chunk(steps[35:], 35):
        st = Q.plan_state(parsed.get("title") or "", extra, excerpt, today)
        r2 = router.decide(st, Q.plan_questions(extra, include_meta=False), "plan_steps", Q.VERSION, cfg)
        if r2["ok"]:
            ans.update(r2["answers"])
    urg = _val(ans, "urgency", "choice")
    urg = urg if urg in Q.URGENCIES else "normal"
    urg_conf = float(_val(ans, "urgency", "confidence") or 1.0)
    kind = _val(ans, "kind", "choice")
    kind = kind if kind in Q.PLAN_KINDS else "do-it-myself"
    kind_conf = float(_val(ans, "kind", "confidence") or 1.0)
    deadline, dl_conf = dl_rule, 1.0
    if not deadline and float(_val(ans, "has_deadline", "noul") or 0.0) >= 0.5 and snippet:
        dl_line = [{"id": "P", "step": "", "text": snippet}]
        r_dl = router.decide(Q.line_state(dl_line, today), Q.date_questions(dl_line), "plan_date", Q.VERSION, cfg)
        if r_dl["ok"]:
            parts = {p: (_val(r_dl["answers"], f"{p}_P", "choice") or "none",
                         float(_val(r_dl["answers"], f"{p}_P", "confidence") or 1.0)) for p in dates.PARTS}
            d, _, dc = dates.resolve(parts, today_date)
            if d:
                deadline, dl_conf = d.isoformat(), float(dc)
    step_out = []
    for s in steps:
        raw_e = _val(ans, "e_" + s["id"], "choice")
        eff = _valid_effort(raw_e) or 1.0
        ec = float(_val(ans, "e_" + s["id"], "confidence") or 1.0)
        step_out.append({"id": s["id"], "step": s["step"], "heading": s["heading"], "count": s["count"],
                         "effort": eff, "effort_conf": ec})
    meta = {
        "title": parsed.get("title") or "",
        "urgency": urg, "urgency_conf": round(urg_conf, 3),
        "kind": kind, "kind_conf": round(kind_conf, 3),
        "deadline": deadline, "deadline_conf": round(dl_conf, 3),
        "steps": step_out,
    }
    prov = "mock_jev" if router.mocking() else "jev"
    conn.execute("INSERT OR REPLACE INTO ai_cache (key, provider, model, response, created_at) VALUES (?,?,?,?,?)",
                 (key, prov, cfg["jev_model"], json.dumps(meta), now_iso()))
    conn.commit()
    return meta, False


def finalise(raw, cfg, today):
    """Apply thresholds and resolve dates. Returns (tasks, skipped)."""
    th = cfg["thresholds"]
    tasks, skipped = [], []
    for l in raw:
        t, flags = l.get("t"), []
        if t is not None and t < th["task_review"]:
            skipped.append({"id": l["id"], "step": l["step"], "text": l["text"], "notes": l.get("notes", ""), "t": t})
            continue
        if t is not None and t < th["task_accept"]:
            flags.append("Unsure this is a task")
        conf = [t] if t is not None else []
        pc = l.get("pc")
        if pc is not None:
            conf.append(pc)
            if pc < th["confidence_review"]:
                flags.append("Unsure about priority")
        due, clock = l.get("date"), None
        code_day, code_clock = _code_date(l["text"], today)   # rules first (AI_PROMPTS §3)
        if code_day:
            due, clock = code_day.isoformat(), code_clock
        elif l.get("parts"):
            d, clock, dc = dates.resolve({k: (v[0], v[1]) for k, v in l["parts"].items()}, today)
            if d:
                due = d.isoformat()
                conf.append(dc)
                if dc < th["confidence_review"]:
                    flags.append("Unsure about the date")
        if code_clock:
            clock = code_clock   # exact clock beats Jev's morning/afternoon; a time alone keeps the time, the scheduler picks the day
        meeting = (l.get("m") or 0) >= 0.5
        tasks.append({"id": l["id"], "step": l["step"], "step_id": l.get("step_id"), "title": l["text"],
                      "notes": l.get("notes", ""),
                      "priority": l.get("p") if l.get("p") in ("High", "Medium", "Low") else "Medium",
                      "type": "meeting" if meeting else "task", "due_date": due, "due_time": clock,
                      "ai_conf": round(min(conf), 3) if conf else None,
                      "effort_days": l.get("effort"), "flags": flags})
    return tasks, skipped

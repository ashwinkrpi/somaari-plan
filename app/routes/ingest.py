"""Ingest: upload files / paste text -> editable preview -> commit."""
import hashlib
import json
from datetime import date, datetime

from flask import Blueprint, jsonify, request

from .. import config, scheduler
from ..ai import questions as Q
from ..db import IST, now_iso
from .tasks import PRIORITIES, TYPES, err, norm_step, open_db, valid_date, valid_time
from ..ingest import mdparse, pipeline

bp = Blueprint("ingest", __name__)

SCHEDULES = ("week", "day", "in_text", "auto")
GRANULARITIES = ("per_item", "per_step")
MAX_FILES, MAX_FILE_BYTES, MAX_TEXT = 20, 1_000_000, 100_000


class BadRequest(Exception):
    pass


def _date(v, what):
    if valid_date(v):
        return date.fromisoformat(v)
    raise BadRequest(f"{what} must be a date (YYYY-MM-DD)")


def _options(o, label):
    o = o if isinstance(o, dict) else {}
    sched = o.get("schedule", "week")
    if sched not in SCHEDULES:
        raise BadRequest(f"{label}: schedule must be week, day, in_text or auto")
    anchor = None
    if sched not in ("in_text", "auto"):
        anchor = _date(o.get("anchor_date"), f"{label}: date")
    per_day = o.get("per_day", 4)
    if not isinstance(per_day, int) or isinstance(per_day, bool) or not 1 <= per_day <= 20:
        raise BadRequest(f"{label}: tasks per day must be 1 to 20")
    return {"schedule": sched, "anchor": anchor, "per_day": per_day}


def normalise(text):
    if "\r" in text:
        text = text.replace("\r\n", "\n").replace("\r", "\n")
    return "\n".join(l.rstrip() for l in text.strip().split("\n"))


def _place(tasks, opt, today):
    """Fill due_date for tasks that have none (week/day: all of them)."""
    items = [{"priority": t["priority"], "date": date.fromisoformat(t["due_date"]) if t.get("due_date") else None}
             for t in tasks]
    for t, d in zip(tasks, scheduler.schedule(items, opt["schedule"], opt["anchor"], opt["per_day"], today)):
        t["due_date"] = d.isoformat()


def _booked_counts(conn, start_date):
    rows = conn.execute(
        "SELECT due_date, COUNT(*) AS n FROM tasks WHERE closed_at IS NULL AND due_date >= ? GROUP BY due_date",
        (start_date.isoformat(),),
    )
    out = {}
    for r in rows:
        try:
            out[date.fromisoformat(r["due_date"])] = r["n"]
        except ValueError:
            pass
    return out


def _auto_opts(meta):
    plan_cfg = config.load_plan()
    cap = meta.get("capacity", plan_cfg["capacity"])
    if isinstance(cap, bool) or not isinstance(cap, int) or not 1 <= cap <= 20:
        raise BadRequest("capacity must be 1 to 20")
    wk = meta.get("weekends", plan_cfg["weekends"])
    if not isinstance(wk, bool):
        raise BadRequest("weekends must be true or false")
    gran = meta.get("granularity", "per_item")
    if gran not in GRANULARITIES:
        raise BadRequest("granularity must be per_item or per_step")
    return cap, wk, gran


def _plan_summary(p):
    out = dict(p)
    out["raw_tasks"] = out.pop("tasks", [])
    return out


@bp.post("/api/ingest/preview")
def preview():
    try:
        meta = json.loads(request.form.get("meta") or "{}")
    except ValueError:
        return err("meta must be JSON")
    if not isinstance(meta, dict):
        return err("meta must be JSON")
    files = [f for f in request.files.getlist("files") if f and f.filename]
    text = request.form.get("text") or ""
    if not files and not text.strip():
        return err("Add a .md file or paste some text.")
    if len(files) > MAX_FILES:
        return err(f"At most {MAX_FILES} files at a time.")
    if len(text) > MAX_TEXT:
        return err("Pasted text is too long.")
    try:
        today = _date(meta["today"], "today") if meta.get("today") else datetime.now(IST).date()
        fmeta = meta.get("files") if isinstance(meta.get("files"), list) else []
        inputs = []
        for i, f in enumerate(files):
            name = f.filename.replace("\\", "/").rsplit("/", 1)[-1]
            if not name.lower().endswith((".md", ".markdown", ".txt")):
                raise BadRequest(f"{name}: only .md files can be uploaded")
            data = f.read(MAX_FILE_BYTES + 1)
            if len(data) > MAX_FILE_BYTES:
                raise BadRequest(f"{name}: file is larger than 1 MB")
            try:
                body = data.decode("utf-8-sig")
            except UnicodeDecodeError:
                raise BadRequest(f"{name}: file is not UTF-8 text")
            inputs.append(("file", name, body, _options(fmeta[i] if i < len(fmeta) else {}, name)))
        if text.strip():
            inputs.append(("text", None, text, _options(meta.get("text"), "Pasted text")))
        scheds = {inp[3]["schedule"] for inp in inputs}
        is_auto = "auto" in scheds
        if is_auto and len(scheds) > 1:
            raise BadRequest("Auto schedule applies to every item in the upload.")
        cap, wk, gran = _auto_opts(meta) if is_auto else (4, False, "per_item")
    except BadRequest as e:
        return err(str(e))

    cfg = config.load_ai()
    conn = open_db()
    sources, tasks, skipped, plan_entries = [], [], [], []
    info = {"mode": cfg["mode"], "notes": [], "cached": True, "provider": None, "fallback": None}
    try:
        for idx, (kind, name, body, opt) in enumerate(inputs):
            parsed = mdparse.parse(body, "md" if kind == "file" else "text")
            norm_body = normalise(body)
            sha = hashlib.sha256(norm_body.encode()).hexdigest()
            need_dates = opt["schedule"] == "in_text"
            raw, ai = pipeline.analyse(parsed["candidates"], norm_body, kind, sha, today.isoformat(), cfg,
                                       need_dates, conn)
            t, sk = pipeline.finalise(raw, cfg, today)
            for x in t:
                x["source"] = idx
            for x in sk:
                x["source"] = idx
            if is_auto:
                plan_meta, plan_cached = pipeline.analyse_plan(parsed, norm_body, sha, today.isoformat(), cfg, conn, ai)
                for x in t:
                    x["due_date"] = None
                plan_entries.append({
                    "source": idx,
                    "name": name or parsed["title"] or f"Plan {idx + 1}",
                    "title": parsed["title"] or name or f"Plan {idx + 1}",
                    "urgency": plan_meta["urgency"],
                    "urgency_conf": plan_meta["urgency_conf"],
                    "kind": plan_meta["kind"],
                    "kind_conf": plan_meta["kind_conf"],
                    "include": plan_meta["kind"] != "checklist-tracked-elsewhere",
                    "deadline": plan_meta["deadline"],
                    "deadline_conf": plan_meta["deadline_conf"],
                    "steps": plan_meta["steps"],
                    "tasks": t,
                })
                info["cached"] = info["cached"] and ai["cached"] and (plan_cached or cfg["mode"] != "jev" or bool(ai["fallback"]))
            else:
                if not need_dates:
                    for x in t:
                        x["due_date"] = x["due_time"] = None
                _place(t, opt, today)
                tasks += t
                info["cached"] = info["cached"] and ai["cached"]
            skipped += sk
            sources.append({"index": idx, "kind": kind, "name": name, "content_sha": sha, "schedule": opt["schedule"],
                            "anchor_date": opt["anchor"].isoformat() if opt["anchor"] else None,
                            "per_day": cap if is_auto else opt["per_day"],
                            "title": parsed["title"], "count": len(t), "skipped": len(sk)})
            info["provider"] = ai["provider"] or info["provider"]
            info["fallback"] = ai["fallback"] or info["fallback"]
            info["notes"] += [n for n in ai["notes"] if n not in info["notes"]]
        out_plans = []
        if is_auto:
            booked = _booked_counts(conn, today)
            ranked = scheduler.rank_plans(plan_entries)
            res = scheduler.auto_fill(ranked, today, capacity=cap, weekends=wk, booked=booked, granularity=gran)
            tasks = res["tasks"]
            out_plans = [_plan_summary(p) for p in res["plans"]]
    finally:
        conn.close()
    resp = {"sources": sources, "tasks": tasks, "skipped": skipped, "ai": info, "today": today.isoformat(), "auto": is_auto}
    if is_auto:
        resp["plans"] = out_plans
        resp["schedule_opts"] = {
            "capacity": cap, "weekends": wk, "granularity": gran,
            "confidence_review": cfg["thresholds"]["confidence_review"],
        }
    return jsonify(resp)


@bp.post("/api/ingest/reschedule")
def reschedule():
    """Re-rank and re-place auto-scheduled plans in pure code (0 AI calls)."""
    body = request.get_json(silent=True)
    if not isinstance(body, dict) or not isinstance(body.get("plans"), list):
        return err("plans list is required")
    try:
        today = _date(body["today"], "today") if body.get("today") else datetime.now(IST).date()
        cap, wk, gran = _auto_opts(body)
        plan_entries = []
        for idx, p in enumerate(body["plans"]):
            if not isinstance(p, dict):
                raise BadRequest("each plan must be an object")
            urg = p.get("urgency", "normal")
            if urg not in Q.URGENCIES:
                raise BadRequest("urgency must be critical, normal or someday")
            kind = p.get("kind", "do-it-myself")
            if kind not in Q.PLAN_KINDS:
                raise BadRequest("kind is invalid")
            dl = p.get("deadline")
            if dl:
                _date(dl, "deadline")
            steps = []
            for s in (p.get("steps") or []):
                if not isinstance(s, dict):
                    raise BadRequest("step must be an object")
                try:
                    eff = float(s.get("effort", 1.0))
                except (TypeError, ValueError):
                    raise BadRequest("step effort must be a number")
                if not 0 < eff <= 30:
                    raise BadRequest("step effort must be between 0 and 30")
                steps.append({**s, "effort": eff})
            raw_tasks = p.get("raw_tasks") if isinstance(p.get("raw_tasks"), list) else (p.get("tasks") or [])
            plan_entries.append({
                "source": p.get("source", idx),
                "name": p.get("name") or f"Plan {idx + 1}",
                "title": p.get("title") or p.get("name") or f"Plan {idx + 1}",
                "urgency": urg,
                "urgency_conf": p.get("urgency_conf", 1.0),
                "kind": kind,
                "kind_conf": p.get("kind_conf", 1.0),
                "include": bool(p.get("include", True)),
                "deadline": dl or None,
                "deadline_conf": p.get("deadline_conf", 1.0),
                "steps": steps,
                "tasks": raw_tasks,
            })
    except BadRequest as e:
        return err(str(e))
    if body.get("save_config", True):
        new_plan = {"capacity": cap, "weekends": wk}
        if config.load_plan() != new_plan:
            config.save_section("plan", new_plan)
    conn = open_db()
    try:
        booked = _booked_counts(conn, today)
    finally:
        conn.close()
    if body.get("rerank"):
        plan_entries = scheduler.rank_plans(plan_entries)
    res = scheduler.auto_fill(plan_entries, today, capacity=cap, weekends=wk, booked=booked, granularity=gran)
    return jsonify({
        "tasks": res["tasks"],
        "plans": [_plan_summary(p) for p in res["plans"]],
        "schedule_opts": {
            "capacity": cap, "weekends": wk, "granularity": gran,
            "confidence_review": config.load_ai()["thresholds"]["confidence_review"],
        },
        "today": today.isoformat(),
    })


@bp.post("/api/ingest/commit")
def commit():
    body = request.get_json(silent=True)
    if not isinstance(body, dict) or not isinstance(body.get("sources"), list) or not isinstance(body.get("tasks"), list):
        return err("sources and tasks are required")
    try:
        today = datetime.now(IST).date()
        opts = []
        for s in body["sources"]:
            if not isinstance(s, dict) or s.get("kind") not in ("file", "text"):
                raise BadRequest("each source needs a kind (file or text)")
            if not isinstance(s.get("content_sha"), str) or not s["content_sha"]:
                raise BadRequest("each source needs content_sha")
            opts.append(_options(s, s.get("name") or "Pasted text"))
        rows = []
        for t in body["tasks"]:
            if not isinstance(t, dict) or not isinstance(t.get("title"), str) or not t["title"].strip():
                raise BadRequest("every task needs a title")
            src = t.get("source")
            if not isinstance(src, int) or isinstance(src, bool) or not 0 <= src < len(opts):
                raise BadRequest("task source is invalid")
            pr, ty = t.get("priority", "Medium"), t.get("type", "task")
            if pr not in PRIORITIES or ty not in TYPES:
                raise BadRequest("priority or type is invalid")
            if t.get("due_date"):
                _date(t["due_date"], "due_date")
            clock = t.get("due_time")
            if not valid_time(clock):
                raise BadRequest("due_time must be HH:MM")
            conf = t.get("ai_conf")
            ed = t.get("effort_days")
            if ed is not None and (isinstance(ed, bool) or not isinstance(ed, (int, float)) or not 0 < ed <= 30):
                raise BadRequest("effort_days must be between 0 and 30")
            try:
                step = norm_step(t.get("step"))
            except ValueError as e:
                raise BadRequest(str(e))
            rows.append({"title": t["title"].strip()[:200], "step": step, "type": ty, "priority": pr,
                         "due_date": t.get("due_date") or None, "due_time": clock, "source": src,
                         "ai_conf": conf if isinstance(conf, (int, float)) and not isinstance(conf, bool) else None,
                         "effort_days": float(ed) if ed is not None else None,
                         "reviewed": 0 if t.get("reviewed") is False else 1})
    except BadRequest as e:
        return err(str(e))
    undated_by_src = {}
    for r in rows:
        if not r["due_date"]:
            undated_by_src.setdefault(r["source"], []).append(r)
    for i, todo in undated_by_src.items():      # the scheduler fills any task still without a date
        if opts[i]["schedule"] == "auto":
            iso_today = today.isoformat()
            for r in todo:
                r["due_date"] = iso_today
        else:
            _place(todo, opts[i], today)
    conn = open_db()
    try:
        ids, created = [], now_iso()
        sids = []
        for s, o in zip(body["sources"], opts):
            cur = conn.execute(
                "INSERT INTO sources (kind, name, content_sha, schedule, anchor_date, per_day, created_at) VALUES (?,?,?,?,?,?,?)",
                (s["kind"], s.get("name"), s["content_sha"], o["schedule"],
                 o["anchor"].isoformat() if o["anchor"] else None, o["per_day"], created))
            sids.append(cur.lastrowid)
        order = {}
        for r in rows:
            order[(r["source"], r["due_date"], r["priority"])] = order.get((r["source"], r["due_date"], r["priority"]), 0) + 1
            cur = conn.execute(
                "INSERT INTO tasks (source_id, title, step, type, priority, due_date, due_time, sort_order, ai_conf, effort_days, reviewed, created_at)"
                " VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                (sids[r["source"]], r["title"], r["step"], r["type"], r["priority"], r["due_date"], r["due_time"],
                 order[(r["source"], r["due_date"], r["priority"])], r["ai_conf"], r["effort_days"], r["reviewed"], created))
            ids.append(cur.lastrowid)
        conn.commit()
    finally:
        conn.close()
    return jsonify({"created": len(ids), "ids": ids}), 201

"""Assign due dates. Pure functions, no I/O, no AI (AI_PROMPTS.md section 4)."""
import re
from datetime import date, timedelta

URGENCY_ORDER = {"critical": 0, "normal": 1, "someday": 2}
_PRI_RANK = {"High": 0, "Medium": 1, "Low": 2}
_AFTER_RE = re.compile(r"\b(?:only\s+)?after\s+([^,.;()\n]+)", re.I)


def _week_fill(priorities, start, per_day):
    """Dates for tasks in order: fill start..start+6 with per_day each, High no later than the
    third day when there is room, overflow continues into the following 7-day blocks."""
    per_day = max(1, int(per_day))
    n = len(priorities)
    used = {}
    out = [None] * n
    for i, p in enumerate(priorities):
        if p == "High":
            for d in range(3):
                if used.get(d, 0) < per_day:
                    out[i] = d
                    used[d] = used.get(d, 0) + 1
                    break
    d = 0
    for i in range(n):
        if out[i] is not None:
            continue
        while used.get(d, 0) >= per_day:
            d += 1
        out[i] = d
        used[d] = used.get(d, 0) + 1
    return [start + timedelta(days=o) for o in out]


def schedule(tasks, mode, anchor, per_day=4, today=None):
    """tasks: list of {priority, date: date|None}. Returns a list of dates, one per task.
    mode: week | day | in_text. anchor is a date (week start / the day). in_text: dated tasks keep their date;
    an undated task takes the date of the nearest dated task before it (carry forward, D-10); undated tasks
    before the first dated one follow the week rule from today."""
    if mode == "day":
        return [anchor] * len(tasks)
    if mode == "week":
        return _week_fill([t["priority"] for t in tasks], anchor, per_day)
    start = today or date.today()
    out, last = [], None
    for t in tasks:
        last = t.get("date") or last
        out.append(t.get("date") or last)
    undated = [i for i, d in enumerate(out) if d is None]
    filled = _week_fill([tasks[i]["priority"] for i in undated], start, per_day)
    for i, d in zip(undated, filled):
        out[i] = d
    return out


def _as_date(v):
    if isinstance(v, date):
        return v
    if isinstance(v, str) and v:
        try:
            return date.fromisoformat(v)
        except ValueError:
            return None
    return None


def _plan_total_days(plan):
    steps = plan.get("steps") or []
    if steps:
        return round(sum(float(s.get("effort") or 1.0) for s in steps), 2)
    return float(plan.get("total_days") or 0.0)


def rank_plans(plans):
    """Sort plans by urgency, then earliest deadline, then smaller total effort, then file order."""
    prepared = [(dict(p), _plan_total_days(p)) for p in plans]

    def key(item):
        p, total = item
        dl = _as_date(p.get("deadline"))
        return (
            URGENCY_ORDER.get(p.get("urgency", "normal"), 1),
            0 if dl else 1,
            dl or date.max,
            total,
            int(p.get("source", p.get("index", 0))),
        )
    ranked = []
    for i, (p, total) in enumerate(sorted(prepared, key=key), 1):
        p["rank"] = i
        p["total_days"] = total
        ranked.append(p)
    return ranked


def _order_after_deps(items):
    """Keep heading/item order; move any item saying 'after X' / 'only after X' after matching step/title X."""
    n = len(items)
    if n < 2:
        return list(items)
    entries = []
    has_target = False
    for item in items:
        m = _AFTER_RE.search(f"{item.get('title', '')} {item.get('notes', '')}")
        target = m.group(1).strip().lower() if m else ""
        if len(target) < 2:
            target = ""
        else:
            has_target = True
        hay = f"{item.get('step', '')} {item.get('title', '')}".lower()
        entries.append((item, target, hay))
    if not has_target:
        return list(items)
    for _ in range(n):
        moved = False
        for i, (_, target, _) in enumerate(entries):
            if not target:
                continue
            latest = -1
            for j in range(n - 1, i, -1):
                if target in entries[j][2]:
                    latest = j
                    break
            if latest > i:
                entries.insert(latest, entries.pop(i))
                moved = True
                break
        if not moved:
            break
    return [e[0] for e in entries]


def _collapse_by_step(tasks, plan):
    """Collapse a plan's tasks into one task per step (granularity = per_step)."""
    step_meta = {s["id"]: s for s in (plan.get("steps") or []) if s.get("id")}
    groups = []
    by_key = {}
    for t in tasks:
        key = t.get("step_id") or t.get("step") or ""
        if key not in by_key:
            by_key[key] = []
            groups.append((key, by_key[key]))
        by_key[key].append(t)
    out = []
    for key, grp in groups:
        sm = step_meta.get(key) or {}
        heading = sm.get("heading") or grp[0].get("step") or plan.get("title") or plan.get("name") or "Tasks"
        n = len(grp)
        suffix = f" ({n} {'item' if n == 1 else 'items'})"
        title = (heading[: max(1, 120 - len(suffix))].rstrip() + suffix)
        best_pri = min((t.get("priority", "Medium") for t in grp), key=lambda p: _PRI_RANK.get(p, 1))
        all_meet = all(t.get("type") == "meeting" for t in grp)
        confs = [t["ai_conf"] for t in grp if t.get("ai_conf") is not None]
        flags = []
        for t in grp:
            for fl in (t.get("flags") or []):
                if fl not in flags:
                    flags.append(fl)
        eff = float(sm.get("effort") or 1.0)
        out.append({
            "id": grp[0].get("id") or key,
            "source": plan.get("source", grp[0].get("source")),
            "step": grp[0].get("step") or sm.get("step") or "",
            "step_id": sm.get("id") or grp[0].get("step_id"),
            "title": title,
            "notes": "",
            "priority": best_pri,
            "type": "meeting" if all_meet else "task",
            "due_date": None,
            "due_time": grp[0].get("due_time") if n == 1 else None,
            "ai_conf": min(confs) if confs else None,
            "effort_days": eff,
            "flags": flags,
        })
    return out


def _prepare_plan_tasks(plan, granularity):
    raw = [dict(t) for t in (plan.get("tasks") or [])]
    if not raw:
        return []
    ordered = _order_after_deps(raw)
    if granularity == "per_step":
        return _collapse_by_step(ordered, plan)
    step_eff = {s["id"]: float(s.get("effort") or 1.0) for s in (plan.get("steps") or []) if s.get("id")}
    counts = {}
    for t in ordered:
        sid = t.get("step_id")
        if sid:
            counts[sid] = counts.get(sid, 0) + 1
    for t in ordered:
        sid = t.get("step_id")
        if sid and sid in step_eff and counts.get(sid):
            t["effort_days"] = round(step_eff[sid] / counts[sid], 3)
        elif t.get("effort_days") is None:
            t["effort_days"] = 1.0
    return ordered


def _simulate_place(order, plan_tasks, start, capacity, weekends, booked, need_placements=True):
    used = dict(booked or {})
    d = start
    placements = {} if need_placements else None
    ranges = {}
    for idx in order:
        tasks = plan_tasks[idx]
        if not tasks:
            if need_placements:
                placements[idx] = []
            ranges[idx] = None
            continue
        first_d = last_d = None
        dates_for_plan = [] if need_placements else None
        for _ in tasks:
            while True:
                if not weekends and d.weekday() >= 5:
                    d += timedelta(days=7 - d.weekday())
                    continue
                if used.get(d, 0) >= capacity:
                    d += timedelta(days=1)
                    continue
                break
            if first_d is None:
                first_d = d
            last_d = d
            if need_placements:
                dates_for_plan.append(d)
            used[d] = used.get(d, 0) + 1
        if need_placements:
            placements[idx] = dates_for_plan
        ranges[idx] = (first_d, last_d)
    return placements, ranges


def auto_fill(plans, start, capacity=4, weekends=False, booked=None, granularity="per_item"):
    """Schedule ranked plans into daily task-capacity slots from start.
    Returns {tasks, plans} with due_date assigned, date_range/warnings per plan, and effort_days per task."""
    capacity = max(1, int(capacity))
    booked = dict(booked or {})
    plan_list = [dict(p) for p in plans]
    total_days_by_idx = {i: _plan_total_days(p) for i, p in enumerate(plan_list)}
    included_idx = [i for i, p in enumerate(plan_list) if p.get("include", True)]
    plan_tasks = {i: _prepare_plan_tasks(plan_list[i], granularity) for i in included_idx}
    deadlines = {i: _as_date(plan_list[i].get("deadline")) for i in included_idx}

    order = list(included_idx)
    if any(deadlines.values()):
        # Deadline pull-forward: if a plan with a deadline misses it behind a plan with no or later deadline, move it earlier.
        for _ in range(len(order) * len(order) + 1):
            placements, ranges = _simulate_place(order, plan_tasks, start, capacity, weekends, booked, need_placements=True)
            pulled = False
            for pos, idx in enumerate(order):
                dl = deadlines[idx]
                rng = ranges.get(idx)
                if not dl or not rng or rng[1] <= dl:
                    continue
                for prev_pos in range(pos - 1, -1, -1):
                    p_dl = deadlines[order[prev_pos]]
                    if p_dl is None or p_dl > dl:
                        order.insert(prev_pos, order.pop(pos))
                        pulled = True
                        break
                if pulled:
                    break
            if not pulled:
                break
        else:
            placements, ranges = _simulate_place(order, plan_tasks, start, capacity, weekends, booked, need_placements=True)
    else:
        placements, ranges = _simulate_place(order, plan_tasks, start, capacity, weekends, booked, need_placements=True)

    out_tasks = []
    ordered_plans = []
    for rank_num, idx in enumerate(order, 1):
        p = plan_list[idx]
        p["rank"] = rank_num
        p["schedule_rank"] = rank_num
        p["total_days"] = total_days_by_idx[idx]
        rng = ranges.get(idx)
        p["date_start"] = rng[0].isoformat() if rng else None
        p["date_end"] = rng[1].isoformat() if rng else None
        p["warnings"] = []
        dl = deadlines[idx]
        if dl and rng and rng[1] > dl:
            p["warnings"].append(
                f"Cannot finish before deadline {dl.isoformat()} (ends {rng[1].isoformat()} at {capacity}/day)."
            )
        for t, d in zip(plan_tasks[idx], placements[idx]):
            t["due_date"] = d.isoformat()
            out_tasks.append(t)
        ordered_plans.append(p)

    for i, p in enumerate(plan_list):
        if i not in included_idx:
            p["rank"] = None
            p["schedule_rank"] = None
            p["total_days"] = total_days_by_idx[i]
            p["date_start"] = None
            p["date_end"] = None
            p["warnings"] = []
            ordered_plans.append(p)

    return {"tasks": out_tasks, "plans": ordered_plans}

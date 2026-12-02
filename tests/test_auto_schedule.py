import io
import json
import sqlite3
from datetime import date
from pathlib import Path

from app import db, scheduler
from app.ai import jev, router
from app.ai.providers import mock

FIX = Path(__file__).parent / "fixtures" / "auto"
TODAY = date(2026, 10, 6)   # Tuesday


def _mk_plan(idx, urgency="normal", deadline=None, steps=None, tasks=None, include=True, kind="do-it-myself"):
    steps = steps or [{"id": "S1", "step": "Step", "heading": "Step", "count": len(tasks or []), "effort": 1.0}]
    return {
        "source": idx, "name": f"p{idx}.md", "title": f"Plan {idx}",
        "urgency": urgency, "kind": kind, "include": include, "deadline": deadline,
        "steps": steps, "tasks": tasks or [],
    }


def _mk_tasks(src, n, step_id="S1", step="Step", pri="Medium"):
    return [{"id": f"L{i}", "source": src, "step": step, "step_id": step_id, "title": f"Task {src}-{i}",
             "notes": "", "priority": pri, "type": "task", "due_date": None, "due_time": None,
             "ai_conf": 0.9, "flags": []} for i in range(1, n + 1)]


def test_rank_plans_order():
    plans = [
        _mk_plan(0, urgency="normal", deadline=None, steps=[{"id": "S1", "effort": 1.0}]),
        _mk_plan(1, urgency="normal", deadline="2026-10-20", steps=[{"id": "S1", "effort": 3.0}]),
        _mk_plan(2, urgency="normal", deadline="2026-10-15", steps=[{"id": "S1", "effort": 2.0}]),
        _mk_plan(3, urgency="critical", deadline=None, steps=[{"id": "S1", "effort": 2.0}]),
        _mk_plan(4, urgency="someday", deadline="2026-10-10", steps=[{"id": "S1", "effort": 0.25}]),
        _mk_plan(5, urgency="normal", deadline=None, steps=[{"id": "S1", "effort": 0.5}]),
    ]
    ranked = scheduler.rank_plans(plans)
    assert [p["source"] for p in ranked] == [3, 2, 1, 5, 0, 4]
    assert [p["rank"] for p in ranked] == [1, 2, 3, 4, 5, 6]


def test_after_dependency_ordering():
    p = _mk_plan(0, tasks=[
        {"id": "L1", "source": 0, "step": "Deploy", "step_id": "S1", "title": "Enable traffic (only after Smoke test)", "notes": "", "priority": "Medium"},
        {"id": "L2", "source": 0, "step": "Build", "step_id": "S2", "title": "Compile app", "notes": "", "priority": "Medium"},
        {"id": "L3", "source": 0, "step": "Verify", "step_id": "S3", "title": "Smoke test", "notes": "", "priority": "Medium"},
    ])
    res = scheduler.auto_fill([p], TODAY, capacity=4, weekends=False)
    assert [t["title"] for t in res["tasks"]] == ["Compile app", "Smoke test", "Enable traffic (only after Smoke test)"]


def test_auto_fill_weekend_skip_and_booked_days():
    # Fri 2026-10-09 has 1 booked slot -> 1 slot left; Sat 10 & Sun 11 skipped -> remaining 2 land Mon 2026-10-12.
    fri = date(2026, 10, 9)
    p = _mk_plan(0, tasks=_mk_tasks(0, 3))
    res = scheduler.auto_fill([p], fri, capacity=2, weekends=False, booked={fri: 1})
    assert [t["due_date"] for t in res["tasks"]] == ["2026-10-09", "2026-10-12", "2026-10-12"]
    res_wk = scheduler.auto_fill([p], fri, capacity=2, weekends=True, booked={fri: 1})
    assert [t["due_date"] for t in res_wk["tasks"]] == ["2026-10-09", "2026-10-10", "2026-10-10"]


def test_auto_fill_deadline_pull_forward_and_overflow():
    p_flex = _mk_plan(0, urgency="critical", deadline=None, tasks=_mk_tasks(0, 6))
    p_due = _mk_plan(1, urgency="normal", deadline="2026-10-07", tasks=_mk_tasks(1, 2))
    res = scheduler.auto_fill([p_flex, p_due], TODAY, capacity=2, weekends=False)
    # p_due would have landed 2026-10-09 behind p_flex, so it pulls ahead to 2026-10-06 and meets its deadline.
    assert [p["source"] for p in res["plans"]] == [1, 0]
    assert res["plans"][0]["date_end"] == "2026-10-06" and res["plans"][0]["warnings"] == []

    # Impossible deadline produces an overflow warning.
    p_impossible = _mk_plan(2, urgency="critical", deadline="2026-10-06", tasks=_mk_tasks(2, 4))
    ov = scheduler.auto_fill([p_impossible], TODAY, capacity=2, weekends=False)
    assert ov["plans"][0]["warnings"] and "2026-10-06" in ov["plans"][0]["warnings"][0]


def test_auto_fill_granularity_per_step():
    steps = [
        {"id": "S1", "step": "Soil", "heading": "Soil and pots", "count": 2, "effort": 0.5},
        {"id": "S2", "step": "Plant", "heading": "Planting", "count": 2, "effort": 1.0},
    ]
    tasks = _mk_tasks(0, 2, step_id="S1", step="Soil", pri="Low") + _mk_tasks(0, 2, step_id="S2", step="Plant", pri="High")
    p = _mk_plan(0, steps=steps, tasks=tasks)
    res = scheduler.auto_fill([p], TODAY, capacity=2, weekends=False, granularity="per_step")
    assert [(t["title"], t["priority"], t["effort_days"]) for t in res["tasks"]] == [
        ("Soil and pots (2 items)", "Low", 0.5),
        ("Planting (2 items)", "High", 1.0),
    ]


def _auto_jev_responder(state, questions):
    if "lines" in state and not any(k.startswith("mode_") for k in questions):
        return mock.fake_answers(questions, t=0.9, p="Medium", conf=0.9, d=0.1)
    if "steps" in state:
        title = state.get("title", "")
        ans = {}
        if "Root" in title:
            urg, kind, effs = "critical", "do-it-myself", {"e_S1": "0.5"}
        elif "Reminders" in title:
            urg, kind, effs = "someday", "checklist-tracked-elsewhere", {"e_S1": "0.25"}
        else:
            urg, kind, effs = "normal", "do-it-myself", {"e_S1": "0.5", "e_S2": "1"}
        ans["urgency"] = {"type": "choice", "choice": urg, "confidence": 0.9, "probabilities": {}}
        ans["kind"] = {"type": "choice", "choice": kind, "confidence": 0.9, "probabilities": {}}
        ans["has_deadline"] = {"type": "noul", "noul": 0.9 if "Root" in title else 0.1}
        for qid, q in questions.items():
            if qid.startswith("e_"):
                pick = effs.get(qid, "1")
                ans[qid] = {"type": "choice", "choice": pick, "confidence": 0.85, "probabilities": {}}
        return ans
    raise AssertionError(f"unexpected question set: {state}")


def _post_auto(client, files, meta=None):
    data = {"meta": json.dumps(meta or {
        "files": [{"schedule": "auto"} for _ in files],
        "capacity": 2,
        "weekends": False,
        "today": "2026-10-06",
    })}
    data["files"] = [(io.BytesIO(b.encode()), n) for n, b in files]
    return client.post("/api/ingest/preview", data=data, content_type="multipart/form-data")


def test_auto_three_plans_golden_reupload_and_reschedule_zero_ai(client):
    mock.RESPONDER = _auto_jev_responder
    files = [(name, (FIX / name).read_text()) for name in ("plan_garden.md", "plan_roots.md", "plan_reminders.md")]
    r = _post_auto(client, files)
    assert r.status_code == 200
    j = r.get_json()
    exp = json.loads((FIX / "expected.json").read_text())

    assert j["auto"] is True
    assert [(p["name"], p["rank"], p["urgency"], p["deadline"], p["include"], p["total_days"], p["date_start"], p["date_end"])
            for p in j["plans"]] == [
        (p["name"], p["rank"], p["urgency"], p["deadline"], p["include"], p["total_days"], p["date_start"], p["date_end"])
        for p in exp["plans"]
    ]
    assert [(t["title"], t["due_date"], t["effort_days"]) for t in j["tasks"]] == [
        (t["title"], t["due_date"], t["effort_days"]) for t in exp["tasks"]
    ]

    # Re-upload makes 0 AI calls (persistent ai_cache, not just memory).
    calls_before = len(mock.CALLS)
    router._cache.clear()
    j2 = _post_auto(client, files).get_json()
    assert len(mock.CALLS) == calls_before and j2["ai"]["cached"] is True
    assert [(t["title"], t["due_date"]) for t in j2["tasks"]] == [(t["title"], t["due_date"]) for t in j["tasks"]]

    # Reschedule (including tracked-elsewhere + switching to per_step + changing capacity) makes 0 AI calls.
    plans_mod = [dict(p) for p in j["plans"]]
    plans_mod[2]["include"] = True
    res = client.post("/api/ingest/reschedule", json={
        "plans": plans_mod, "capacity": 4, "weekends": True, "granularity": "per_step", "today": "2026-10-06",
    })
    assert res.status_code == 200
    assert len(mock.CALLS) == calls_before
    rj = res.get_json()
    assert len(rj["tasks"]) == 4   # 1 + 2 + 1 steps
    assert client.get("/api/settings").get_json()["plan"] == {"capacity": 4, "weekends": True}

    # Commit saves effort_days and schedule='auto' in SQLite; backup export/import keeps them.
    cbody = {
        "sources": [{k: s[k] for k in ("kind", "name", "content_sha", "schedule", "anchor_date", "per_day")} for s in j["sources"]],
        "tasks": [{"source": t["source"], "title": t["title"], "step": t["step"], "priority": t["priority"],
                   "type": t["type"], "due_date": t["due_date"], "due_time": t["due_time"],
                   "ai_conf": t["ai_conf"], "effort_days": t["effort_days"], "reviewed": True} for t in j["tasks"]],
    }
    cr = client.post("/api/ingest/commit", json=cbody)
    assert cr.status_code == 201 and cr.get_json()["created"] == 6
    saved = client.get("/api/tasks?from=2026-10-01&to=2026-10-31").get_json()
    assert round(sum(t["effort_days"] for t in saved), 2) == 2.0
    exp_json = client.get("/api/export").get_json()
    assert any(s["schedule"] == "auto" for s in exp_json["sources"])
    assert client.post("/api/import", json=exp_json).get_json() == {"added": 0, "skipped": 6}


def test_auto_booked_open_tasks_count_against_capacity(client):
    mock.RESPONDER = _auto_jev_responder
    # Book 2 open tasks on 2026-10-06 and 1 closed task (should not count).
    assert client.post("/api/tasks", json={"title": "Busy 1", "due_date": "2026-10-06"}).status_code == 201
    assert client.post("/api/tasks", json={"title": "Busy 2", "due_date": "2026-10-06"}).status_code == 201
    r3 = client.post("/api/tasks", json={"title": "Closed 1", "due_date": "2026-10-06"})
    assert client.patch(f"/api/tasks/{r3.get_json()['id']}", json={"closed": True}).status_code == 200
    j = _post_auto(client, [("plan_roots.md", (FIX / "plan_roots.md").read_text())]).get_json()
    assert [t["due_date"] for t in j["tasks"]] == ["2026-10-07", "2026-10-07"]


def test_auto_fallbacks_off_and_llm(client):
    client.put("/api/settings", json={"ai": {"mode": "off"}})
    j = _post_auto(client, [("plan_garden.md", (FIX / "plan_garden.md").read_text())]).get_json()
    assert j["plans"][0]["urgency"] == "normal" and j["plans"][0]["total_days"] == 2.0
    assert any("1 d per step" in n for n in j["ai"]["notes"])

    client.put("/api/settings", json={"ai": {"mode": "jev"}})
    def boom(s, q):
        raise jev.JevError("down")
    mock.RESPONDER = boom
    mock.LLM_RESPONDER = lambda p: json.dumps({
        "u": "critical", "dl": "2026-10-08",
        "t": [{"s": "Rotate certs", "n": "Check certs", "p": "H", "d": None, "m": False, "e": 0.5}],
    })
    no_rule_md = "# Cert cleanup\n## Step 1: Rotate certs\n- Export certs\n"
    j2 = _post_auto(client, [("certs.md", no_rule_md)]).get_json()
    assert j2["ai"]["fallback"] == "llm"
    assert j2["plans"][0]["urgency"] == "critical" and j2["plans"][0]["deadline"] == "2026-10-08"
    assert j2["plans"][0]["total_days"] == 0.5 and j2["tasks"][0]["effort_days"] == 0.5


def test_auto_deadline_jev_date_parts_fallback(client):
    def responder(state, questions):
        if "lines" in state and any(k.startswith("mode_") for k in questions):
            return {
                qid: {"type": "choice",
                      "choice": {"mode": "relative", "anchor": "tomorrow"}.get(qid.rsplit("_", 1)[0], "none"),
                      "confidence": 0.85, "probabilities": {}}
                for qid in questions
            }
        if "lines" in state:
            return mock.fake_answers(questions, t=0.9, d=0.1)
        ans = _auto_jev_responder(state, questions)
        ans["has_deadline"] = {"type": "noul", "noul": 0.9}
        return ans
    mock.RESPONDER = responder
    md = "# Release\nMust finish before the launch event.\n## Prep\n- Smoke check\n"
    j = _post_auto(client, [("rel.md", md)]).get_json()
    assert j["plans"][0]["deadline"] == "2026-10-07"


def test_settings_plan_validation_and_db_migration(client, tmp_path):
    assert client.get("/api/settings").get_json()["plan"] == {"capacity": 4, "weekends": False}
    assert client.put("/api/settings", json={"plan": {"capacity": 0}}).status_code == 400
    assert client.put("/api/settings", json={"plan": {"weekends": "yes"}}).status_code == 400
    r = client.put("/api/settings", json={"plan": {"capacity": 6, "weekends": True}})
    assert r.status_code == 200 and r.get_json()["plan"] == {"capacity": 6, "weekends": True}

    # Verify old schema migration adds effort_days and allows schedule='auto' without losing existing rows.
    old_db = tmp_path / "old.db"
    conn = sqlite3.connect(old_db)
    conn.executescript(
        "CREATE TABLE sources (id INTEGER PRIMARY KEY, kind TEXT NOT NULL CHECK (kind IN ('file','text','quick')),"
        " name TEXT, content_sha TEXT NOT NULL, schedule TEXT CHECK (schedule IN ('week','day','in_text')),"
        " anchor_date TEXT, per_day INTEGER DEFAULT 4, created_at TEXT NOT NULL);"
        "CREATE TABLE tasks (id INTEGER PRIMARY KEY, source_id INTEGER REFERENCES sources(id) ON DELETE SET NULL,"
        " title TEXT NOT NULL, step TEXT, type TEXT NOT NULL DEFAULT 'task', priority TEXT NOT NULL DEFAULT 'Medium',"
        " due_date TEXT NOT NULL, due_time TEXT, sort_order INTEGER DEFAULT 0, ai_conf REAL,"
        " reviewed INTEGER DEFAULT 1, created_at TEXT NOT NULL, closed_at TEXT);"
        "INSERT INTO sources VALUES (1, 'file', 'a.md', 'sha', 'week', '2026-10-05', 4, '2026-10-05T10:00:00+05:30');"
        "INSERT INTO tasks VALUES (1, 1, 'Old task', 'S', 'task', 'Medium', '2026-10-05', NULL, 1, 0.9, 1, '2026-10-05T10:00:00+05:30', NULL);"
    )
    conn.close()
    mconn = db.connect(old_db)
    db.migrate(mconn)
    mconn.execute("INSERT INTO sources (kind, name, content_sha, schedule, anchor_date, per_day, created_at) VALUES ('file','b.md','s2','auto',NULL,4,'2026-10-06T10:00:00+05:30')")
    mconn.execute("INSERT INTO tasks (source_id, title, due_date, effort_days, created_at) VALUES (2, 'New auto', '2026-10-06', 0.5, '2026-10-06T10:00:00+05:30')")
    mconn.commit()
    rows = mconn.execute("SELECT id, title, effort_days FROM tasks ORDER BY id").fetchall()
    assert [(r["id"], r["title"], r["effort_days"]) for r in rows] == [(1, "Old task", None), (2, "New auto", 0.5)]
    mconn.close()

"""A student's progress in one call (UI phase 3): the skill map, exercise status and "continue".

  concepts   every concept in course order, with its lecture and LIVE level: the learning plan's
             estimate, updated by BKT with every answer given in the app (practice.mastery), so
             the map moves when the student practises
  exercises  per coding exercise: best mark (Submit only; "Run examples" is not a mark), tries,
             last run
  continue   the most recent thing the student did (an exercise run or a practice answer)

Only the student's own data. No hidden tests: marks and counts only.
"""
from __future__ import annotations

import json

from ilm.api import practice, service


def _lecture(concept: dict) -> tuple[str, str]:
    taught = concept.get("taught_in") or []
    lid = taught[0] if taught else "other"
    return lid, service.lesson_label(lid) if taught else "Other"


def concepts(username: str, learner: str | None) -> list[dict]:
    plan = service.learner_plan(learner) if learner else None
    steps = {s["concept"]: s for s in (plan or {}).get("path", [])}
    mastered_names = set((plan or {}).get("mastered", []))
    practised = {c for _, c, _, _ in practice._history(username)}
    out = []
    for c in service.concepts().values():
        lid, label = _lecture(c)
        step = steps.get(c["id"], {})
        row = {"id": c["id"], "name": c["name"], "lecture_id": lid, "lecture": label,
               "p_known": step.get("p_known"), "mastered": c["name"] in mastered_names,
               "kind": step.get("kind"), "status": step.get("status", "mastered" if c["name"] in mastered_names else ""),
               "est_minutes": step.get("est_minutes"), "answers": 0}
        if c["id"] in practised:                           # live: plan estimate + every app answer
            m = practice.mastery(username, learner, c["id"])
            if m["p_known"] is not None:
                row.update(p_known=m["p_known"], mastered=m["mastered"], answers=m["answers"])
        if row["mastered"]:
            row["p_known"] = max(row["p_known"] or 0.95, 0.95)
        # "mastered" stays the mastery rule's decision (P >= 0.95 AND 3 in a row), never P alone
        out.append(row)
    return out


def exercises(username: str) -> tuple[dict, dict | None]:
    with service._db_lock, service._db() as con:
        rows = con.execute("SELECT exercise, status, result, created FROM submissions WHERE username = ? "
                           "ORDER BY created", (username,)).fetchall()
    status: dict[str, dict] = {}
    last = None
    for qid, st, result, created in rows:
        r = json.loads(result) if result else {}
        s = status.setdefault(qid, {"best_mark": None, "tries": 0, "last": None, "passed_all": False})
        s["tries"] += 1
        s["last"] = created
        mark = r.get("mark") if r.get("mode", "submit") == "submit" and st == "done" else None
        if mark is not None and (s["best_mark"] is None or mark > s["best_mark"]):
            s["best_mark"] = mark
        if mark == 10:
            s["passed_all"] = True
        last = {"kind": "exercise", "id": qid, "at": created, "mark": mark,
                "examples": r.get("mode") == "examples", "passed": r.get("passed"), "total": r.get("total")}
    return status, last


def progress(username: str, learner: str | None) -> dict:
    ex_status, last_ex = exercises(username)
    hist = practice._history(username)
    last_q = None
    if hist:
        _, concept, _, at = hist[-1]
        last_q = {"kind": "concept", "id": concept, "at": at}
    cont = max([x for x in (last_ex, last_q) if x], key=lambda x: x["at"], default=None)
    if cont and cont["kind"] == "exercise":
        q = service.bank().get(cont["id"])
        cont["title"] = q.function if q else cont["id"]
    elif cont:
        cont["title"] = service.concepts().get(cont["id"], {}).get("name", cont["id"])
    return {"concepts": concepts(username, learner), "exercises": ex_status, "continue": cont}

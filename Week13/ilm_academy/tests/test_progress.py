"""The student progress endpoint behind Today, Path and Practice (UI phase 3)."""
import json

import pytest

from ilm.api import practice, progress, service


@pytest.fixture
def db(monkeypatch, tmp_path):
    monkeypatch.setattr(service.config, "API_DB", tmp_path / "t.sqlite3")
    # live mastery reads the fitted BKT parameters (read-only) from the real models/ folder
    monkeypatch.setattr(service.config, "MODELS_DIR", service.config.PROJECT_ROOT / "models")
    practice.bkt_params.cache_clear()
    yield tmp_path
    practice.bkt_params.cache_clear()


def _sub(sid, qid, result, at, user="ali", status="done"):
    with service._db_lock, service._db() as con:
        con.execute("INSERT INTO submissions VALUES (?, ?, ?, 'x', ?, ?, ?, ?)",
                    (sid, user, qid, status, json.dumps(result), at, at + 1))


def test_every_concept_once_with_its_lecture(db):
    p = progress.progress("ali", "ali")
    ids = [c["id"] for c in p["concepts"]]
    assert len(ids) == len(set(ids)) == len(service.concepts())
    assert all(c["lecture"] for c in p["concepts"])


def test_mastered_is_the_plans_decision_not_a_high_number(db):
    plan = service.learner_plan("ali")
    p = progress.progress("ali", "ali")
    assert sum(c["mastered"] for c in p["concepts"]) == len(plan["mastered"])


def test_best_mark_counts_submit_only_and_continue_is_the_latest(db):
    _sub("a", "iterating_lists-03", {"mode": "submit", "mark": 4.0, "passed": 6, "total": 6}, 100)
    _sub("b", "iterating_lists-03", {"mode": "examples", "mark": None, "passed": 1, "total": 1}, 200)
    _sub("c", "iterating_lists-03", {"mode": "submit", "mark": 10.0, "passed": 6, "total": 6}, 300)
    _sub("d", "recursion-03", {"mode": "examples", "mark": None, "passed": 1, "total": 1}, 400)
    _sub("x", "recursion-03", {"mode": "submit", "mark": 10.0}, 500, user="sara")     # someone else's
    p = progress.progress("ali", "ali")
    s = p["exercises"]["iterating_lists-03"]
    assert (s["best_mark"], s["tries"], s["passed_all"]) == (10.0, 3, True)
    r = p["exercises"]["recursion-03"]
    assert (r["best_mark"], r["tries"], r["passed_all"]) == (None, 1, False)   # examples are not a mark
    assert p["continue"]["id"] == "recursion-03" and p["continue"]["title"] == "factorial"


def test_a_practice_answer_after_the_last_run_becomes_continue(db):
    _sub("a", "iterating_lists-03", {"mode": "submit", "mark": 4.0}, 100)
    with service._db_lock, practice._db() as con:
        con.execute("INSERT INTO answers VALUES ('ali', 'q1', 'for_loops', 1, '0', 999)")
    c = progress.progress("ali", "ali")["continue"]
    assert (c["kind"], c["id"]) == ("concept", "for_loops")

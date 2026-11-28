"""SOC Copilot API (FastAPI).

Who may call: every request needs the X-API-Key header (SOC_API_KEY). Actions that change
state (approve / reject / rollback a playbook, report phishing) also need X-Analyst, which
must be a known analyst; their role (analyst / senior) comes from SOC_ANALYSTS on the server,
never from the client. (Demo-grade auth; production would use the company SSO.)

    uvicorn soc.api.main:app --port 8014
"""
from __future__ import annotations

import json
import os
from typing import Optional

from fastapi import Depends, FastAPI, Header, HTTPException, Query
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from soc import config
from soc.copilot import guard, hunting, playbooks, tools

app = FastAPI(title="PayRah SOC Copilot API", version="1.0")
API_KEY = os.getenv("SOC_API_KEY", "dev-key-change-me")
# "name:role,name:role" -> who may approve, and with which role
ANALYSTS = dict(x.split(":") for x in os.getenv("SOC_ANALYSTS", "sara.analyst:analyst,omar.analyst:analyst,"
                                                                "hina.lead:senior").split(",") if ":" in x)


def require_key(x_api_key: Optional[str] = Header(None)):
    if x_api_key != API_KEY:
        raise HTTPException(401, "bad API key")


def require_analyst(x_analyst: Optional[str] = Header(None), _=Depends(require_key)) -> tuple[str, str]:
    if x_analyst not in ANALYSTS:
        raise HTTPException(403, f"unknown analyst '{x_analyst}'")
    return x_analyst, ANALYSTS[x_analyst]


class HuntIn(BaseModel):
    question: str = Field(..., max_length=500)


class EmailIn(BaseModel):
    sender: str = ""
    reply_to: Optional[str] = None
    subject: str = ""
    body: str = Field("", max_length=20000)
    urls: list[str] = []
    spf: Optional[str] = None
    dkim: Optional[str] = None


class DecisionIn(BaseModel):
    note: str = ""


@app.get("/health")
def health():
    try:
        ok = tools.os_client().ping()
    except Exception:
        ok = False
    return {"status": "ok" if ok else "degraded", "opensearch": ok}


@app.get("/stats", dependencies=[Depends(require_key)])
def stats(minutes: int = Query(60, le=1440)):
    """Live-stream view: events indexed per source per minute (by ingest time) + totals."""
    c = tools.os_client()
    body = {"size": 0, "query": {"range": {"event.ingested": {"gte": f"now-{minutes}m"}}},
            "aggs": {"per_min": {"date_histogram": {"field": "event.ingested", "fixed_interval": "1m"},
                                 "aggs": {"src": {"terms": {"field": "event.dataset", "size": 4}}}},
                     "lag": {"avg": {"script": {"source": "doc['event.ingested'].value.toInstant().toEpochMilli()"
                                                          " - doc['event.created'].value.toInstant().toEpochMilli()"}}}}}
    r = c.search(index="payrah-logins,payrah-logs,payrah-flows,payrah-emails", body=body)
    series = [{"minute": b["key_as_string"], **{s["key"].split(".")[-1]: s["doc_count"] for s in b["src"]["buckets"]}}
              for b in r["aggregations"]["per_min"]["buckets"]]
    totals = {s: c.count(index=config.INDEX[s])["count"] for s in config.SOURCES}
    return {"series": series, "totals": totals,
            "avg_pipeline_lag_ms": r["aggregations"]["lag"]["value"],
            "alerts_in_queue": c.count(index="payrah-alerts", body={"query": {"term": {"queue": "analyst"}}})["count"],
            "open_incidents": c.count(index="payrah-incidents", body={"query": {"term": {"status": "open"}}})["count"]}


@app.get("/stats/history", dependencies=[Depends(require_key)])
def stats_history(interval: str = Query("3h", pattern="^(1h|3h|6h|1d)$")):
    """Events per time bucket by EVENT time (the replayed week), shown when no live stream is running."""
    body = {"size": 0, "aggs": {"t": {"date_histogram": {"field": "@timestamp", "fixed_interval": interval,
                                                         "time_zone": "+05:00"},
                                      "aggs": {"src": {"terms": {"field": "event.dataset", "size": 4}}}}}}
    r = tools.os_client().search(index="payrah-logins,payrah-logs,payrah-flows,payrah-emails", body=body)
    return [{"time": b["key_as_string"], **{s["key"].split(".")[-1]: s["doc_count"] for s in b["src"]["buckets"]}}
            for b in r["aggregations"]["t"]["buckets"]]


@app.get("/summary", dependencies=[Depends(require_key)])
def summary():
    """Numbers for the app's overview: the alert funnel and what needs a human."""
    c = tools.os_client()
    sigma = config.PROCESSED / "sigma_alerts.jsonl"
    count = lambda idx, q=None: c.count(index=idx, body={"query": q} if q else None)["count"]
    return {
        "raw_rule_alerts": sum(1 for _ in open(sigma)) if sigma.exists() else None,
        "scored_alerts": count("payrah-alerts"),
        "queue_alerts": count("payrah-alerts", {"term": {"queue": "analyst"}}),
        "critical_alerts": count("payrah-alerts", {"term": {"severity": "critical"}}),
        "incidents": count("payrah-incidents"),
        "events": sum(count(config.INDEX[s]) for s in config.SOURCES),
        "pending_actions": len(playbooks.actions("proposed")),
    }


@app.get("/events/{index}/{event_id}", dependencies=[Depends(require_key)])
def event(index: str, event_id: str):
    """One stored event by its evidence ref (allow-listed indices only), so a claim can be checked."""
    row = tools.get_event(f"{index}/{event_id}")
    if row is None:
        raise HTTPException(404, "event not found")
    return row


@app.get("/incidents", dependencies=[Depends(require_key)])
def incidents():
    r = tools.os_client().search(index="payrah-incidents", body={"size": 100, "sort": [{"priority_score": "desc"}],
                                 "_source": {"excludes": ["links", "timeline"]}})
    return [h["_source"] for h in r["hits"]["hits"]]


@app.get("/incidents/{incident_id}", dependencies=[Depends(require_key)])
def incident(incident_id: str):
    try:
        inc = tools.os_client().get(index="payrah-incidents", id=incident_id)["_source"]
    except Exception:
        raise HTTPException(404, "incident not found")
    p = config.PROCESSED / "investigations" / f"{incident_id}.json"
    inc["investigation"] = json.loads(p.read_text(encoding="utf-8")) if p.exists() else None
    inc["actions"] = [a for a in playbooks.actions() if a["incident_id"] == incident_id]
    return inc


@app.post("/incidents/{incident_id}/investigate")
def investigate(incident_id: str, who=Depends(require_analyst)):
    from soc.copilot.agent import investigate_incident
    rep = investigate_incident(incident_id, analyst=who[0])
    made = playbooks.proposals_from_report(rep)
    return {"report": rep, "proposals": made}


@app.get("/incidents/{incident_id}/reports/{kind}.{ext}", dependencies=[Depends(require_key)])
def report_file(incident_id: str, kind: str, ext: str):
    if kind not in ("technical", "executive", "regulatory") or ext not in ("pdf", "docx"):
        raise HTTPException(404)
    path = config.ROOT / "reports" / incident_id / f"{kind}.{ext}"
    if not path.exists():
        from soc.reports.incident_report import build
        build(incident_id)
    return FileResponse(path, filename=f"{incident_id}-{kind}.{ext}")


@app.get("/alerts", dependencies=[Depends(require_key)])
def alerts(queue: str = Query("analyst", pattern="^(analyst|digest|all)$"), limit: int = Query(100, le=500)):
    q = {"match_all": {}} if queue == "all" else {"term": {"queue": queue}}
    r = tools.os_client().search(index="payrah-alerts", body={"size": limit, "query": q, "sort": [{"@timestamp": "desc"}]})
    return [h["_source"] | {"alert_id": h["_id"]} for h in r["hits"]["hits"]]


@app.post("/hunt")
def hunt(body: HuntIn, who=Depends(require_analyst)):
    return hunting.hunt(body.question, analyst=who[0])


@app.get("/actions", dependencies=[Depends(require_key)])
def actions(status: Optional[str] = None):
    return playbooks.actions(status)


def _decide(fn, action_id: int, *args):
    try:
        return fn(action_id, *args)
    except playbooks.PolicyError as e:
        raise HTTPException(409, str(e))


@app.post("/actions/{action_id}/approve")
def approve(action_id: int, body: DecisionIn, who=Depends(require_analyst)):
    return _decide(playbooks.approve, action_id, who[0], who[1], body.note)


@app.post("/actions/{action_id}/reject")
def reject(action_id: int, body: DecisionIn, who=Depends(require_analyst)):
    return _decide(playbooks.reject, action_id, who[0], body.note)


@app.post("/actions/{action_id}/rollback")
def rollback(action_id: int, body: DecisionIn, who=Depends(require_analyst)):
    return _decide(playbooks.rollback, action_id, who[0], body.note)


@app.get("/enforcement", dependencies=[Depends(require_key)])
def enforcement():
    return playbooks.enforcement_state()


@app.post("/phishing/score", dependencies=[Depends(require_key)])
def phishing_score(e: EmailIn, explain: bool = True):
    from soc.phishing import email_model as em
    d = e.model_dump()
    res = em.score_email(d)
    if explain:
        try:
            res["explanation"] = em.explain_for_employee(d, res)
        except Exception as ex:                      # the score still works if the LLM is down
            res["explanation"] = {"error": f"explanation unavailable: {type(ex).__name__}"}
    return res


@app.post("/phishing/report")
def phishing_report(e: EmailIn, label: int = Query(1, ge=0, le=1), who=Depends(require_analyst)):
    from soc.phishing import email_model as em
    return em.report_phishing(e.model_dump(), reporter=who[0], label=label)


@app.get("/audit", dependencies=[Depends(require_key)])
def audit(limit: int = Query(100, le=1000)):
    if not guard.AUDIT.exists():
        return []
    lines = guard.AUDIT.read_text(encoding="utf-8").splitlines()[-limit:]
    return [json.loads(l) for l in reversed(lines)]


# ---------------------------------------------------------------- React analyst app (web/)
# `npm run build` in web/ writes web/dist; FastAPI serves it at "/" on the same port as the API.
# The app uses hash routes (/#/incidents), so its pages never collide with the API's paths.
_WEB = config.ROOT / "web" / "dist"
if _WEB.exists():
    from fastapi.staticfiles import StaticFiles

    app.mount("/assets", StaticFiles(directory=_WEB / "assets"), name="web-assets")

    @app.get("/", include_in_schema=False)
    def web_index():
        return FileResponse(_WEB / "index.html")

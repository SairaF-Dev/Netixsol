"""PayRah SOC analyst app (Streamlit). Talks only to the Copilot API.

    streamlit run app/analyst_app.py
Env: API_URL (default http://localhost:8014), SOC_API_KEY.
"""
from __future__ import annotations

import json
import os

import httpx
import pandas as pd
import streamlit as st

API = os.getenv("API_URL", "http://localhost:8014")
KEY = os.getenv("SOC_API_KEY", "dev-key-change-me")
ANALYSTS = {"sara.analyst": "analyst", "omar.analyst": "analyst", "hina.lead": "senior"}

st.set_page_config(page_title="PayRah SOC Copilot", page_icon="🛡️", layout="wide")


def call(method: str, path: str, analyst: str | None = None, timeout: float = 300, **kw):
    h = {"X-API-Key": KEY} | ({"X-Analyst": analyst} if analyst else {})
    r = httpx.request(method, API + path, headers=h, timeout=timeout, **kw)
    if r.status_code >= 400:
        st.error(f"{r.status_code}: {r.json().get('detail', r.text) if 'json' in r.headers.get('content-type', '') else r.text}")
        return None
    return r.json() if "json" in r.headers.get("content-type", "") else r.content


SEV = {"critical": "🔴", "high": "🟠", "medium": "🟡", "low": "⚪"}
with st.sidebar:
    st.title("🛡️ PayRah SOC")
    me = st.selectbox("Signed in as", list(ANALYSTS), help="role comes from the server, not from here")
    st.caption(f"role: {ANALYSTS[me]}")
    page = st.radio("View", ["Live stream", "Incidents", "Playbooks", "Threat hunting", "Phishing check", "Audit log"])
    st.caption("Simulated data · every action is audited")

# ---------------------------------------------------------------- live stream
if page == "Live stream":
    st.header("Live security stream")
    mins = st.slider("Window (minutes)", 5, 240, 60)
    s = call("GET", f"/stats?minutes={mins}")
    if s:
        c = st.columns(6)
        for i, (k, v) in enumerate(s["totals"].items()):
            c[i].metric(k, f"{v:,}")
        c[4].metric("alerts in queue", s["alerts_in_queue"])
        c[5].metric("open incidents", s["open_incidents"])
        if s["series"]:
            df = pd.DataFrame(s["series"]).set_index("minute").fillna(0)
            st.area_chart(df)
            st.caption(f"average pipeline lag (Kafka → OpenSearch): {s['avg_pipeline_lag_ms'] or 0:,.0f} ms")
        else:
            st.info("No events ingested in this window. Start a replay: "
                    "`python -m soc.pipeline.producer --day 2026-11-24 --speed 600`")
    if st.button("Refresh"):
        st.rerun()

# ---------------------------------------------------------------- incidents
elif page == "Incidents":
    st.header("Incidents")
    incs = call("GET", "/incidents") or []
    if not incs:
        st.info("No incidents.")
    else:
        table = pd.DataFrame([{"id": i["incident_id"], "priority": i["priority"], "score": i["priority_score"],
                               "title": i["title"], "alerts": i["n_alerts"], "start": i["start"][:16]} for i in incs])
        st.dataframe(table, hide_index=True, width="stretch")
        iid = st.selectbox("Open incident", [i["incident_id"] for i in incs])
        inc = call("GET", f"/incidents/{iid}")
        if inc:
            st.subheader(f"{inc['priority']} · {inc['title']}")
            st.write(" → ".join(inc["tactics"]))
            kc = pd.DataFrame([{"time": k["time"][:19], "tactic": k["tactic"], "technique": k["technique"],
                                "rule": k["rule"], "score": k["score"], "why": k["explanation"]} for k in inc["kill_chain"]])
            st.dataframe(kc, hide_index=True, width="stretch")
            if st.button("🤖 Investigate with Copilot", type="primary"):
                with st.spinner("Copilot is investigating (read-only tools, every claim verified)…"):
                    res = call("POST", f"/incidents/{iid}/investigate", analyst=me, timeout=600)
                if res:
                    st.success(f"{len(res['proposals']['proposed'])} playbook(s) proposed for approval; "
                               f"{len(res['proposals']['refused_by_policy'])} refused by policy")
                    inc = call("GET", f"/incidents/{iid}")
            inv = inc.get("investigation")
            if inv:
                v = inv.get("verification", {})
                c = st.columns(4)
                c[0].metric("severity", inv.get("severity", "?"))
                c[1].metric("refs verified", f"{v.get('unique_refs_valid', 0)}/{v.get('unique_refs_cited', 0)}")
                c[2].metric("claims removed", len(v.get("unsupported_claims_removed", [])))
                c[3].metric("injections blocked", len(v.get("injections_blocked", [])))
                st.markdown(f"**Summary.** {inv.get('summary', '')}")
                for n in inv.get("security_notes", []):
                    st.warning(f"🛡️ {n}")
                st.markdown("**Timeline**")
                st.dataframe(pd.DataFrame([{"time": t["time"][:19], "what": t["description"],
                                            "evidence": ", ".join(t["evidence"][:2])} for t in inv.get("timeline", [])]),
                             hide_index=True, width="stretch")
                st.markdown("**ATT&CK**: " + ", ".join(f"[{m['technique_id']} {m['name']}]({m.get('url', '')})"
                                                      for m in inv.get("attack_mapping", [])))
                st.markdown("**Recommendations**")
                for r in inv.get("recommendations", []):
                    st.write(f"- `{r['playbook']}` → **{r['target']}**: {r.get('reason', '')}")
            cols = st.columns(3)
            for i, kind in enumerate(("technical", "executive", "regulatory")):
                data = call("GET", f"/incidents/{iid}/reports/{kind}.pdf")
                if data:
                    cols[i].download_button(f"⬇ {kind} report (PDF)", data, file_name=f"{iid}-{kind}.pdf")

# ---------------------------------------------------------------- playbooks
elif page == "Playbooks":
    st.header("Response playbooks")
    st.caption("The Copilot proposes. A human approves. Crown-jewel hosts need two approvals, one senior.")
    acts = call("GET", "/actions") or []
    for a in [x for x in acts if x["status"] == "proposed"]:
        with st.container(border=True):
            st.write(f"**#{a['id']} `{a['playbook']}` → {a['target']}** · incident {a['incident_id']} · "
                     f"approvals {len(a['approvals'])}/{a['approvals_needed']}")
            st.caption(a["reason"])
            c = st.columns([1, 1, 4])
            if c[0].button("Approve", key=f"ap{a['id']}"):
                if call("POST", f"/actions/{a['id']}/approve", analyst=me, json={"note": "approved in app"}):
                    st.rerun()
            if c[1].button("Reject", key=f"rj{a['id']}"):
                if call("POST", f"/actions/{a['id']}/reject", analyst=me, json={"note": "rejected in app"}):
                    st.rerun()
    st.subheader("Executed (can be rolled back)")
    for a in [x for x in acts if x["status"] == "executed"]:
        c = st.columns([5, 1])
        c[0].write(f"#{a['id']} `{a['playbook']}` → {a['target']} · by {', '.join(x['by'] for x in a['approvals'])}")
        if c[1].button("Roll back", key=f"rb{a['id']}"):
            if call("POST", f"/actions/{a['id']}/rollback", analyst=me, json={"note": "rolled back in app"}):
                st.rerun()
    st.subheader("Enforcement state (simulated)")
    st.json(call("GET", "/enforcement") or {})

# ---------------------------------------------------------------- hunting
elif page == "Threat hunting":
    st.header("Ask the data")
    q = st.text_input("Question (English or Roman Urdu)", "Is hafte naye countries se kitne failed logins hue?")
    if st.button("Hunt", type="primary"):
        r = call("POST", "/hunt", analyst=me, json={"question": q}, timeout=120)
        if r:
            if r["refused"]:
                st.warning(f"Refused: {r['why']}")
            else:
                ans = r["answer"]
                if isinstance(ans, list):
                    st.dataframe(pd.DataFrame(ans, columns=["value", "count"]), hide_index=True)
                else:
                    st.metric("Answer", f"{ans:,}" if isinstance(ans, (int, float)) else ans)
                with st.expander("How it was answered (validated spec → read-only query)"):
                    st.json(r["spec"]); st.json(r["query_dsl"])
                st.caption("Example events: " + ", ".join(r["evidence"]))

# ---------------------------------------------------------------- phishing
elif page == "Phishing check":
    st.header("Is this email phishing?")
    with st.form("mail"):
        sender = st.text_input("From", "it-support@payrah-secure.com")
        reply = st.text_input("Reply-To", "")
        subject = st.text_input("Subject", "Urgent: aap ka PayRah SSO password expire ho raha hai")
        body = st.text_area("Body", "Dear user, aap ka SSO password aaj expire ho jayega. Yahan verify karein: "
                                    "http://payrah-sso.account-verify.top/login")
        spf = st.selectbox("SPF", ["", "pass", "fail", "softfail", "none"])
        go = st.form_submit_button("Check", type="primary")
    email = {"sender": sender, "reply_to": reply or None, "subject": subject, "body": body, "spf": spf or None}
    if go:
        r = call("POST", "/phishing/score", json=email, timeout=120)
        if r:
            st.metric("Phishing score", f"{r['score']:.0%}", r["verdict"])
            ex = r.get("explanation", {})
            if "headline" in ex:
                st.info(f"**{ex['headline']}**\n\n" + "\n".join(f"- {w}" for w in ex.get("why", [])) +
                        f"\n\n**What to do:** {ex.get('what_to_do', '')}")
            with st.expander("Signals"):
                st.json({k: r[k] for k in ("signals", "header_flags", "url_red_flags", "top_terms")})
    if st.button("🚩 Report phishing (adds to blocklist and retrains)"):
        r = call("POST", "/phishing/report", analyst=me, json=email, timeout=600)
        if r:
            st.success(f"Thanks! Blocklisted: {r['blocklisted_domains'] or 'nothing new'}; model retrained "
                       f"with {r['feedback_examples']} report(s).")

# ---------------------------------------------------------------- audit
elif page == "Audit log":
    st.header("Audit log")
    rows = call("GET", "/audit?limit=300") or []
    df = pd.DataFrame(rows)
    if not df.empty:
        st.dataframe(df[[c for c in ("time", "actor", "action", "incident", "tool", "action_id", "target", "question",
                                     "injection_hits") if c in df.columns]], hide_index=True, width="stretch")

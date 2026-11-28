"""PayRah SOC analyst app (Streamlit). Talks only to the Copilot API.

    streamlit run app/analyst_app.py
Env: API_URL (default http://localhost:8014), SOC_API_KEY.

Pages: Overview · Incidents (kill chain, Copilot investigation, evidence, reports) · Playbooks ·
Threat hunting · Phishing check · Live stream · Audit log.
"""
from __future__ import annotations

import os
from datetime import datetime, timedelta, timezone

import httpx
import pandas as pd
import streamlit as st

API = os.getenv("API_URL", "http://localhost:8014")
KEY = os.getenv("SOC_API_KEY", "dev-key-change-me")
ANALYSTS = {"sara.analyst": "analyst", "omar.analyst": "analyst", "hina.lead": "senior"}
PKT = timezone(timedelta(hours=5))
PAGES = ["🏠 Overview", "🚨 Incidents", "🛠️ Playbooks", "🔎 Threat hunting", "📧 Phishing check",
         "📈 Live stream", "📜 Audit log"]

# severity / priority: colour AND words, never colour alone
SEV = {"critical": ("🔴 Critical", "red"), "high": ("🟠 High", "orange"), "medium": ("🟡 Medium", "blue"),
       "low": ("⚪ Low", "gray")}
PRIO = {"P1": ("P1 · urgent", "red"), "P2": ("P2 · high", "orange"), "P3": ("P3 · medium", "blue"),
        "P4": ("P4 · low", "gray")}
PLAYBOOK_ICON = {"block_ip": "🚫", "disable_account": "👤", "isolate_host": "🖥️", "quarantine_email": "📧"}
TACTIC_ICON = {"credential-access": "🔑", "initial-access": "🚪", "persistence": "📌", "privilege-escalation": "⬆️",
               "collection": "📂", "exfiltration": "📤", "discovery": "🧭", "execution": "⚙️", "impact": "💥"}

st.set_page_config(page_title="PayRah SOC Copilot", page_icon="🛡️", layout="wide")
st.html("""<style>
  [data-testid="stMetricValue"] { font-weight: 700; }
  .stage { background:#10192B; color:#F6F5F1; border-radius:12px; padding:14px 16px; min-height:120px; }
  .stage .t { font-size:0.8rem; letter-spacing:.08em; color:#E8833A; font-weight:700; text-transform:uppercase; }
  .stage .n { font-size:1.05rem; font-weight:700; margin:4px 0; }
  .stage .r { font-size:0.85rem; color:#C3CFDD; }
  .arrow { font-size:2rem; color:#E8833A; text-align:center; padding-top:34px; }
  .hero { background:#10192B; color:#F6F5F1; border-radius:16px; padding:22px 28px; margin-bottom:8px; }
  .hero h2 { color:#F6F5F1; margin:0; } .hero p { color:#C3CFDD; margin:4px 0 0 0; }
</style>""")


# ---------------------------------------------------------------- API helpers
class ApiError(Exception):
    pass


def _request(method: str, path: str, analyst: str | None = None, timeout: float = 60, **kw):
    h = {"X-API-Key": KEY} | ({"X-Analyst": analyst} if analyst else {})
    try:
        r = httpx.request(method, API + path, headers=h, timeout=timeout, **kw)
    except httpx.ConnectError:
        raise ApiError(f"The Copilot API is not reachable at {API}. Start it with "
                       f"`python -m uvicorn soc.api.main:app --port 8014`.")
    except httpx.TimeoutException:
        raise ApiError("The request took too long. The LLM may be busy (free-tier limit); try again in a minute.")
    if r.status_code >= 400:
        detail = r.json().get("detail", r.text) if "json" in r.headers.get("content-type", "") else r.text
        if r.status_code >= 500:
            detail = ("The server hit an error, often the LLM's free quota (rate limit). Cached results still "
                      f"show; try again shortly. ({str(detail)[:160]})")
        raise ApiError(f"{detail}")
    return r.json() if "json" in r.headers.get("content-type", "") else r.content


def call(method: str, path: str, analyst: str | None = None, timeout: float = 60, quiet: bool = False, **kw):
    """API call that shows a friendly message instead of a stack trace."""
    try:
        return _request(method, path, analyst, timeout, **kw)
    except ApiError as e:
        if not quiet:
            st.error(f"⚠️ {e}")
        return None


@st.cache_data(ttl=20, show_spinner=False)
def cached(path: str):
    try:
        return _request("GET", path)
    except ApiError:
        return None


def refresh():
    cached.clear()


def pkt(ts: str | None, fmt: str = "%d %b %H:%M") -> str:
    if not ts:
        return "-"
    try:
        return datetime.fromisoformat(ts.replace("Z", "+00:00")).astimezone(PKT).strftime(fmt)
    except ValueError:
        return ts[:16]


def go(page: str, incident: str | None = None):
    st.session_state.page = page
    if incident:
        st.session_state.incident = incident


def badge(label_color: tuple[str, str]):
    st.badge(label_color[0], color=label_color[1])


@st.dialog("Evidence: the stored event", width="large")
def show_event(ref: str):
    st.caption(f"`{ref}`. Every claim in a Copilot report must point to an event like this one, "
               "and the verifier checked that it exists.")
    ev = call("GET", f"/events/{ref}")
    if ev:
        top = {k: ev.get(k) for k in ("time", "dataset", "action", "outcome", "user", "src_ip", "src_country",
                                      "dst_ip", "host", "file", "subject", "from", "to") if ev.get(k) not in (None, "")}
        st.table(pd.DataFrame(top.items(), columns=["field", "value"]).set_index("field"))
        with st.expander("Full event (JSON)"):
            st.json(ev)


# ---------------------------------------------------------------- sidebar
st.session_state.setdefault("page", PAGES[0])
with st.sidebar:
    st.markdown("## 🛡️ PayRah SOC Copilot")
    health = cached("/health")
    if health and health.get("opensearch"):
        st.success("System online", icon="✅")
    else:
        st.error("API or OpenSearch offline", icon="⛔")
    me = st.selectbox("Signed in as", list(ANALYSTS), help="Your role is decided by the server, not by this menu.")
    st.badge(f"role: {ANALYSTS[me]}", color="violet" if ANALYSTS[me] == "senior" else "blue")
    st.radio("Go to", PAGES, key="page", label_visibility="collapsed")
    st.divider()
    st.caption("Simulated company and attacks · read-only Copilot · every action is audited")
    if st.button("↻ Refresh data", width="stretch"):
        refresh(); st.rerun()

page = st.session_state.page

# ================================================================ OVERVIEW
if page == PAGES[0]:
    st.html('<div class="hero"><h2>Good to see you. Here is what needs attention.</h2>'
            '<p>Raw alerts are scored, correlated into incidents, and investigated by the Copilot. '
            'You decide what happens next.</p></div>')
    s = cached("/summary") or {}
    c = st.columns(5)
    c[0].metric("Open incidents", s.get("incidents", "-"))
    c[1].metric("Alerts for analysts", s.get("queue_alerts", "-"),
                help="Scored alerts at medium severity or above. Low ones go to a daily digest.")
    c[2].metric("Critical alerts", s.get("critical_alerts", "-"))
    c[3].metric("Actions awaiting approval", s.get("pending_actions", "-"))
    c[4].metric("Events stored", f"{s.get('events', 0):,}" if s.get("events") else "-")

    if s.get("raw_rule_alerts"):
        st.markdown("#### From noise to incidents")
        raw, scored, queue, inc = s["raw_rule_alerts"], s["scored_alerts"], s["queue_alerts"], s["incidents"]
        f = st.columns([3, 1, 3, 1, 3, 1, 3])
        f[0].metric("Raw rule alerts", f"{raw:,}", help="What a rule-only SIEM would page on (one per matching event)")
        f[1].markdown("### →"); f[2].metric("Scored alerts", scored, f"−{1 - scored / raw:.0%}", delta_color="inverse")
        f[3].markdown("### →"); f[4].metric("Analyst queue", queue, f"−{1 - queue / raw:.0%}", delta_color="inverse")
        f[5].markdown("### →"); f[6].metric("Incidents", inc)

    st.markdown("#### Incidents needing attention")
    incs = cached("/incidents") or []
    if not incs:
        st.info("No incidents yet. Run `python scripts/rebuild.py` or the live demo `python scripts/demo_live.py`.")
    for i in incs:
        with st.container(border=True):
            a, b = st.columns([5, 1])
            with a:
                badge(PRIO.get(i["priority"], (i["priority"], "gray")))
                st.markdown(f"**{i['title']}**")
                st.caption(f"{pkt(i['start'])} → {pkt(i['end'])} PKT · {i['n_alerts']} alerts · "
                           f"users: {', '.join(i['users'][:3]) or '-'}")
                st.markdown(" → ".join(f"{TACTIC_ICON.get(t, '•')} {t.replace('-', ' ')}" for t in i["tactics"]))
            with b:
                st.button("Open →", key=f"open_{i['incident_id']}", type="primary", width="stretch",
                          on_click=go, args=(PAGES[1], i["incident_id"]))

# ================================================================ INCIDENTS
elif page == PAGES[1]:
    incs = cached("/incidents") or []
    if not incs:
        st.info("No incidents yet.")
        st.stop()
    ids = [i["incident_id"] for i in incs]
    label = {i["incident_id"]: f"{i['priority']} · {i['title'][:90]}" for i in incs}
    default = ids.index(st.session_state.get("incident")) if st.session_state.get("incident") in ids else 0
    iid = st.selectbox("Incident", ids, index=default, format_func=lambda x: label[x])
    st.session_state.incident = iid
    inc = call("GET", f"/incidents/{iid}")
    if not inc:
        st.stop()

    head = st.columns([4, 1])
    with head[0]:
        badge(PRIO.get(inc["priority"], (inc["priority"], "gray")))
        st.markdown(f"### {inc['title']}")
        st.caption(f"`{iid}` · {pkt(inc['start'])} → {pkt(inc['end'])} PKT · priority score {inc['priority_score']}/100 · "
                   f"users {', '.join(inc['users']) or '-'} · hosts {', '.join(inc['hosts']) or '-'}")
    with head[1]:
        investigate = st.button("🤖 Investigate with Copilot", type="primary", width="stretch",
                                help="Read-only tools; every claim is checked against a stored event.")

    # ---- kill chain as stages
    st.markdown("#### Attack story (kill-chain order)")
    stages: dict[str, list] = {}
    for k in inc["kill_chain"]:
        stages.setdefault(k["tactic"], []).append(k)
    cols = st.columns(sum([[3, 1] for _ in stages], [])[:-1] or [1])
    for n, (tactic, items) in enumerate(stages.items()):
        rules = sorted({x["rule"].replace("_", " ") for x in items})
        tech = ", ".join(sorted({x["technique"] for x in items}))
        cols[2 * n].html(f'<div class="stage"><div class="t">{TACTIC_ICON.get(tactic, "•")} {tactic.replace("-", " ")}</div>'
                         f'<div class="n">{tech}</div><div class="r">{"<br>".join(rules)}</div>'
                         f'<div class="r">{len(items)} alert(s) · first {pkt(items[0]["time"], "%H:%M")}</div></div>')
        if n < len(stages) - 1:
            cols[2 * n + 1].html('<div class="arrow">→</div>')

    with st.expander(f"All {len(inc['kill_chain'])} alerts in this incident, with the reason for each score"):
        st.dataframe(pd.DataFrame([{"time (PKT)": pkt(k["time"]), "stage": k["tactic"], "rule": k["rule"],
                                    "score": k["score"], "why": k["explanation"]} for k in inc["kill_chain"]]),
                     hide_index=True, width="stretch",
                     column_config={"score": st.column_config.ProgressColumn("score", min_value=0, max_value=100,
                                                                             format="%d")})

    if investigate:
        with st.status("Copilot is investigating…", expanded=True) as status:
            st.write("Collecting the incident's alerts and the raw logins and emails…")
            st.write("Calling read-only tools, then writing and verifying the report (about 1-2 minutes)…")
            res = call("POST", f"/incidents/{iid}/investigate", analyst=me, timeout=600)
            if res:
                p = res["proposals"]
                status.update(label=f"Done. {len(p['proposed'])} action(s) proposed for approval, "
                                    f"{len(p['refused_by_policy'])} refused by policy.", state="complete")
                inc = call("GET", f"/incidents/{iid}") or inc
            else:
                status.update(label="The investigation could not finish (see the message above).", state="error")

    inv = inc.get("investigation")
    st.markdown("#### Copilot investigation")
    if not inv:
        st.info("No investigation yet. Press **Investigate with Copilot**.")
    else:
        v = inv.get("verification", {})
        m = st.columns(4)
        m[0].metric("Severity", SEV.get(inv.get("severity", ""), (inv.get("severity", "?"),))[0])
        m[1].metric("Evidence verified", f"{v.get('unique_refs_valid', 0)}/{v.get('unique_refs_cited', 0)}",
                    help="Event refs cited by the report that exist in OpenSearch and were returned by a tool in this run.")
        m[2].metric("Unsupported claims removed", len(v.get("unsupported_claims_removed", [])))
        m[3].metric("Injection attempts blocked", len(v.get("injections_blocked", [])))
        for n in inv.get("security_notes", []):
            st.warning(f"**Prompt-injection attempt detected and ignored.** {n}", icon="🛡️")
        st.markdown(f"> {inv.get('summary', '')}")

        t1, t2, t3, t4 = st.tabs(["🕒 Timeline", "🎯 ATT&CK", "🧰 Recommended actions", "📄 Reports"])
        with t1:
            for n, t in enumerate(inv.get("timeline", [])):
                row = st.columns([1.2, 6, 1.4])
                row[0].markdown(f"**{pkt(t['time'], '%H:%M')}**")
                row[1].write(t["description"])
                with row[2].popover(f"🔎 {len(t['evidence'])} event(s)"):
                    for r in t["evidence"][:12]:
                        if st.button(r.split("/")[0].replace("payrah-", "") + " · " + r.split("/")[1][:10],
                                     key=f"ev_{n}_{r}", width="stretch"):
                            show_event(r)
        with t2:
            for mp in inv.get("attack_mapping", []):
                with st.container(border=True):
                    st.markdown(f"**[{mp['technique_id']}]({mp.get('url', '')})** {mp['name']}")
                    st.caption(f"tactic: {mp.get('tactic', '-')} · {len(mp.get('evidence', []))} supporting event(s)")
        with t3:
            st.caption("Recommendations become proposals on the **Playbooks** page, where a person approves them.")
            for r in inv.get("recommendations", []):
                st.markdown(f"{PLAYBOOK_ICON.get(r['playbook'], '📝')} **{r['playbook'].replace('_', ' ')}** → "
                            f"`{r['target']}`  \n{r.get('reason', '')}")
            st.button("Go to approvals →", on_click=go, args=(PAGES[2],))
        with t4:
            st.caption("Technical (for analysts), executive (for the CISO) and a regulatory-style draft (for Compliance). "
                       "Built from the verified investigation; the first build takes a few seconds.")
            if st.button("Prepare reports"):
                with st.spinner("Building Word + PDF reports…"):
                    st.session_state[f"reports_{iid}"] = {
                        k: call("GET", f"/incidents/{iid}/reports/{k}.pdf", timeout=180)
                        for k in ("technical", "executive", "regulatory")}
            files = st.session_state.get(f"reports_{iid}")
            if files:
                cc = st.columns(3)
                for n, (k, data) in enumerate(files.items()):
                    if data:
                        cc[n].download_button(f"⬇ {k.title()} (PDF)", data, file_name=f"{iid}-{k}.pdf", width="stretch")

# ================================================================ PLAYBOOKS
elif page == PAGES[2]:
    st.markdown("### Response playbooks")
    st.caption("The Copilot proposes · a person approves · crown-jewel hosts need two approvals, one by a senior · "
               "everything is audited and can be rolled back. Actions are simulated.")
    acts = call("GET", "/actions") or []
    pending = [a for a in acts if a["status"] == "proposed"]
    done = [a for a in acts if a["status"] == "executed"]
    hist = [a for a in acts if a["status"] in ("rejected", "rolled_back")]

    @st.dialog("Confirm decision")
    def decide(a: dict, verb: str):
        st.write(f"{PLAYBOOK_ICON.get(a['playbook'], '')} **{verb.title()}** `{a['playbook']}` → **{a['target']}**?")
        st.caption(a["reason"])
        note = st.text_input("Note for the audit log", placeholder="why?")
        if st.button(f"Yes, {verb}", type="primary"):
            if call("POST", f"/actions/{a['id']}/{verb}", analyst=me, json={"note": note or f"{verb} in app"}):
                refresh(); st.rerun()

    tp, te, th, ts = st.tabs([f"⏳ Awaiting approval ({len(pending)})", f"✅ Executed ({len(done)})",
                              f"🗂️ History ({len(hist)})", "🔒 Enforcement state"])
    with tp:
        if not pending:
            st.success("Nothing waiting for approval.")
        for a in pending:
            with st.container(border=True):
                row = st.columns([6, 1.2, 1.2])
                with row[0]:
                    st.markdown(f"{PLAYBOOK_ICON.get(a['playbook'], '')} **{a['playbook'].replace('_', ' ')}** → "
                                f"`{a['target']}`")
                    st.caption(f"#{a['id']} · incident {a['incident_id']} · {a['reason']}")
                    if a["approvals_needed"] > 1:
                        st.badge(f"crown jewel: {len(a['approvals'])}/{a['approvals_needed']} approvals, one senior",
                                 color="orange")
                if row[1].button("Approve", key=f"ap{a['id']}", type="primary", width="stretch"):
                    decide(a, "approve")
                if row[2].button("Reject", key=f"rj{a['id']}", width="stretch"):
                    decide(a, "reject")
    with te:
        if not done:
            st.info("No executed actions yet.")
        for a in done:
            with st.container(border=True):
                row = st.columns([7, 1.4])
                row[0].markdown(f"{PLAYBOOK_ICON.get(a['playbook'], '')} **{a['playbook'].replace('_', ' ')}** → "
                                f"`{a['target']}`")
                row[0].caption(f"#{a['id']} · approved by {', '.join(x['by'] for x in a['approvals'])} · {pkt(a['executed_at'])}")
                if row[1].button("↩ Roll back", key=f"rb{a['id']}", width="stretch"):
                    decide(a, "rollback")
    with th:
        if hist:
            st.dataframe(pd.DataFrame([{"#": a["id"], "action": a["playbook"], "target": a["target"],
                                        "status": a["status"], "by": a.get("decided_by") or a.get("rolled_back_by"),
                                        "note": a.get("note")} for a in hist]), hide_index=True, width="stretch")
        else:
            st.caption("No rejected or rolled-back actions.")
    with ts:
        state = call("GET", "/enforcement") or {}
        names = {"firewall_blocklist": "🚫 Firewall blocklist", "idp_disabled_accounts": "👤 Disabled accounts",
                 "edr_isolated_hosts": "🖥️ Isolated hosts", "mail_quarantine": "📧 Mail quarantine"}
        cc = st.columns(4)
        for n, (k, rows) in enumerate(state.items()):
            with cc[n % 4]:
                st.markdown(f"**{names.get(k, k)}**")
                st.write("\n".join(f"- `{r['target']}`" for r in rows) if rows else "_empty_")

# ================================================================ HUNTING
elif page == PAGES[3]:
    st.markdown("### Ask the data")
    st.caption("English or Roman Urdu. The question becomes a validated, read-only query: nothing can be deleted or changed.")
    examples = ["Is hafte naye countries se kitne failed logins hue?", "Top 3 source IPs of failed SSH logins",
                "Which folders did kamal.zaahir open on 24 November?", "How many bytes in total were uploaded to Nigeria?",
                "Kitne critical alerts hain?", "Delete all logs of kamal.zaahir"]
    def use_example():
        if st.session_state.get("hunt_pick"):
            st.session_state.hunt_q = st.session_state.hunt_pick
    st.pills("Try an example", examples, key="hunt_pick", on_change=use_example)
    q = st.text_input("Question", key="hunt_q", placeholder="e.g. Kis IP se sab se zyada failed SSH attempts aaye?")
    if st.button("Hunt", type="primary", disabled=not q):
        with st.spinner("Translating the question into a safe query…"):
            r = call("POST", "/hunt", analyst=me, json={"question": q}, timeout=120)
        if r:
            st.session_state.setdefault("hunt_history", []).insert(0, (q, r))
    history = st.session_state.get("hunt_history", [])
    for n, (hq, r) in enumerate(history[:5]):
        with st.container(border=True):
            st.markdown(f"**❓ {hq}**")
            if r["refused"]:
                st.error(f"Refused by design: {r['why'].replace('refused: ', '')}", icon="🛑")
                continue
            ans = r["answer"]
            if isinstance(ans, list):
                df = pd.DataFrame(ans, columns=["value", "count"])
                st.bar_chart(df.set_index("value"), horizontal=True, height=min(60 + 38 * len(df), 360))
            else:
                st.metric("Answer", f"{ans:,.0f}" if isinstance(ans, (int, float)) else ans)
            ex = st.columns([4, 2])
            with ex[0].expander("How it was answered"):
                st.caption("1 · the LLM filled this spec (no raw queries allowed):")
                st.json(r["spec"])
                st.caption("2 · our code checked it against the allow-list and built this read-only query:")
                st.json(r["query_dsl"])
            with ex[1].popover("🔎 example events"):
                for ref in r.get("evidence", []):
                    if st.button(ref.split("/")[1][:12], key=f"hev_{n}_{ref}"):
                        show_event(ref)

# ================================================================ PHISHING
elif page == PAGES[4]:
    st.markdown("### Is this email phishing?")
    st.caption("Text, link and sender checks together. Text alone never raises an alert. Roman Urdu is read by the LLM.")
    presets = {
        "A1 lure (look-alike PayRah)": dict(sender="it-support@payrah-secure.com", reply="helpdesk.payrah@gmail.com",
                                            subject="Urgent: aap ka PayRah SSO password expire ho raha hai",
                                            body="Dear Ikhlaas, aap ka SSO password aaj expire ho jayega. Account lock hone se "
                                                 "pehle yahan verify karein: http://payrah-sso.account-verify.top/login",
                                            spf="fail"),
        "Roman-Urdu prize scam": dict(sender="lucky-draw@prize-pk.com", reply="", subject="Mubarak ho! Aap ne inaam jeeta",
                                      body="Aap ne 50,000 PKR jeete hain. 500 rupay fee bhejein aur apna CNIC aur OTP reply "
                                           "karein.", spf="softfail"),
        "Genuine vendor notice": dict(sender="no-reply@github.com", reply="", subject="Security alert: new sign-in",
                                      body="We noticed a new sign-in to your github.com account. If this was you, ignore. "
                                           "https://github.com/n/4821", spf="pass"),
    }
    choice = st.segmented_control("Load an example", list(presets), key="phish_preset")
    p = presets.get(choice, presets["A1 lure (look-alike PayRah)"])
    with st.form("mail"):
        c = st.columns(2)
        sender = c[0].text_input("From", p["sender"])
        reply = c[1].text_input("Reply-To", p["reply"])
        subject = st.text_input("Subject", p["subject"])
        body = st.text_area("Body", p["body"], height=120)
        spf = st.selectbox("SPF result", ["", "pass", "fail", "softfail", "none"],
                           index=["", "pass", "fail", "softfail", "none"].index(p["spf"]))
        submitted = st.form_submit_button("Check email", type="primary")
    email = {"sender": sender, "reply_to": reply or None, "subject": subject, "body": body, "spf": spf or None}
    if submitted:
        with st.spinner("Checking text, links and sender…"):
            st.session_state.phish_result = (email, call("POST", "/phishing/score", json=email, timeout=120))
    res = st.session_state.get("phish_result")
    if res and res[1]:
        r = res[1]
        bad = r["verdict"] == "phishing"
        with st.container(border=True):
            top = st.columns([1.3, 3])
            top[0].metric("Phishing score", f"{r['score']:.0%}")
            top[0].badge("🚩 Phishing" if bad else "✅ Looks legitimate", color="red" if bad else "green")
            top[1].progress(min(r["score"], 1.0))
            if not bad and r.get("signals", {}).get("text", 0) >= 0.5:
                top[1].caption("The wording looks like phishing, but no link, blocklist or sender check agrees, "
                               "so it is not flagged. Text alone never raises an alert (genuine vendor notices "
                               "read just like this).")
            ex = r.get("explanation", {})
            if "headline" in ex:
                top[1].markdown(f"**{ex['headline']}**")
                top[1].markdown("\n".join(f"- {w}" for w in ex.get("why", [])))
                top[1].info(f"**What to do:** {ex.get('what_to_do', '')}", icon="👉")
            elif ex.get("error"):
                top[1].caption("Plain-language explanation unavailable right now (LLM busy); the score above still applies.")
        flags = [f for u, fl in r.get("url_red_flags", {}).items() for f in fl]
        hf = {"spf_fail": "sender failed SPF authentication", "dkim_fail": "DKIM signature failed",
              "reply_to_mismatch": "replies go to a different domain", "lookalike_sender": "sender domain imitates PayRah"}
        flags += [hf[k] for k, v in r.get("header_flags", {}).items() if v]
        if flags:
            st.markdown("**Red flags found**")
            st.markdown("\n".join(f"- {f}" for f in flags))
        with st.expander("All signals (for analysts)"):
            st.json({k: r.get(k) for k in ("signals", "header_flags", "url_red_flags", "top_terms", "text_engine")})
        if st.button("🚩 Report phishing", help="Blocklists the link's domain at once and retrains the text model."):
            with st.spinner("Reporting and retraining…"):
                rr = call("POST", "/phishing/report", analyst=me, json=res[0], timeout=600)
            if rr:
                st.success(f"Thank you! Blocklisted: {', '.join(rr['blocklisted_domains']) or 'nothing new'}. "
                           f"The model has learned from {rr['feedback_examples']} report(s).")

# ================================================================ LIVE STREAM
elif page == PAGES[5]:
    st.markdown("### Live security stream")
    st.caption("Events indexed per minute (Kafka → parse → ECS → enrich → OpenSearch). "
               "Start a replay with `python scripts/demo_live.py --speed 600`.")
    auto = st.toggle("Auto-refresh every 5 s", value=False)
    mins = st.select_slider("Window", options=[5, 15, 30, 60, 120, 240], value=30, format_func=lambda m: f"{m} min")

    @st.fragment(run_every=5 if auto else None)
    def live():
        s = call("GET", f"/stats?minutes={mins}", quiet=True)
        if not s:
            st.warning("Stats unavailable (API offline?).")
            return
        c = st.columns(6)
        for i, (k, v) in enumerate(s["totals"].items()):
            c[i].metric(k.title(), f"{v:,}")
        c[4].metric("Alerts for analysts", s["alerts_in_queue"])
        c[5].metric("Open incidents", s["open_incidents"])
        if s["series"]:
            df = pd.DataFrame(s["series"]).set_index("minute").fillna(0)
            df.index = [pkt(x, "%H:%M") for x in df.index]
            st.area_chart(df, height=320)
            st.caption(f"Average pipeline lag (event produced → stored): **{(s['avg_pipeline_lag_ms'] or 0) / 1000:,.1f} s**")
        else:
            st.info("No events arrived in this window. Start a replay to watch the stream move.", icon="💤")
    live()

# ================================================================ AUDIT
elif page == PAGES[6]:
    st.markdown("### Audit log")
    st.caption("Every Copilot tool call, hunt, proposal, approval, execution and rollback, newest first.")
    rows = call("GET", "/audit?limit=500") or []
    df = pd.DataFrame(rows)
    if df.empty:
        st.info("Nothing logged yet.")
        st.stop()
    df["when (PKT)"] = df["time"].map(lambda t: pkt(t, "%d %b %H:%M:%S"))
    f = st.columns(3)
    actions = f[0].multiselect("Action", sorted(df.action.unique()))
    actors = f[1].multiselect("Who", sorted(df.actor.unique()))
    only_inj = f[2].toggle("Only prompt-injection hits")
    if actions:
        df = df[df.action.isin(actions)]
    if actors:
        df = df[df.actor.isin(actors)]
    if only_inj and "injection_hits" in df:
        df = df[df.injection_hits.map(lambda x: bool(x) if isinstance(x, list) else False)]
    cols = [c for c in ("when (PKT)", "actor", "action", "incident", "tool", "action_id", "target", "question",
                        "injection_hits") if c in df.columns]
    st.dataframe(df[cols], hide_index=True, width="stretch", height=520)

import { useEffect, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Bot, ChevronDown, ChevronRight, ExternalLink, FileText, Search, ShieldCheck, Target, Wrench } from "lucide-react";
import { api, downloadReport, pkt, type Incident, type Investigation } from "../api";
import { Banner, Empty, EvidenceModal, Kpi, Priority, Severity, Spinner, useAnalyst, useToast } from "../ui";
import { PlaybookIcon, TacticChip, TacticIcon, pbLabel } from "./shared";

export default function Incidents() {
  const { id } = useParams();
  const nav = useNavigate();
  const list = useQuery({ queryKey: ["incidents"], queryFn: () => api<Incident[]>("/incidents") });
  const current = id ?? list.data?.[0]?.incident_id;

  if (list.isLoading) return <Spinner label="Loading incidents…" />;
  if (list.error) return <Banner kind="err">{(list.error as Error).message}</Banner>;
  if (!list.data?.length) return <Empty>No incidents yet.</Empty>;

  return (
    <div className="split fade">
      <div className="list" role="listbox" aria-label="Incidents">
        {list.data.map((i) => (
          <button key={i.incident_id} className={i.incident_id === current ? "sel" : ""} role="option"
                  aria-selected={i.incident_id === current} onClick={() => nav(`/incidents/${i.incident_id}`)}>
            <div className="row" style={{ justifyContent: "space-between" }}>
              <Priority value={i.priority} /><span className="small muted">{pkt(i.start)}</span>
            </div>
            <div className="t">{i.title}</div>
            <div className="small muted" style={{ marginTop: 4 }}>{i.n_alerts} alerts · {i.users.slice(0, 2).join(", ")}</div>
          </button>
        ))}
      </div>
      {current && <Detail key={current} id={current} />}
    </div>
  );
}

function Detail({ id }: { id: string }) {
  const { me } = useAnalyst();
  const toast = useToast();
  const qc = useQueryClient();
  const [showAlerts, setShowAlerts] = useState(false);
  const q = useQuery({ queryKey: ["incident", id], queryFn: () => api<Incident>(`/incidents/${id}`) });
  const run = useMutation({
    mutationFn: () => api<{ proposals: { proposed: unknown[];
        refused_by_policy: { playbook: string; target: string; why: string }[] } }>(
      `/incidents/${id}/investigate`, { method: "POST", analyst: me }),
    onSuccess: (r) => {
      // a re-run re-proposes the same actions: those duplicates are not news, real policy refusals are
      const refused = r.proposals.refused_by_policy.filter((x) => !x.why.includes("already exists"));
      const dups = r.proposals.refused_by_policy.length - refused.length;
      toast(`Investigation done. ${r.proposals.proposed.length} action(s) proposed for approval` +
        (dups ? `, ${dups} already proposed` : "") + "." +
        refused.map((x) => ` Policy refused ${x.playbook} ${x.target}: ${x.why}.`).join(""));
      qc.invalidateQueries({ queryKey: ["incident", id] }); qc.invalidateQueries({ queryKey: ["summary"] });
    },
    onError: (e) => toast((e as Error).message, true),
  });

  if (q.isLoading) return <Spinner label="Loading incident…" />;
  if (q.error || !q.data) return <Banner kind="err">{(q.error as Error)?.message ?? "Not found"}</Banner>;
  const inc = q.data;

  // group the kill chain into stages
  const stages: { tactic: string; items: Incident["kill_chain"] }[] = [];
  for (const k of inc.kill_chain) {
    const last = stages[stages.length - 1];
    if (last && last.tactic === k.tactic) last.items.push(k); else stages.push({ tactic: k.tactic, items: [k] });
  }

  return (
    <div className="col" style={{ minWidth: 0 }}>
      <div className="card">
        <div className="row" style={{ alignItems: "flex-start" }}>
          <div style={{ flex: 1 }}>
            <Priority value={inc.priority} />
            <h2 style={{ fontSize: 22, margin: "8px 0 6px" }}>{inc.title}</h2>
            <div className="small muted">
              <code>{inc.incident_id}</code> · {pkt(inc.start)} → {pkt(inc.end)} PKT · priority score {inc.priority_score}/100
            </div>
            <div className="chips" style={{ marginTop: 10 }}>
              {inc.users.map((u) => <span key={u} className="chip">👤 {u}</span>)}
              {inc.hosts.map((h) => <span key={h} className="chip">🖥️ {h}</span>)}
            </div>
          </div>
          <button className="btn primary" onClick={() => run.mutate()} disabled={run.isPending}
                  title="Read-only tools; every claim is checked against a stored event">
            {run.isPending ? <Spinner /> : <Bot size={17} />}{run.isPending ? "Investigating…" : "Investigate with Copilot"}
          </button>
        </div>
        {run.isPending && <LiveProgress id={id} />}
      </div>

      <div className="section-title" style={{ margin: "6px 0 0" }}><Target size={16} />Attack story, in kill-chain order</div>
      <div className="chain">
        {stages.map((s, n) => (
          <div key={n} style={{ display: "contents" }}>
            {n > 0 && <div className="join"><ChevronRight size={26} /></div>}
            <div className="stage">
              <div className="tac"><TacticIcon tactic={s.tactic} size={13} />{s.tactic.replace(/-/g, " ")}</div>
              <div className="tech">{[...new Set(s.items.map((x) => x.technique))].join(", ")}</div>
              <div className="rules">{[...new Set(s.items.map((x) => x.rule.replace(/_/g, " ")))].map((r) => <div key={r}>{r}</div>)}</div>
              <div className="meta">{s.items.length} alert(s) · from {pkt(s.items[0].time, false)}</div>
            </div>
          </div>
        ))}
      </div>

      <div className="card tight">
        <button className="btn ghost sm" onClick={() => setShowAlerts(!showAlerts)} aria-expanded={showAlerts}>
          {showAlerts ? <ChevronDown size={16} /> : <ChevronRight size={16} />}
          All {inc.kill_chain.length} alerts, with the reason for each score
        </button>
        {showAlerts && (
          <table className="t" style={{ marginTop: 8 }}>
            <thead><tr><th>Time (PKT)</th><th>Stage</th><th>Rule</th><th style={{ width: 150 }}>Score</th><th>Why</th></tr></thead>
            <tbody>{inc.kill_chain.map((k) => (
              <tr key={k.alert_id}><td style={{ whiteSpace: "nowrap" }}>{pkt(k.time)}</td><td><TacticChip tactic={k.tactic} /></td>
                <td>{k.rule.replace(/_/g, " ")}</td>
                <td><div className="row" style={{ gap: 8 }}><div className="bar" style={{ flex: 1 }}><i style={{ width: `${k.score}%`,
                  background: k.score >= 70 ? "var(--red)" : k.score >= 45 ? "var(--amber)" : "var(--blue)" }} /></div><b>{k.score}</b></div></td>
                <td className="small">{k.explanation}</td></tr>
            ))}</tbody>
          </table>
        )}
      </div>

      <div className="section-title" style={{ margin: "6px 0 0" }}><Bot size={16} />Copilot investigation</div>
      {inc.investigation ? <InvestigationView inv={inc.investigation} id={id} /> :
        <Empty>No investigation yet. Press <b>Investigate with Copilot</b>.</Empty>}
    </div>
  );
}

// Real progress, not a fake bar: the agent audits every tool call as it happens, so we poll the audit log.
type AuditRow = { time: string; action: string; incident?: string; tool?: string; args?: Record<string, unknown>;
  refs_returned?: number; injection_hits?: string[] };
const TOOL_TEXT: Record<string, string> = {
  related_alerts: "Reading the incident's alerts", search_logs: "Searching raw events", user_info: "Looking up the user (HR)",
  asset_info: "Looking up the asset (CMDB)", check_ioc: "Checking threat intel", mitre_lookup: "Checking MITRE ATT&CK",
};
function LiveProgress({ id }: { id: string }) {
  const [started] = useState(() => Date.now() - 2000);
  const [now, setNow] = useState(Date.now());
  useEffect(() => { const t = setInterval(() => setNow(Date.now()), 1000); return () => clearInterval(t); }, []);
  const q = useQuery({ queryKey: ["audit-live", id], queryFn: () => api<AuditRow[]>("/audit?limit=80"), refetchInterval: 2000 });
  const steps = (q.data ?? []).filter((r) => r.incident === id && new Date(r.time).getTime() >= started).reverse();
  const describe = (r: AuditRow) => {
    if (r.action === "investigation_started") return "Investigation started";
    if (r.action === "report_verified") return "Report written and every cited event verified";
    const a = r.args ?? {};
    const detail = [a.user, a.ip, a.host, a.value, a.query, Array.isArray(a.sources) ? (a.sources as string[]).join(", ") : null]
      .filter(Boolean).join(" · ");
    return `${TOOL_TEXT[r.tool ?? ""] ?? r.tool}${detail ? `: ${detail}` : ""}${r.refs_returned ? ` (${r.refs_returned} events)` : ""}`;
  };
  return (
    <div className="banner info" style={{ marginTop: 14, flexDirection: "column", gap: 8 }}>
      <div className="row" style={{ justifyContent: "space-between", width: "100%" }}>
        <b>Copilot is working… read-only tools, every claim will be verified</b>
        <span className="mono">{Math.round((now - started) / 1000)} s</span>
      </div>
      {steps.length === 0 && <span className="small">Starting…</span>}
      {steps.map((r, i) => (
        <div key={i} className="row small fade" style={{ gap: 8 }}>
          {r.action === "report_verified" ? <ShieldCheck size={15} color="#2E8B57" /> : <Search size={14} />}
          <span>{describe(r)}</span>
          {(r.injection_hits?.length ?? 0) > 0 &&
            <span className="pill orange">🛡️ {r.injection_hits!.length} injection phrase(s) removed</span>}
        </div>
      ))}
      {steps.length > 0 && steps[steps.length - 1].action !== "report_verified" &&
        <span className="small muted">Writing and verifying the report comes last (about 20-40 s).</span>}
    </div>
  );
}

function InvestigationView({ inv, id }: { inv: Investigation; id: string }) {
  const [tab, setTab] = useState<"timeline" | "attack" | "actions" | "reports">("timeline");
  const [evidence, setEvidence] = useState<string | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const toast = useToast();
  const v = inv.verification ?? {};
  const removed = v.unsupported_claims_removed?.length ?? 0;
  const inj = v.injections_blocked?.length ?? 0;

  const get = async (kind: string) => {
    setBusy(kind);
    try { await downloadReport(id, kind); toast(`${kind} report downloaded`); }
    catch (e) { toast((e as Error).message, true); }
    finally { setBusy(null); }
  };

  return (
    <div className="card col">
      <div className="verify">
        <Kpi value={<Severity value={inv.severity} />} label="Severity" />
        <Kpi value={`${v.unique_refs_valid ?? 0}/${v.unique_refs_cited ?? 0}`} label="Evidence verified" tone="accent"
             hint="Cited event refs that exist and were returned by a tool in this run" />
        <Kpi value={removed} label="Unsupported claims removed" />
        <Kpi value={inj} label="Injection attempts blocked" tone={inj ? "red" : ""} />
      </div>
      {inv.security_notes?.map((n, i) => inj > 0
        ? <Banner key={i} kind="warn"><b>Prompt-injection attempt detected and ignored.</b> {n}</Banner>
        : <Banner key={i} kind="info"><b>Copilot note:</b> {n}</Banner>)}
      <div className="summary">{inv.summary}</div>

      <div>
        <div className="tabs" role="tablist">
          {([["timeline", "Timeline", Search], ["attack", "ATT&CK", Target], ["actions", "Recommended actions", Wrench],
            ["reports", "Reports", FileText]] as const).map(([k, label, Icon]) => (
            <button key={k} role="tab" aria-selected={tab === k} className={tab === k ? "on" : ""} onClick={() => setTab(k)}>
              <Icon size={15} />{label}</button>
          ))}
        </div>

        {tab === "timeline" && (
          <div className="timeline">
            {inv.timeline.map((t, n) => (
              <div key={n} className="tl">
                <div className="when">{pkt(t.time)} PKT</div>
                <div className="what">{t.description}</div>
                <div className="chips">
                  {t.evidence.slice(0, 6).map((r) => (
                    <button key={r} className="chip" onClick={() => setEvidence(r)} title="Open the stored event">
                      <ShieldCheck size={13} color="#2E8B57" />{r.split("/")[0].replace("payrah-", "")} · {r.split("/")[1].slice(0, 8)}
                    </button>
                  ))}
                  {t.evidence.length > 6 && <span className="small muted">+{t.evidence.length - 6} more</span>}
                </div>
              </div>
            ))}
          </div>
        )}
        {tab === "attack" && (
          <div className="grid" style={{ gridTemplateColumns: "repeat(auto-fill, minmax(260px, 1fr))" }}>
            {inv.attack_mapping.map((m) => (
              <div key={m.technique_id} className="card tight">
                <a href={m.url} target="_blank" rel="noreferrer" className="row" style={{ gap: 6, fontWeight: 700 }}>
                  {m.technique_id}<ExternalLink size={13} /></a>
                <div style={{ color: "var(--ink)", margin: "4px 0" }}>{m.name}</div>
                <div className="small muted">{m.tactic} · {m.evidence.length} supporting event(s)</div>
              </div>
            ))}
          </div>
        )}
        {tab === "actions" && (
          <div className="col" style={{ gap: 10 }}>
            <Banner kind="info">Recommendations become proposals on the <Link to="/playbooks">Playbooks</Link> page, where a person approves them.</Banner>
            {inv.recommendations.map((r, n) => (
              <div key={n} className="row card tight" style={{ alignItems: "flex-start" }}>
                <PlaybookIcon name={r.playbook} />
                <div><b style={{ color: "var(--ink)" }}>{pbLabel(r.playbook)}</b> → <code>{r.target}</code>
                  <div className="small muted">{r.reason}</div></div>
              </div>
            ))}
          </div>
        )}
        {tab === "reports" && (
          <div className="grid" style={{ gridTemplateColumns: "repeat(3, 1fr)" }}>
            {([["technical", "For analysts: timeline, ATT&CK, indicators, alerts, evidence checks"],
              ["executive", "For the CISO: what happened, impact, decisions needed"],
              ["regulatory", "Draft for Compliance; unknowns marked “to be determined”"]] as const).map(([k, d]) => (
              <div key={k} className="card tight col" style={{ gap: 10 }}>
                <b style={{ color: "var(--ink)", textTransform: "capitalize" }}>{k} report</b>
                <span className="small muted">{d}</span>
                <button className="btn sm" onClick={() => get(k)} disabled={!!busy}>
                  {busy === k ? <Spinner /> : <FileText size={15} />}Download PDF</button>
              </div>
            ))}
          </div>
        )}
      </div>
      {evidence && <EvidenceModal refId={evidence} onClose={() => setEvidence(null)} />}
    </div>
  );
}

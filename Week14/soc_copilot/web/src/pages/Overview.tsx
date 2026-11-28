import { Link } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { ArrowRight, ChevronRight, ShieldAlert } from "lucide-react";
import { api, pkt, type Incident, type Summary } from "../api";
import { Banner, Empty, Kpi, Priority, Spinner } from "../ui";
import { TacticChip } from "./shared";

export default function Overview() {
  const s = useQuery({ queryKey: ["summary"], queryFn: () => api<Summary>("/summary") });
  const incs = useQuery({ queryKey: ["incidents"], queryFn: () => api<Incident[]>("/incidents") });
  const d = s.data;
  const pct = (a: number, b: number) => `−${Math.round((1 - a / b) * 100)}%`;

  return (
    <div className="fade">
      <div className="hero">
        <ShieldAlert size={40} color="#E8833A" />
        <div className="grow">
          <h2>Here is what needs your attention</h2>
          <div>Raw alerts are scored, correlated into incidents and investigated by the Copilot. You decide what happens next.</div>
        </div>
        <Link to="/incidents" className="btn primary">Review incidents <ArrowRight size={16} /></Link>
      </div>

      {s.error && <Banner kind="err">{(s.error as Error).message}</Banner>}
      {s.isLoading && <Spinner label="Loading…" />}
      {d && (
        <>
          <div className="kpis">
            <Kpi value={d.incidents} label="Open incidents" tone="accent" />
            <Kpi value={d.queue_alerts} label="Alerts for analysts" hint="Medium severity and above; low ones go to a daily digest" />
            <Kpi value={d.critical_alerts} label="Critical alerts" tone="red" />
            <Kpi value={d.pending_actions} label="Actions awaiting approval" tone="accent" />
            <Kpi value={d.events.toLocaleString()} label="Security events stored" />
          </div>

          {d.raw_rule_alerts && (
            <>
              <div className="section-title">From noise to incidents</div>
              <div className="funnel">
                <div className="step"><div className="t">Raw rule alerts</div><div className="v">{d.raw_rule_alerts.toLocaleString()}</div>
                  <div className="small muted">what a rule-only SIEM would page</div></div>
                <div className="arrow"><ChevronRight size={28} /></div>
                <div className="step"><div className="t">Scored alerts</div><div className="v">{d.scored_alerts}</div>
                  <div className="cut">{pct(d.scored_alerts, d.raw_rule_alerts)}</div></div>
                <div className="arrow"><ChevronRight size={28} /></div>
                <div className="step"><div className="t">Analyst queue</div><div className="v">{d.queue_alerts}</div>
                  <div className="cut">{pct(d.queue_alerts, d.raw_rule_alerts)}</div></div>
                <div className="arrow"><ChevronRight size={28} /></div>
                <div className="step last"><div className="t">Incidents</div><div className="v">{d.incidents}</div>
                  <div className="small" style={{ color: "#B9C5D6" }}>one per attack</div></div>
              </div>
            </>
          )}
        </>
      )}

      <div className="section-title">Incidents needing attention</div>
      {incs.isLoading && <Spinner label="Loading incidents…" />}
      {incs.data?.length === 0 && <Empty>No incidents yet. Run <code>python scripts/rebuild.py</code>.</Empty>}
      <div className="col">
        {incs.data?.map((i) => (
          <Link key={i.incident_id} to={`/incidents/${i.incident_id}`} className="card inc-card fade" style={{ textDecoration: "none" }}>
            <div style={{ flex: 1, minWidth: 0 }}>
              <div className="row" style={{ gap: 10 }}><Priority value={i.priority} />
                <span className="small muted">{pkt(i.start)} → {pkt(i.end)} PKT · {i.n_alerts} alerts</span></div>
              <h3>{i.title}</h3>
              <div className="chips">
                {i.tactics.map((t, n) => <span key={t} className="row" style={{ gap: 6 }}>
                  {n > 0 && <ChevronRight size={14} color="#E8833A" />}<TacticChip tactic={t} /></span>)}
              </div>
            </div>
            <div className="small muted" style={{ textAlign: "right" }}>
              {i.users.slice(0, 2).join(", ")}<br /><span className="btn sm" style={{ marginTop: 8 }}>Open <ArrowRight size={14} /></span>
            </div>
          </Link>
        ))}
      </div>
    </div>
  );
}

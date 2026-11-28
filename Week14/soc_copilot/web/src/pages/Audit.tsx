import { useMemo, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { api, pkt } from "../api";
import { Banner, Empty, Spinner } from "../ui";

type Row = Record<string, unknown> & { time: string; actor: string; action: string; injection_hits?: string[] };

export default function Audit() {
  const q = useQuery({ queryKey: ["audit"], queryFn: () => api<Row[]>("/audit?limit=500") });
  const [action, setAction] = useState("");
  const [actor, setActor] = useState("");
  const [onlyInj, setOnlyInj] = useState(false);
  const rows = q.data ?? [];
  const actions = useMemo(() => [...new Set(rows.map((r) => r.action))].sort(), [rows]);
  const actors = useMemo(() => [...new Set(rows.map((r) => r.actor))].sort(), [rows]);
  const shown = rows.filter((r) => (!action || r.action === action) && (!actor || r.actor === actor)
    && (!onlyInj || (r.injection_hits?.length ?? 0) > 0));

  return (
    <div className="fade col">
      <span className="small muted">Every Copilot tool call, hunt, proposal, approval, execution and rollback, newest first.</span>
      <div className="row card tight">
        <select value={action} onChange={(e) => setAction(e.target.value)} aria-label="Action"><option value="">All actions</option>
          {actions.map((a) => <option key={a}>{a}</option>)}</select>
        <select value={actor} onChange={(e) => setActor(e.target.value)} aria-label="Who"><option value="">Everyone</option>
          {actors.map((a) => <option key={a}>{a}</option>)}</select>
        <label className="row small" style={{ gap: 6, whiteSpace: "nowrap" }}>
          <input type="checkbox" checked={onlyInj} onChange={(e) => setOnlyInj(e.target.checked)} style={{ width: "auto" }} />
          Only prompt-injection hits</label>
        <span className="small muted" style={{ whiteSpace: "nowrap" }}>{shown.length} entries</span>
      </div>
      {q.isLoading && <Spinner label="Loading audit log…" />}
      {q.error && <Banner kind="err">{(q.error as Error).message}</Banner>}
      {!q.isLoading && !shown.length && <Empty>Nothing matches.</Empty>}
      {shown.length > 0 && (
        <div className="card" style={{ padding: 0, overflow: "auto", maxHeight: "70vh" }}>
          <table className="t"><thead><tr><th>When (PKT)</th><th>Who</th><th>Action</th><th>Details</th><th>Injection</th></tr></thead>
            <tbody>{shown.map((r, i) => {
              const inj = r.injection_hits ?? [];
              const detail = ["incident", "tool", "action_id", "playbook", "target", "question"]
                .filter((k) => r[k] !== undefined && r[k] !== null && r[k] !== "").map((k) => `${k}: ${String(r[k])}`).join(" · ");
              return <tr key={i} style={inj.length ? { background: "var(--amber-soft)" } : undefined}>
                <td style={{ whiteSpace: "nowrap" }}>{pkt(r.time)}</td><td>{r.actor}</td>
                <td><span className="pill gray">{r.action.replace(/_/g, " ")}</span></td>
                <td className="small">{detail}</td>
                <td className="small">{inj.length ? <span className="pill orange">🛡️ {inj.length} blocked</span> : ""}</td></tr>;
            })}</tbody></table>
        </div>
      )}
    </div>
  );
}

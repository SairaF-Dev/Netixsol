import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Area, AreaChart, CartesianGrid, Legend, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { api, pkt } from "../api";
import { Banner, Kpi, Spinner } from "../ui";

interface Stats { series: Record<string, string | number>[]; totals: Record<string, number>; avg_pipeline_lag_ms: number | null;
  alerts_in_queue: number; open_incidents: number }
const COLORS: Record<string, string> = { flows: "#3F7FCB", logs: "#E8833A", logins: "#2E8B57", emails: "#7A5BC9" };

// When nothing is streaming, show the replayed week by EVENT time instead of an empty box.
function History({ mins }: { mins: number }) {
  const h = useQuery({ queryKey: ["history"], queryFn: () => api<Record<string, string | number>[]>("/stats/history?interval=3h") });
  const rows = (h.data ?? []).map((r) => {
    const d = new Date(String(r.time));
    const label = `${d.toLocaleString("en", { day: "numeric", month: "short", timeZone: "Asia/Karachi" })} ${String(
      (d.getUTCHours() + 5) % 24).padStart(2, "0")}h`;
    return { ...r, time: label };
  });
  return (
    <>
      <Banner kind="info">No live events in the last {mins} minutes, so this shows the stored week by event time
        (Pakistan time). Start a replay to watch the stream move: <code>python scripts/demo_live.py --speed 600</code></Banner>
      {h.isLoading ? <Spinner label="Loading the week…" /> : (
        <ResponsiveContainer width="100%" height={340}>
          <AreaChart data={rows} margin={{ top: 16, right: 10, left: 0, bottom: 0 }}>
            <CartesianGrid stroke="#ECEAE3" vertical={false} />
            <XAxis dataKey="time" tick={{ fontSize: 11 }} interval={7} /><YAxis tick={{ fontSize: 12 }} />
            <Tooltip /><Legend />
            {Object.keys(COLORS).map((k) => <Area key={k} type="monotone" dataKey={k} stackId="1" stroke={COLORS[k]} fill={COLORS[k]} fillOpacity={0.35} />)}
          </AreaChart>
        </ResponsiveContainer>
      )}
      <div className="small muted">Busy office hours, quiet nights and a quiet weekend (21-22 Nov). The attacks are on 24 Nov.</div>
    </>
  );
}

export default function Live() {
  const [mins, setMins] = useState(30);
  const [auto, setAuto] = useState(true);
  const q = useQuery({ queryKey: ["stats", mins], queryFn: () => api<Stats>(`/stats?minutes=${mins}`), refetchInterval: auto ? 5000 : false });
  const s = q.data;
  const data = (s?.series ?? []).map((r) => ({ ...r, minute: pkt(String(r.minute), false) }));
  return (
    <div className="fade col">
      <div className="row" style={{ flexWrap: "wrap" }}>
        <span className="small muted" style={{ flex: 1 }}>Events stored per minute: Kafka → parse → ECS → enrich → OpenSearch.
          Start a replay with <code>python scripts/demo_live.py --speed 600</code>.</span>
        <div className="seg">{[5, 15, 30, 60, 240].map((m) => <button key={m} className={mins === m ? "on" : ""} onClick={() => setMins(m)}>{m} min</button>)}</div>
        <label className="row small" style={{ gap: 6 }}><input type="checkbox" checked={auto} onChange={(e) => setAuto(e.target.checked)} style={{ width: "auto" }} />
          Auto-refresh (5 s)</label>
      </div>
      {q.error && <Banner kind="err">{(q.error as Error).message}</Banner>}
      {q.isLoading && <Spinner label="Loading…" />}
      {s && (
        <>
          <div className="kpis">
            {Object.entries(s.totals).map(([k, v]) => <Kpi key={k} value={v.toLocaleString()} label={k} />)}
            <Kpi value={s.alerts_in_queue} label="Alerts for analysts" tone="accent" />
            <Kpi value={s.open_incidents} label="Open incidents" tone="red" />
          </div>
          <div className="card">
            {data.length ? (
              <>
                <ResponsiveContainer width="100%" height={340}>
                  <AreaChart data={data} margin={{ top: 10, right: 10, left: 0, bottom: 0 }}>
                    <CartesianGrid stroke="#ECEAE3" vertical={false} />
                    <XAxis dataKey="minute" tick={{ fontSize: 12 }} /><YAxis tick={{ fontSize: 12 }} />
                    <Tooltip /><Legend />
                    {Object.keys(COLORS).map((k) => <Area key={k} type="monotone" dataKey={k} stackId="1" stroke={COLORS[k]} fill={COLORS[k]} fillOpacity={0.35} />)}
                  </AreaChart>
                </ResponsiveContainer>
                <div className="small muted">Average pipeline lag (event produced → stored): <b>{((s.avg_pipeline_lag_ms ?? 0) / 1000).toFixed(1)} s</b></div>
              </>
            ) : <History mins={mins} />}
          </div>
        </>
      )}
    </div>
  );
}

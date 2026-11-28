import { NavLink, Navigate, Route, Routes, useLocation } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { Activity, FileClock, Gauge, Mail, Search, ShieldAlert, ShieldCheck, Wrench } from "lucide-react";
import { ANALYSTS, api, type Summary } from "./api";
import { useAnalyst } from "./ui";
import Overview from "./pages/Overview";
import Incidents from "./pages/Incidents";
import Playbooks from "./pages/Playbooks";
import Hunting from "./pages/Hunting";
import Phishing from "./pages/Phishing";
import Live from "./pages/Live";
import Audit from "./pages/Audit";

const NAV = [
  { to: "/", label: "Overview", icon: Gauge },
  { to: "/incidents", label: "Incidents", icon: ShieldAlert, count: "incidents" as const },
  { to: "/playbooks", label: "Playbooks", icon: Wrench, count: "pending_actions" as const },
  { to: "/hunting", label: "Threat hunting", icon: Search },
  { to: "/phishing", label: "Phishing check", icon: Mail },
  { to: "/live", label: "Live stream", icon: Activity },
  { to: "/audit", label: "Audit log", icon: FileClock },
];
const TITLES: Record<string, string> = Object.fromEntries(NAV.map((n) => [n.to, n.label]));

export default function App() {
  const { me, setMe } = useAnalyst();
  const loc = useLocation();
  const health = useQuery({ queryKey: ["health"], queryFn: () => api("/health"), refetchInterval: 30_000 });
  const summary = useQuery({ queryKey: ["summary"], queryFn: () => api<Summary>("/summary") });
  const online = !!health.data?.opensearch;
  const base = "/" + (loc.pathname.split("/")[1] ?? "");

  return (
    <div className="shell">
      <aside className="side">
        <div className="brand">
          <div className="logo"><ShieldCheck size={20} /></div>
          <div><b>PayRah SOC</b><span>AI Copilot</span></div>
        </div>
        <nav className="nav" aria-label="Main">
          {NAV.map(({ to, label, icon: Icon, count }) => (
            <NavLink key={to} to={to} end={to === "/"}>
              <Icon size={18} />{label}
              {count && summary.data && summary.data[count] > 0 && <span className="count">{summary.data[count]}</span>}
            </NavLink>
          ))}
        </nav>
        <div className="foot">Simulated company and attacks.<br />Read-only Copilot · every action is audited.</div>
      </aside>

      <div className="main">
        <header className="top">
          <h1>{TITLES[base] ?? "PayRah SOC"}</h1>
          <div className="grow" />
          <span className="status" title={online ? "API and OpenSearch reachable" : "API or OpenSearch offline"}>
            <span className={`dot ${online ? "" : "off"}`} />{online ? "System online" : "Offline"}
          </span>
          <select value={me} onChange={(e) => setMe(e.target.value)} style={{ width: 170 }} aria-label="Signed in as">
            {Object.keys(ANALYSTS).map((a) => <option key={a}>{a}</option>)}
          </select>
          <span className={`pill ${ANALYSTS[me] === "senior" ? "violet" : "blue"}`} title="Your role is decided by the server">
            {ANALYSTS[me]}
          </span>
        </header>
        <main className="page">
          <Routes>
            <Route path="/" element={<Overview />} />
            <Route path="/incidents" element={<Incidents />} />
            <Route path="/incidents/:id" element={<Incidents />} />
            <Route path="/playbooks" element={<Playbooks />} />
            <Route path="/hunting" element={<Hunting />} />
            <Route path="/phishing" element={<Phishing />} />
            <Route path="/live" element={<Live />} />
            <Route path="/audit" element={<Audit />} />
            <Route path="*" element={<Navigate to="/" />} />
          </Routes>
        </main>
      </div>
    </div>
  );
}

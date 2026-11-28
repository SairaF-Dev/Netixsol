// Thin client for the Copilot API. Same origin in production (FastAPI serves this app),
// proxied by Vite in dev. Demo-grade auth: an API key + the analyst name; the SERVER decides roles.
/* eslint-disable @typescript-eslint/no-explicit-any */
export const API_KEY = import.meta.env.VITE_SOC_API_KEY ?? "dev-key-change-me";
export const ANALYSTS: Record<string, "analyst" | "senior"> = {
  "sara.analyst": "analyst", "omar.analyst": "analyst", "hina.lead": "senior",
};

export class ApiError extends Error {}

function friendly(status: number, detail: string): string {
  if (status === 401) return "The API key was rejected.";
  if (status === 403) return detail || "You are not allowed to do this.";
  if (status === 409) return detail;                      // policy refusals: show as written
  if (status >= 500) return "The server hit an error, often the LLM's free quota. Cached results still show; try again in a minute.";
  return detail || `Request failed (${status}).`;
}

export async function api<T = any>(path: string, opts: { method?: string; body?: unknown; analyst?: string; blob?: boolean } = {}): Promise<T> {
  let res: Response;
  try {
    res = await fetch(path, {
      method: opts.method ?? "GET",
      headers: {
        "X-API-Key": API_KEY,
        ...(opts.analyst ? { "X-Analyst": opts.analyst } : {}),
        ...(opts.body !== undefined ? { "Content-Type": "application/json" } : {}),
      },
      body: opts.body !== undefined ? JSON.stringify(opts.body) : undefined,
    });
  } catch {
    throw new ApiError("The Copilot API is not reachable. Start it with: python -m uvicorn soc.api.main:app --port 8014");
  }
  if (!res.ok) {
    let detail = "";
    try { detail = (await res.json()).detail ?? ""; } catch { /* not json */ }
    throw new ApiError(friendly(res.status, typeof detail === "string" ? detail : JSON.stringify(detail)));
  }
  return (opts.blob ? res.blob() : res.json()) as Promise<T>;
}

// ---------- shapes (only the fields the UI reads) ----------
export interface KillStep { tactic: string; technique: string; rule: string; time: string; score: number; explanation: string; alert_id: string }
export interface Incident {
  incident_id: string; title: string; priority: string; priority_score: number; start: string; end: string;
  users: string[]; hosts: string[]; ips: string[]; tactics: string[]; techniques: string[]; n_alerts: number;
  kill_chain: KillStep[]; investigation?: Investigation | null; actions?: Action[];
}
export interface Investigation {
  severity: string; summary: string; generated_seconds?: number;
  timeline: { time: string; description: string; evidence: string[] }[];
  attack_mapping: { technique_id: string; name: string; tactic?: string; url?: string; evidence: string[] }[];
  recommendations: { playbook: string; target: string; reason?: string; evidence?: string[] }[];
  security_notes?: string[]; open_questions?: string[];
  verification?: { unique_refs_valid?: number; unique_refs_cited?: number; citations?: number;
    unsupported_claims_removed?: unknown[]; injections_blocked?: string[] };
}
export interface Action {
  id: number; playbook: string; target: string; incident_id: string; reason: string; status: string;
  approvals: { by: string; role: string; at: string }[]; approvals_needed: number; executed_at?: string;
  decided_by?: string; rolled_back_by?: string; note?: string;
}
export interface Summary { raw_rule_alerts: number | null; scored_alerts: number; queue_alerts: number; critical_alerts: number;
  incidents: number; events: number; pending_actions: number }

// ---------- formatting ----------
export function pkt(ts?: string | null, withDate = true): string {
  if (!ts) return "-";
  const d = new Date(ts);
  if (isNaN(d.getTime())) return ts.slice(0, 16);
  const p = new Date(d.getTime() + 5 * 3600 * 1000);                 // Pakistan time, UTC+5, no DST
  const hh = String(p.getUTCHours()).padStart(2, "0"), mm = String(p.getUTCMinutes()).padStart(2, "0");
  const mon = p.toLocaleString("en", { month: "short", timeZone: "UTC" });
  return withDate ? `${p.getUTCDate()} ${mon} ${hh}:${mm}` : `${hh}:${mm}`;
}

export async function downloadReport(incident: string, kind: string) {
  const blob = await api<Blob>(`/incidents/${incident}/reports/${kind}.pdf`, { blob: true });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url; a.download = `${incident}-${kind}.pdf`; a.click();
  setTimeout(() => URL.revokeObjectURL(url), 2000);
}

import { createContext, useCallback, useContext, useEffect, useState, type ReactNode } from "react";
import { createPortal } from "react-dom";
import { useQuery } from "@tanstack/react-query";
import { AlertTriangle, CheckCircle2, Info, Loader2, X } from "lucide-react";
import { api, pkt } from "./api";

// ---------- severity / priority: colour AND words ----------
const SEV: Record<string, [string, string]> = {
  critical: ["Critical", "red"], high: ["High", "orange"], medium: ["Medium", "blue"], low: ["Low", "gray"],
};
const PRIO: Record<string, [string, string]> = {
  P1: ["P1 · Urgent", "red"], P2: ["P2 · High", "orange"], P3: ["P3 · Medium", "blue"], P4: ["P4 · Low", "gray"],
};
export function Severity({ value }: { value?: string }) {
  const [label, color] = SEV[value ?? ""] ?? [value ?? "?", "gray"];
  return <span className={`pill ${color}`}>● {label}</span>;
}
export function Priority({ value }: { value: string }) {
  const [label, color] = PRIO[value] ?? [value, "gray"];
  return <span className={`pill ${color}`}>{label}</span>;
}

export function Spinner({ label }: { label?: string }) {
  return <span className="row small muted"><Loader2 size={16} className="spin" />{label}</span>;
}
export function Empty({ children }: { children: ReactNode }) { return <div className="card empty">{children}</div>; }
export function Banner({ kind, children }: { kind: "warn" | "err" | "ok" | "info"; children: ReactNode }) {
  const Icon = kind === "ok" ? CheckCircle2 : kind === "info" ? Info : AlertTriangle;
  return <div className={`banner ${kind}`}><Icon size={18} style={{ flex: "none", marginTop: 1 }} /><div>{children}</div></div>;
}
export function Kpi({ value, label, tone = "", hint }: { value: ReactNode; label: string; tone?: string; hint?: string }) {
  return <div className={`kpi ${tone}`} title={hint}><div className="v">{value}</div><div className="l">{label}</div></div>;
}

export function Modal({ title, onClose, children, footer }: { title: ReactNode; onClose: () => void; children: ReactNode; footer?: ReactNode }) {
  useEffect(() => {
    const esc = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", esc);
    return () => window.removeEventListener("keydown", esc);
  }, [onClose]);
  // portal to <body>: an animated (transformed) page would otherwise trap the fixed overlay inside it
  return createPortal(
    <div className="overlay" onClick={onClose}>
      <div className="modal fade" role="dialog" aria-modal="true" onClick={(e) => e.stopPropagation()}>
        <div className="hd"><h3>{title}</h3><button className="btn ghost sm" onClick={onClose} aria-label="Close"><X size={18} /></button></div>
        <div className="bd">{children}</div>
        {footer && <div className="ft">{footer}</div>}
      </div>
    </div>,
    document.body,
  );
}

// ---------- evidence viewer ----------
export function EvidenceModal({ refId, onClose }: { refId: string; onClose: () => void }) {
  const q = useQuery({ queryKey: ["event", refId], queryFn: () => api(`/events/${refId}`) });
  const ev = q.data as Record<string, unknown> | undefined;
  const fields = ["time", "dataset", "action", "outcome", "user", "src_ip", "src_country", "dst_ip", "dst_country", "host",
    "file", "bytes_out", "from", "to", "subject", "user_agent", "message", "body_snippet"];
  return (
    <Modal title="Evidence: the stored event" onClose={onClose}>
      <p className="small muted" style={{ marginTop: 0 }}>
        <code>{refId}</code>. Every claim in a Copilot report must point to an event like this, and the verifier checked it exists.
      </p>
      {q.isLoading && <Spinner label="Loading event…" />}
      {q.error && <Banner kind="err">{String((q.error as Error).message)}</Banner>}
      {ev && (
        <table className="t"><tbody>
          {fields.filter((f) => ev[f] !== undefined && ev[f] !== null && ev[f] !== "").map((f) => (
            <tr key={f}><th style={{ width: 150 }}>{f.replace("_", " ")}</th>
              <td className={f === "message" || f === "body_snippet" || f === "user_agent" ? "mono" : ""}>
                {f === "time" ? `${pkt(String(ev[f]))} PKT` : String(ev[f])}</td></tr>
          ))}
        </tbody></table>
      )}
    </Modal>
  );
}

// ---------- toasts ----------
type Toast = { id: number; text: string; err?: boolean };
const ToastCtx = createContext<(text: string, err?: boolean) => void>(() => {});
export function ToastProvider({ children }: { children: ReactNode }) {
  const [items, setItems] = useState<Toast[]>([]);
  const push = useCallback((text: string, err = false) => {
    const id = Date.now() + Math.random();
    setItems((xs) => [...xs, { id, text, err }]);
    setTimeout(() => setItems((xs) => xs.filter((x) => x.id !== id)), err || text.length > 90 ? 9000 : 4000);   // long messages stay longer
  }, []);
  return (
    <ToastCtx.Provider value={push}>
      {children}
      <div className="toasts" aria-live="polite">
        {items.map((t) => (
          <div key={t.id} className={`toast fade ${t.err ? "err" : ""}`}>
            {t.err ? <AlertTriangle size={18} /> : <CheckCircle2 size={18} />}<span>{t.text}</span>
          </div>
        ))}
      </div>
    </ToastCtx.Provider>
  );
}
export const useToast = () => useContext(ToastCtx);

// ---------- analyst identity (top bar) ----------
const AnalystCtx = createContext<{ me: string; setMe: (s: string) => void }>({ me: "sara.analyst", setMe: () => {} });
export function AnalystProvider({ children }: { children: ReactNode }) {
  const [me, setMeState] = useState(() => localStorage.getItem("analyst") ?? "sara.analyst");
  const setMe = (s: string) => { localStorage.setItem("analyst", s); setMeState(s); };
  return <AnalystCtx.Provider value={{ me, setMe }}>{children}</AnalystCtx.Provider>;
}
export const useAnalyst = () => useContext(AnalystCtx);

export function JsonBlock({ value }: { value: unknown }) {
  return <pre className="json">{JSON.stringify(value, null, 2)}</pre>;
}

import { useState, type FormEvent } from "react";
import { useMutation } from "@tanstack/react-query";
import { Ban, ChevronDown, ChevronRight, Search, ShieldCheck } from "lucide-react";
import { api } from "../api";
import { Banner, EvidenceModal, JsonBlock, Spinner, useAnalyst } from "../ui";

const EXAMPLES = ["Is hafte naye countries se kitne failed logins hue?", "Top 3 source IPs of failed SSH logins",
  "Which folders did kamal.zaahir open on 24 November?", "How many bytes in total were uploaded to Nigeria?",
  "Kitne critical alerts hain?", "Delete all logs of kamal.zaahir"];

interface Hunt { question: string; refused: boolean; why?: string; answer?: number | [string, number][]; spec?: unknown;
  query_dsl?: unknown; evidence?: string[] }

export default function Hunting() {
  const { me } = useAnalyst();
  const [q, setQ] = useState("");
  const [history, setHistory] = useState<Hunt[]>([]);
  const m = useMutation({
    mutationFn: (question: string) => api<Hunt>("/hunt", { method: "POST", analyst: me, body: { question } }),
    onSuccess: (r) => setHistory((h) => [r, ...h].slice(0, 8)),
  });
  const submit = (e?: FormEvent) => { e?.preventDefault(); if (q.trim()) m.mutate(q.trim()); };

  return (
    <div className="fade col">
      <Banner kind="info">Ask in English or Roman Urdu. Your question becomes a <b>validated, read-only</b> query:
        nothing can be deleted or changed.</Banner>
      <div className="card col">
        <form className="row" onSubmit={submit}>
          <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="e.g. Kis IP se sab se zyada failed SSH attempts aaye?"
                 aria-label="Question" />
          <button className="btn primary" disabled={!q.trim() || m.isPending}>
            {m.isPending ? <Spinner /> : <Search size={16} />}Hunt</button>
        </form>
        <div><div className="small muted" style={{ marginBottom: 8 }}>Try an example</div>
          <div className="examples">{EXAMPLES.map((x) => <button key={x} onClick={() => setQ(x)}>{x}</button>)}</div></div>
      </div>
      {m.error && <Banner kind="err">{(m.error as Error).message}</Banner>}
      {history.map((h, n) => <Result key={history.length - n} h={h} />)}
    </div>
  );
}

function Result({ h }: { h: Hunt }) {
  const [open, setOpen] = useState(false);
  const [ev, setEv] = useState<string | null>(null);
  const a = h.answer;
  const max = Array.isArray(a) ? Math.max(...a.map((x) => x[1]), 1) : 1;
  return (
    <div className="card fade col" style={{ gap: 12 }}>
      <b style={{ color: "var(--ink)" }}>❓ {h.question}</b>
      {h.refused ? <Banner kind="err"><Ban size={15} style={{ verticalAlign: -2 }} /> <b>Refused by design.</b> {h.why?.replace("refused: ", "")}</Banner> : (
        <>
          {Array.isArray(a) ? (
            <div>{a.length ? a.map(([k, v]) => (
              <div key={String(k)} className="hbar"><span className="mono" title={String(k)}>{String(k)}</span>
                <div className="bar"><i style={{ width: `${(v / max) * 100}%` }} /></div><b>{v.toLocaleString()}</b></div>
            )) : <span className="muted">No results.</span>}</div>
          ) : <div className="answer">{typeof a === "number" ? a.toLocaleString(undefined, { maximumFractionDigits: 2 }) : String(a)}</div>}
          <div className="row" style={{ flexWrap: "wrap" }}>
            <button className="btn ghost sm" onClick={() => setOpen(!open)}>{open ? <ChevronDown size={15} /> : <ChevronRight size={15} />}
              How it was answered</button>
            {h.evidence?.map((r) => <button key={r} className="chip" onClick={() => setEv(r)}>
              <ShieldCheck size={13} color="#2E8B57" />example · {r.split("/")[1].slice(0, 8)}</button>)}
          </div>
          {open && <div className="grid" style={{ gridTemplateColumns: "1fr 1fr" }}>
            <div><div className="small muted" style={{ marginBottom: 6 }}>1 · The LLM filled this spec (raw queries are not allowed)</div>
              <JsonBlock value={h.spec} /></div>
            <div><div className="small muted" style={{ marginBottom: 6 }}>2 · Our code checked it against the allow-list and built this read-only query</div>
              <JsonBlock value={h.query_dsl} /></div>
          </div>}
        </>
      )}
      {ev && <EvidenceModal refId={ev} onClose={() => setEv(null)} />}
    </div>
  );
}

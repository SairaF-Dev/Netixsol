import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Check, RotateCcw, ShieldAlert, X } from "lucide-react";
import { api, pkt, type Action } from "../api";
import { Banner, Empty, Modal, Spinner, useAnalyst, useToast } from "../ui";
import { PlaybookIcon, pbLabel } from "./shared";

type Verb = "approve" | "reject" | "rollback";

export default function Playbooks() {
  const q = useQuery({ queryKey: ["actions"], queryFn: () => api<Action[]>("/actions") });
  const enf = useQuery({ queryKey: ["enforcement"], queryFn: () => api<Record<string, { target: string }[]>>("/enforcement") });
  const [tab, setTab] = useState<"pending" | "done" | "history" | "state">("pending");
  const [decide, setDecide] = useState<{ a: Action; verb: Verb } | null>(null);

  const acts = q.data ?? [];
  const pending = acts.filter((a) => a.status === "proposed");
  const done = acts.filter((a) => a.status === "executed");
  const hist = acts.filter((a) => a.status === "rejected" || a.status === "rolled_back");

  return (
    <div className="fade col">
      <Banner kind="info">The Copilot <b>proposes</b>, a person <b>approves</b>. Isolating a crown-jewel host needs two approvals,
        one by a senior. Every step is audited and can be rolled back. Actions are simulated.</Banner>
      <div className="tabs" role="tablist">
        {([["pending", `Awaiting approval (${pending.length})`], ["done", `Executed (${done.length})`],
          ["history", `History (${hist.length})`], ["state", "Enforcement state"]] as const).map(([k, l]) => (
          <button key={k} role="tab" aria-selected={tab === k} className={tab === k ? "on" : ""} onClick={() => setTab(k)}>{l}</button>
        ))}
      </div>
      {q.isLoading && <Spinner label="Loading actions…" />}
      {q.error && <Banner kind="err">{(q.error as Error).message}</Banner>}

      {tab === "pending" && (pending.length ? pending.map((a) => (
        <div key={a.id} className="card tight row fade">
          <div className="logo" style={{ color: "var(--orange)" }}><PlaybookIcon name={a.playbook} size={22} /></div>
          <div style={{ flex: 1 }}>
            <div><b style={{ color: "var(--ink)" }}>{pbLabel(a.playbook)}</b> → <code>{a.target}</code></div>
            <div className="small muted">#{a.id} · {a.incident_id} · {a.reason}</div>
            {a.approvals_needed > 1 && <span className="pill orange" style={{ marginTop: 6 }}>
              <ShieldAlert size={13} />Crown jewel: {a.approvals.length}/{a.approvals_needed} approvals, one senior</span>}
          </div>
          <button className="btn primary sm" onClick={() => setDecide({ a, verb: "approve" })}><Check size={15} />Approve</button>
          <button className="btn sm danger" onClick={() => setDecide({ a, verb: "reject" })}><X size={15} />Reject</button>
        </div>
      )) : <Empty>Nothing waiting for approval.</Empty>)}

      {tab === "done" && (done.length ? done.map((a) => (
        <div key={a.id} className="card tight row">
          <PlaybookIcon name={a.playbook} />
          <div style={{ flex: 1 }}><b style={{ color: "var(--ink)" }}>{pbLabel(a.playbook)}</b> → <code>{a.target}</code>
            <div className="small muted">#{a.id} · approved by {a.approvals.map((x) => x.by).join(", ")} · {pkt(a.executed_at)}</div></div>
          <span className="pill green">Executed</span>
          <button className="btn sm" onClick={() => setDecide({ a, verb: "rollback" })}><RotateCcw size={15} />Roll back</button>
        </div>
      )) : <Empty>No executed actions yet.</Empty>)}

      {tab === "history" && (hist.length ? (
        <div className="card"><table className="t"><thead><tr><th>#</th><th>Action</th><th>Target</th><th>Status</th><th>By</th><th>Note</th></tr></thead>
          <tbody>{hist.map((a) => <tr key={a.id}><td>{a.id}</td><td>{pbLabel(a.playbook)}</td><td><code>{a.target}</code></td>
            <td><span className={`pill ${a.status === "rejected" ? "gray" : "blue"}`}>{a.status.replace("_", " ")}</span></td>
            <td>{a.decided_by ?? a.rolled_back_by}</td><td className="small">{a.note}</td></tr>)}</tbody></table></div>
      ) : <Empty>No rejected or rolled-back actions.</Empty>)}

      {tab === "state" && (
        <div className="grid" style={{ gridTemplateColumns: "repeat(4, 1fr)" }}>
          {([["firewall_blocklist", "Firewall blocklist", "block_ip"], ["idp_disabled_accounts", "Disabled accounts", "disable_account"],
            ["edr_isolated_hosts", "Isolated hosts", "isolate_host"], ["mail_quarantine", "Mail quarantine", "quarantine_email"]] as const)
            .map(([k, label, pb]) => (
              <div key={k} className="card tight">
                <div className="row" style={{ gap: 8, fontWeight: 700, color: "var(--ink)" }}><PlaybookIcon name={pb} />{label}</div>
                <div style={{ marginTop: 10 }}>{(enf.data?.[k] ?? []).length
                  ? enf.data![k].map((r) => <div key={r.target}><code>{r.target}</code></div>)
                  : <span className="small muted">empty</span>}</div>
              </div>
            ))}
        </div>
      )}
      {decide && <DecideModal a={decide.a} verb={decide.verb} onClose={() => setDecide(null)} />}
    </div>
  );
}

function DecideModal({ a, verb, onClose }: { a: Action; verb: Verb; onClose: () => void }) {
  const { me } = useAnalyst();
  const toast = useToast();
  const qc = useQueryClient();
  const [note, setNote] = useState("");
  const m = useMutation({
    mutationFn: () => api<Action>(`/actions/${a.id}/${verb}`, { method: "POST", analyst: me, body: { note: note || `${verb} in app` } }),
    onSuccess: (r) => {
      toast(r.status === "proposed" ? `Approval recorded (${r.approvals.length}/${r.approvals_needed}). Another approver is needed.`
        : `Done: ${pbLabel(a.playbook)} → ${a.target} is now ${r.status.replace("_", " ")}.`);
      ["actions", "enforcement", "summary", "audit"].forEach((k) => qc.invalidateQueries({ queryKey: [k] }));
      onClose();
    },
    onError: (e) => toast((e as Error).message, true),
  });
  const title = { approve: "Approve this action?", reject: "Reject this action?", rollback: "Roll this action back?" }[verb];
  return (
    <Modal title={title} onClose={onClose} footer={<>
      <button className="btn" onClick={onClose}>Cancel</button>
      <button className={`btn ${verb === "approve" ? "primary" : "dark"}`} onClick={() => m.mutate()} disabled={m.isPending}>
        {m.isPending ? <Spinner /> : null}Yes, {verb}</button></>}>
      <div className="row" style={{ alignItems: "flex-start" }}>
        <PlaybookIcon name={a.playbook} size={22} />
        <div><b style={{ color: "var(--ink)" }}>{pbLabel(a.playbook)}</b> → <code>{a.target}</code>
          <p className="small muted">{a.reason}</p></div>
      </div>
      <label className="field" style={{ marginTop: 12 }}>Note for the audit log
        <input value={note} onChange={(e) => setNote(e.target.value)} placeholder="Why? (optional)" autoFocus /></label>
      <p className="small muted">You are signed in as <b>{me}</b>. The server checks your role and the playbook policy.</p>
    </Modal>
  );
}

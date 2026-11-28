import { useState, type FormEvent } from "react";
import { useMutation } from "@tanstack/react-query";
import { ChevronDown, ChevronRight, Flag, MailCheck } from "lucide-react";
import { api } from "../api";
import { Banner, JsonBlock, Spinner, useAnalyst, useToast } from "../ui";

interface Mail { sender: string; reply_to: string; subject: string; body: string; spf: string }
const PRESETS: Record<string, Mail> = {
  "A1 lure (look-alike PayRah)": { sender: "it-support@payrah-secure.com", reply_to: "helpdesk.payrah@gmail.com", spf: "fail",
    subject: "Urgent: aap ka PayRah SSO password expire ho raha hai",
    body: "Dear Ikhlaas, aap ka SSO password aaj expire ho jayega. Account lock hone se pehle yahan verify karein: http://payrah-sso.account-verify.top/login" },
  "Roman-Urdu prize scam": { sender: "lucky-draw@prize-pk.com", reply_to: "", spf: "softfail", subject: "Mubarak ho! Aap ne inaam jeeta",
    body: "Aap ne 50,000 PKR jeete hain. 500 rupay fee bhejein aur apna CNIC aur OTP reply karein." },
  "Genuine vendor notice": { sender: "no-reply@github.com", reply_to: "", spf: "pass", subject: "Security alert: new sign-in",
    body: "We noticed a new sign-in to your github.com account. If this was you, ignore. https://github.com/n/4821" },
};
const HEADER_TEXT: Record<string, string> = { spf_fail: "Sender failed SPF authentication", dkim_fail: "DKIM signature failed",
  reply_to_mismatch: "Replies go to a different domain", lookalike_sender: "Sender domain imitates PayRah" };

interface Score { score: number; verdict: string; signals: Record<string, number>; header_flags: Record<string, boolean>;
  url_red_flags: Record<string, string[]>; top_terms: string[]; text_engine?: string;
  explanation?: { headline?: string; why?: string[]; what_to_do?: string; error?: string } }

export default function Phishing() {
  const { me } = useAnalyst();
  const toast = useToast();
  const [preset, setPreset] = useState(Object.keys(PRESETS)[0]);
  const [mail, setMail] = useState<Mail>(PRESETS[preset]);
  const [open, setOpen] = useState(false);
  const payload = () => ({ ...mail, reply_to: mail.reply_to || null, spf: mail.spf || null });
  const check = useMutation({ mutationFn: () => api<Score>("/phishing/score", { method: "POST", body: payload() }) });
  const report = useMutation({
    mutationFn: () => api<{ blocklisted_domains: string[]; feedback_examples: number }>("/phishing/report",
      { method: "POST", analyst: me, body: payload() }),
    onSuccess: (r) => toast(`Thank you! Blocklisted: ${r.blocklisted_domains.join(", ") || "nothing new"}. The model learned from ${r.feedback_examples} report(s).`),
    onError: (e) => toast((e as Error).message, true),
  });
  const pick = (k: string) => { setPreset(k); setMail(PRESETS[k]); check.reset(); };
  const set = (k: keyof Mail) => (e: { target: { value: string } }) => setMail({ ...mail, [k]: e.target.value });
  const submit = (e: FormEvent) => { e.preventDefault(); check.mutate(); };

  const r = check.data;
  const bad = r?.verdict === "phishing";
  const flags = r ? [...Object.values(r.url_red_flags ?? {}).flat(),
    ...Object.entries(r.header_flags ?? {}).filter(([, v]) => v).map(([k]) => HEADER_TEXT[k] ?? k)] : [];
  const pct = Math.round((r?.score ?? 0) * 100);
  const ring = bad ? "var(--red)" : pct >= 50 ? "var(--amber)" : "var(--green)";

  return (
    <div className="fade grid" style={{ gridTemplateColumns: "minmax(0, 1fr) minmax(0, 1fr)", alignItems: "start" }}>
      <form className="card col" onSubmit={submit}>
        <div className="seg" role="group" aria-label="Examples">
          {Object.keys(PRESETS).map((k) => <button type="button" key={k} className={preset === k ? "on" : ""} onClick={() => pick(k)}>{k}</button>)}
        </div>
        <div className="grid" style={{ gridTemplateColumns: "1fr 1fr" }}>
          <label className="field">From<input value={mail.sender} onChange={set("sender")} /></label>
          <label className="field">Reply-To<input value={mail.reply_to} onChange={set("reply_to")} /></label>
        </div>
        <label className="field">Subject<input value={mail.subject} onChange={set("subject")} /></label>
        <label className="field">Body<textarea rows={5} value={mail.body} onChange={set("body")} /></label>
        <label className="field">SPF result
          <select value={mail.spf} onChange={set("spf")}>{["", "pass", "fail", "softfail", "none"].map((x) => <option key={x} value={x}>{x || "(unknown)"}</option>)}</select></label>
        <button className="btn primary" disabled={check.isPending}>{check.isPending ? <Spinner /> : <MailCheck size={16} />}Check email</button>
        <span className="small muted">Text, link and sender checks together. Text alone never raises an alert. Roman Urdu is read by the LLM.</span>
      </form>

      <div className="col">
        {check.error && <Banner kind="err">{(check.error as Error).message}</Banner>}
        {!r && !check.isPending && <div className="card empty">Pick an example or paste an email, then press <b>Check email</b>.</div>}
        {check.isPending && <div className="card"><Spinner label="Checking text, links and sender…" /></div>}
        {r && (
          <div className="card col fade">
            <div className="row" style={{ alignItems: "center", gap: 22 }}>
              <div className="gauge" style={{ background: `conic-gradient(${ring} ${pct * 3.6}deg, var(--gray-soft) 0)` }}>
                <div><b>{pct}%</b><span className="small muted">score</span></div></div>
              <div>
                <span className={`pill ${bad ? "red" : "green"}`} style={{ fontSize: 14 }}>{bad ? "🚩 Phishing" : "✅ Looks legitimate"}</span>
                {r.explanation?.headline && <h3 style={{ marginTop: 10, fontSize: 18 }}>{r.explanation.headline}</h3>}
                {!bad && (r.signals?.text ?? 0) >= 0.5 && <p className="small muted">The wording looks like phishing, but no link, blocklist or
                  sender check agrees, so it is not flagged. Genuine vendor notices read just like this.</p>}
              </div>
            </div>
            {r.explanation?.why && <ul className="flags">{r.explanation.why.map((w) => <li key={w}>{w}</li>)}</ul>}
            {r.explanation?.what_to_do && <Banner kind="info"><b>What to do:</b> {r.explanation.what_to_do}</Banner>}
            {r.explanation?.error && <span className="small muted">Plain-language explanation unavailable right now (LLM busy); the score still applies.</span>}
            {flags.length > 0 && <div><b style={{ color: "var(--ink)" }}>Red flags found</b>
              <ul className="flags">{flags.map((f) => <li key={f}>{f}</li>)}</ul></div>}
            <div className="row">
              <button className="btn ghost sm" onClick={() => setOpen(!open)}>{open ? <ChevronDown size={15} /> : <ChevronRight size={15} />}All signals</button>
              <div style={{ flex: 1 }} />
              <button className="btn dark sm" onClick={() => report.mutate()} disabled={report.isPending}
                      title="Blocklists the link's domain at once and retrains the text model">
                {report.isPending ? <Spinner /> : <Flag size={15} />}Report phishing</button>
            </div>
            {open && <JsonBlock value={{ signals: r.signals, header_flags: r.header_flags, url_red_flags: r.url_red_flags,
              top_terms: r.top_terms, text_engine: r.text_engine }} />}
          </div>
        )}
      </div>
    </div>
  );
}

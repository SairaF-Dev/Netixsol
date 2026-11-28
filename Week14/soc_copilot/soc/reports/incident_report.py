"""Incident reports: technical, executive and regulatory-style draft, exported to Word and PDF.

Sources: the incident (payrah-incidents), the Copilot's verified investigation
(data/processed/investigations/<id>.json), threat-intel verdicts (check_ioc) and the playbook
actions (SOAR db). Facts and tables are filled from data. The LLM only writes the plain-language
executive text and the regulatory narrative, from those facts, and it must say "to be determined"
for anything the facts do not contain.

Each report is a list of blocks (heading, paragraph, bullets, table) rendered twice: to .docx
(python-docx) and to .pdf (fpdf2), so both files always say the same thing.

    python -m soc.reports.incident_report INC-...     (no id: every incident)
"""
from __future__ import annotations

import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

from docx import Document
from docx.shared import Pt, RGBColor
from fpdf import FPDF, FontFace

from soc import config, llm
from soc.copilot import playbooks, tools

OUT = config.ROOT / "reports"
PKT = timezone(timedelta(hours=5))
FONT_DIR = Path("C:/Windows/Fonts")


# LLMs like typographic characters (non-breaking hyphen U+2011, narrow no-break space U+202F) that
# common fonts lack; the PDF would silently drop them ("off-hours" -> "offhours").
_NORMALISE = str.maketrans({"‐": "-", "‑": "-", "‒": "-", "–": "-", "—": " - ",
                            "―": "-", " ": " ", " ": " ", " ": " ", "​": ""})


def norm(x) -> str:
    return str(x).translate(_NORMALISE)


def pkt(ts: str) -> str:
    try:
        return datetime.fromisoformat(ts.replace("Z", "+00:00")).astimezone(PKT).strftime("%d %b %Y %H:%M PKT")
    except Exception:
        return ts


def load(incident_id: str) -> dict:
    inc = tools.os_client().get(index="payrah-incidents", id=incident_id)["_source"]
    inv_path = config.PROCESSED / "investigations" / f"{incident_id}.json"
    inv = json.loads(inv_path.read_text(encoding="utf-8")) if inv_path.exists() else {}
    alerts = tools.related_alerts(incident_id=incident_id).get("alerts", [])
    acts = [a for a in playbooks.actions() if a["incident_id"] == incident_id]
    iocs = []
    for ip in inc.get("ips", []):
        if ip.startswith("10."):
            continue
        v = tools.check_ioc(ip)
        iocs.append({"value": ip, "verdict": v["verdict"], "intel": "; ".join(v["intel"]) or "-",
                     "seen": v["seen_in_payrah"].get("events", 0), "country": v["seen_in_payrah"].get("country")})
    return {"incident": inc, "investigation": inv, "alerts": alerts, "actions": acts, "iocs": iocs}


def facts_for_llm(d: dict) -> str:
    inc, inv = d["incident"], d["investigation"]
    return json.dumps({
        "incident_id": inc["incident_id"], "priority": inc["priority"], "start": pkt(inc["start"]),
        "end": pkt(inc["end"]), "users": inc["users"], "hosts": inc["hosts"], "tactics": inc["tactics"],
        "summary": inv.get("summary"), "timeline": [{"time": pkt(t["time"]), "what": t["description"]}
                                                    for t in inv.get("timeline", [])],
        "techniques": [f"{m['technique_id']} {m['name']}" for m in inv.get("attack_mapping", [])],
        "response_actions": [f"{a['playbook']} {a['target']}: {a['status']}" for a in d["actions"]],
        "recommendations": [f"{r['playbook']} {r['target']}: {r.get('reason', '')}" for r in inv.get("recommendations", [])],
        "security_notes": inv.get("security_notes", []), "open_questions": inv.get("open_questions", []),
    }, ensure_ascii=False, indent=1)


EXEC_SYSTEM = """You write a one-page executive summary of a security incident for PayRah's CISO and
management (non-technical). Use ONLY the facts given; where a fact is missing write "to be determined".
No jargon, no technique IDs, no IP addresses. Be calm and specific.
Reply with ONLY JSON: {"headline": "one sentence", "what_happened": "3-4 sentences",
"business_impact": "2-3 sentences (data, customers, money, regulators)", "what_we_did": ["...", "..."],
"decisions_needed": ["...", "..."], "risk_now": "low|medium|high, with one sentence why"}"""

REG_SYSTEM = """You draft the narrative fields of a regulatory-style incident notification for PayRah, a
Pakistani payments company (for review by Compliance before anything is sent to a regulator such as the
State Bank of Pakistan). Use ONLY the facts given. Write "to be determined" for anything not in the facts
(for example the number of affected customers). Neutral, factual tone.
Reply with ONLY JSON: {"incident_category": "...", "description": "4-6 sentences", "systems_affected": "...",
"data_affected": "...", "customer_impact": "...", "containment": "...", "preliminary_root_cause": "...",
"next_steps": "..."}"""


# ---------------- report bodies (blocks) ----------------
def technical(d: dict) -> list:
    inc, inv = d["incident"], d["investigation"]
    ver = inv.get("verification", {})
    b = [("h1", f"Technical incident report: {inc['incident_id']}"),
         ("p", f"Priority {inc['priority']} ({inc['priority_score']}/100) · {pkt(inc['start'])} to {pkt(inc['end'])} · "
               f"status: {inc.get('status', 'open')} · prepared by the PayRah SOC Copilot as a DRAFT for analyst review"),
         ("h2", "1. Summary"), ("p", inv.get("summary", "No Copilot investigation available.")),
         ("h2", "2. Timeline"),
         ("table", ["Time", "What happened", "Evidence (event refs)"],
          [[pkt(t["time"]), t["description"], "\n".join(t["evidence"][:3]) + (" …" if len(t["evidence"]) > 3 else "")]
           for t in inv.get("timeline", [])]),
         ("h2", "3. MITRE ATT&CK mapping"),
         ("table", ["Technique", "Name", "Tactic", "Evidence"],
          [[m["technique_id"], m["name"], m.get("tactic", ""), "\n".join(m["evidence"][:2])]
           for m in inv.get("attack_mapping", [])]),
         ("h2", "4. Entities and indicators"),
         ("bullets", [f"Users: {', '.join(inc['users']) or '-'}", f"Hosts: {', '.join(inc['hosts']) or '-'}"]),
         ("table", ["Indicator", "Verdict", "Threat intel", "Events seen", "Country"],
          [[i["value"], i["verdict"], i["intel"], str(i["seen"]), i["country"] or "-"] for i in d["iocs"]]),
         ("h2", "5. Correlated alerts"),
         ("table", ["Time", "Rule", "Severity", "Score"],
          [[pkt(a["@timestamp"]), a["rule"], a.get("severity", ""), str(a.get("score", ""))] for a in d["alerts"]]),
         ("h2", "6. Response"),
         ("table", ["#", "Playbook", "Target", "Status", "Approved by"],
          [[str(a["id"]), a["playbook"], a["target"], a["status"], ", ".join(x["by"] for x in a["approvals"]) or "-"]
           for a in d["actions"]]),
         ("bullets", [f"{r['playbook']} → {r['target']}: {r.get('reason', '')}" for r in inv.get("recommendations", [])]
          or ["No recommendations."]),
         ("h2", "7. Evidence verification and agent security"),
         ("bullets", [f"{ver.get('citations', 0)} citations; {ver.get('unique_refs_valid', 0)}/{ver.get('unique_refs_cited', 0)} "
                      f"unique event refs verified against OpenSearch",
                      f"Unsupported claims removed by the verifier: {len(ver.get('unsupported_claims_removed', []))}",
                      f"Prompt-injection phrases blocked in the data: {len(ver.get('injections_blocked', []))}"]
          + [f"Note: {n}" for n in inv.get("security_notes", [])]),
         ("h2", "8. Open questions"), ("bullets", inv.get("open_questions") or ["None recorded."])]
    return b


def executive(d: dict) -> list:
    inc = d["incident"]
    e = llm.ask_json(EXEC_SYSTEM, facts_for_llm(d), max_tokens=900)
    return [("h1", f"Executive summary: {inc['incident_id']}"),
            ("p", f"Priority {inc['priority']} · {pkt(inc['start'])} · For: CISO and management · DRAFT"),
            ("h2", e.get("headline", "")),
            ("h2", "What happened"), ("p", e.get("what_happened", "")),
            ("h2", "Business impact"), ("p", e.get("business_impact", "")),
            ("h2", "What we did"), ("bullets", e.get("what_we_did", [])),
            ("h2", "Decisions needed from management"), ("bullets", e.get("decisions_needed", [])),
            ("h2", "Risk now"), ("p", e.get("risk_now", ""))]


def regulatory(d: dict) -> list:
    inc = d["incident"]
    r = llm.ask_json(REG_SYSTEM, facts_for_llm(d), max_tokens=1200)
    now = datetime.now(PKT).strftime("%d %b %Y %H:%M PKT")
    rows = [["Reporting entity", "PayRah (Pvt) Ltd (simulated company)"],
            ["Internal reference", inc["incident_id"]],
            ["Incident category", r.get("incident_category", "")],
            ["Incident start (first malicious event)", pkt(inc["start"])],
            ["Detected / correlated", pkt(inc["end"])],
            ["Report drafted", now],
            ["Systems affected", r.get("systems_affected", "")],
            ["Data affected", r.get("data_affected", "")],
            ["Customer impact", r.get("customer_impact", "")],
            ["Containment", r.get("containment", "")],
            ["Preliminary root cause", r.get("preliminary_root_cause", "")],
            ["Next steps", r.get("next_steps", "")],
            ["Contact", "CISO, PayRah (to be completed)"]]
    return [("h1", f"Regulatory-style incident notification (DRAFT): {inc['incident_id']}"),
            ("p", "DRAFT for Compliance review. Not sent to any regulator. Obligations, deadlines and the form "
                  "must be confirmed by Compliance against the current requirements of the regulator "
                  "(e.g. the State Bank of Pakistan)."),
            ("table", ["Field", "Details"], rows),
            ("h2", "Description"), ("p", r.get("description", ""))]


# ---------------- renderers ----------------
def to_docx(blocks: list, path: Path):
    blocks = [tuple(norm(x) if isinstance(x, str) else ([[norm(c) for c in r] if isinstance(r, list) else norm(r)
                                                        for r in x] if isinstance(x, list) else x) for x in b)
              for b in blocks]
    doc = Document()
    doc.styles["Normal"].font.name = "Calibri"
    doc.styles["Normal"].font.size = Pt(10)
    for b in blocks:
        kind = b[0]
        if kind == "h1":
            doc.add_heading(b[1], level=1)
        elif kind == "h2":
            doc.add_heading(b[1], level=2)
        elif kind == "p":
            doc.add_paragraph(b[1])
        elif kind == "bullets":
            for item in b[1]:
                doc.add_paragraph(str(item), style="List Bullet")
        elif kind == "table":
            header, rows = b[1], b[2]
            if not rows:
                doc.add_paragraph("(none)")
                continue
            t = doc.add_table(rows=1, cols=len(header))
            t.style = "Light Grid Accent 1"
            for i, h in enumerate(header):
                t.rows[0].cells[i].text = h
            for r in rows:
                cells = t.add_row().cells
                for i, v in enumerate(r):
                    cells[i].text = str(v)
                    for p in cells[i].paragraphs:
                        for run in p.runs:
                            run.font.size = Pt(8)
    sec = doc.sections[0]
    sec.footer.paragraphs[0].text = "PayRah SOC · simulated data · generated by the SOC Copilot (draft)"
    sec.footer.paragraphs[0].runs[0].font.color.rgb = RGBColor(0x88, 0x88, 0x88)
    doc.save(path)


class PDF(FPDF):
    def footer(self):
        self.set_y(-12)
        self.set_font(self.base, size=7)
        self.set_text_color(130)
        self.cell(0, 8, f"PayRah SOC · simulated data · SOC Copilot draft · page {self.page_no()}", align="C")


def to_pdf(blocks: list, path: Path):
    pdf = PDF(format="A4")
    if (FONT_DIR / "arial.ttf").exists():
        pdf.add_font("ArialU", "", str(FONT_DIR / "arial.ttf"))
        pdf.add_font("ArialU", "B", str(FONT_DIR / "arialbd.ttf"))
        pdf.base = "ArialU"
        clean = norm
    else:                                   # e.g. in Docker: core font, Latin-1 only
        pdf.base = "Helvetica"
        clean = lambda s: norm(s).encode("latin-1", "replace").decode("latin-1")
    pdf.set_auto_page_break(True, margin=15)
    pdf.add_page()
    w = pdf.w - pdf.l_margin - pdf.r_margin
    for b in blocks:
        kind = b[0]
        pdf.set_text_color(0)
        if kind == "h1":
            pdf.set_font(pdf.base, "B", 15); pdf.multi_cell(w, 8, clean(b[1]), new_x="LMARGIN", new_y="NEXT"); pdf.ln(1)
        elif kind == "h2":
            pdf.ln(2); pdf.set_font(pdf.base, "B", 11.5); pdf.set_text_color(20, 60, 120)
            pdf.multi_cell(w, 6.5, clean(b[1]), new_x="LMARGIN", new_y="NEXT")
        elif kind == "p":
            pdf.set_font(pdf.base, "", 9.5); pdf.multi_cell(w, 5, clean(b[1]), new_x="LMARGIN", new_y="NEXT"); pdf.ln(1)
        elif kind == "bullets":
            pdf.set_font(pdf.base, "", 9.5)
            for item in b[1]:
                pdf.multi_cell(w, 5, clean("•  " + str(item)), new_x="LMARGIN", new_y="NEXT")
        elif kind == "table":
            header, rows = b[1], b[2]
            if not rows:
                pdf.set_font(pdf.base, "", 9); pdf.multi_cell(w, 5, "(none)", new_x="LMARGIN", new_y="NEXT"); continue
            pdf.set_font(pdf.base, "", 7.5)
            heading = FontFace(emphasis="BOLD", fill_color=(225, 232, 245))
            with pdf.table(text_align="LEFT", line_height=4, first_row_as_headings=True,
                           headings_style=heading) as t:
                hr = t.row()
                for h in header:
                    hr.cell(clean(h))
                for r in rows:
                    row = t.row()
                    for v in r:
                        row.cell(clean(v))
            pdf.ln(2)
    pdf.output(str(path))


def build(incident_id: str) -> dict:
    d = load(incident_id)
    folder = OUT / incident_id
    folder.mkdir(parents=True, exist_ok=True)
    out = {}
    for name, fn in (("technical", technical), ("executive", executive), ("regulatory", regulatory)):
        blocks = fn(d)
        to_docx(blocks, folder / f"{name}.docx")
        to_pdf(blocks, folder / f"{name}.pdf")
        out[name] = [str(folder / f"{name}.docx"), str(folder / f"{name}.pdf")]
    return out


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    ids = sys.argv[1:] or [h["_id"] for h in tools.os_client().search(index="payrah-incidents",
                                                                       body={"size": 50})["hits"]["hits"]]
    for i in ids:
        print(i, json.dumps(build(i), indent=1))


if __name__ == "__main__":
    main()

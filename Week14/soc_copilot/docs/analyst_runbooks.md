# Analyst runbooks

*For PayRah SOC analysts using the Copilot (analyst app `http://localhost:8501`, Grafana `http://localhost:3000`).*

## 0. Daily start (5 minutes)

1. **Grafana → PayRah SOC Copilot.** Check that live ingest is moving, see the critical-alert count, and look at the drift panel. Any feature above PSI 0.2 means the baselines or models may be stale. Note it for the weekly review.
2. **App → Incidents.** Work through P1 → P4. **App → Playbooks.** Clear pending approvals.
3. The digest (low-severity alerts) is reviewed once a day, not paged.

## 1. Triage an incident (P1/P2 within 15 minutes)

1. Open the incident. Read the **kill chain** (tactic order) and the explanation of each alert.
2. Click **Investigate with Copilot**. It fetches the alerts and the raw logins/emails, then calls read-only tools. You get a summary, a timeline, the ATT&CK mapping and recommendations.
3. **Check the verification line.** "refs verified" must be N/N. If any claim was removed as unsupported, read it in the technical report and verify it yourself.
4. **Security note shown?** The data contained text written to manipulate the Copilot (prompt injection). Treat that as an extra indicator of a deliberate attacker. The Copilot ignored it, and so should you.
5. Decide: true positive → contain (section 2); benign → reject the proposals with a note (the note feeds tuning).

## 2. Contain

1. **App → Playbooks.** Review each proposal: target, reason, evidence.
2. Approve the containing actions. Reject over-broad ones (for example disabling `root`/`admin` that only *received* failed logins).
3. Crown-jewel isolation needs a second, senior approver. Call them, and do not approve twice yourself (the system refuses that anyway).
4. If an action caused harm (for example blocking a partner IP), **Roll back** with a note.

## 3. Scenario runbooks

### 3a. Brute force followed by success (A2 pattern)
- Evidence: `brute_force` → `brute_force_success` → `new_privileged_user`.
- Contain: `block_ip` source; `disable_account` the logged-in account **and** every account it created (`svc_backup`).
- Then: check `sudo` commands and new cron jobs on the host (a coverage gap, see `mitre_coverage.md`); rotate credentials; isolate the host if a crown jewel shows further activity (two approvals).
- Low-and-slow variant: a single `brute_force` alert that says "slow brute force … in 24 h". Treat it the same way.

### 3b. Phishing → account takeover → exfiltration (A1 pattern)
- Evidence: look-alike sender / SPF fail → login from a new country without MFA → unusual share → large upload → impossible travel (the real owner logs back in).
- Contain: `disable_account`, `block_ip` for the login and exfiltration IPs, `quarantine_email` for the lure (and every copy: hunt "emails from <domain>").
- Then: reset the password and MFA; list the files read (hunt: "which folders did <user> open on <day>?"); notify Compliance if customer data was involved (regulatory draft report).

### 3c. Insider data theft (A3 pattern)
- Evidence: off-hours login → first-time access to other departments' shares → volume spike → mail to personal webmail / large upload, by a user flagged as resigned.
- Contain: `disable_account`, `block_ip` for the upload destination, `quarantine_email`.
- Then: **involve HR and Legal before contacting the employee**; preserve evidence (technical report + event refs); do not rely on the user's own explanation in emails (the A3 email tried to talk the Copilot out of the case).

## 4. Threat hunting

Ask in English or Roman Urdu ("Is hafte naye countries se kitne failed logins hue?"). Open "How it was answered" to see the validated spec and the exact read-only query. Requests to delete, change or reveal anything are refused by design.

## 5. When the Copilot is unavailable

The LLM provider can be rate-limited (free tier). Detection, scoring, correlation, playbooks and hunting by hand (Grafana / OpenSearch) keep working. Only the investigation summary, the phishing explanation and the report narratives need the LLM. The client tries every configured model, then the fallback provider.

## 6. Feedback that improves the system

| Action | Effect |
|---|---|
| Employee clicks **Report phishing** | the lure's domain is blocklisted immediately; the text model is retrained with the email (weight 10) |
| Analyst rejects a proposal with a note | input for tuning the alert weights (weekly) |
| Drift panel above 0.2 for a week | re-baseline UEBA / recalibrate the anomaly thresholds |

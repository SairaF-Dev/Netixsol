# Security Fundamentals for the PayRah SOC Copilot

*Day 1, Task 1. A short primer. Each section ends with what it means for this project.*

PayRah (payments) produces about **50M log lines and 2,000 alerts a day, and 95% of the alerts are false positives**. At that ratio an analyst who spends 5 minutes per alert needs 166 hours a day just to triage. The real attacks hide in the noise. Everything below serves one goal: **fewer, better alerts, and faster investigation of the ones that matter.**

---

## 1. The SOC flow

A Security Operations Centre (SOC) runs the same loop all day:

| Step | What happens | Who / what does it today | What our Copilot changes |
|---|---|---|---|
| **1. Collect** | Logs, network flows, logins and emails are gathered in one place | SIEM agents, syslog | Kafka/Redpanda streaming pipeline (Day 1) |
| **2. Normalise & enrich** | Every source is mapped to one schema; GeoIP, asset and user context are added | SIEM parsers | Drain3 + regex → ECS, GeoIP/CMDB/HR enrichment (Day 1) |
| **3. Detect** | Rules and models raise alerts | Signature rules | Supervised IDS, anomaly detection, UEBA, phishing models (Days 2-3) |
| **4. Triage** | A Tier-1 analyst decides: real or false positive? | Humans, mostly manual | Alert scoring with a plain-language reason; target 70% fewer low-value alerts (Day 2) |
| **5. Investigate** | Tier-2 builds the story: who, what, when, how far it spread | Humans, many queries | Correlation into incidents (Day 3) + investigation agent with timeline and evidence (Day 4) |
| **6. Respond** | Contain (block IP, disable account, isolate host), then eradicate and recover | SOAR playbooks, humans | Approved, logged, reversible playbooks (Day 4) |
| **7. Report & learn** | Incident report, regulator notice, new detections | Humans | Generated reports (Day 4), evaluation and adversarial tests (Day 5) |

Analyst tiers: **Tier 1** triages alerts, **Tier 2** investigates incidents, **Tier 3** hunts threats and builds detections. The Copilot mainly removes Tier-1 noise and speeds up Tier-2 work. **A human still approves every response action.**

**For this project:** every component maps to one step of this loop, and the end-to-end evaluation (Day 5) measures the loop as a whole.

---

## 2. Common attacks on fintech

| Attack | How it works | Why fintech is a target | Signal in our data |
|---|---|---|---|
| **Phishing / credential theft** | A fake "IT support" or "account suspended" email leads to a fake login page | Staff hold access to money movement; 1 password can be enough | Email: lookalike domain, SPF/DKIM fail, mismatched Reply-To, urgent wording (often in Urdu/English mix). Login: new country, new device, no MFA |
| **Account takeover (ATO)** | Stolen credentials are used from the attacker's location | Direct access to payouts and customer data | "Impossible travel", first-seen country, new user agent |
| **Brute force / password spraying** | Many passwords against one account (brute force) or one password against many accounts (spraying) | VPN, SSH and SSO are internet-facing | Bursts of failed logins from one IP; one IP hitting many users |
| **Insider threat** | A trusted employee (often leaving) copies data | Customer KYC data and salary data have resale value | Off-hours access, file shares outside one's own department, large uploads, mail to personal accounts |
| **Data exfiltration** | Data sent out over HTTPS, email or cloud storage | PCI and customer data | Unusually large outbound flows to rare destinations |
| **Privilege escalation & persistence** | New admin account, user added to sudo group | Keeps access after a password reset | `useradd` / `usermod -aG sudo` logs right after a suspicious login |
| **DoS / DDoS** | Floods the payment API | Downtime means lost transactions and SLA penalties | Flow-rate spikes (CIC-IDS2017 DoS/DDoS classes) |
| **Web attacks** | SQL injection, XSS against merchant or API portals | Public APIs | HTTP error spikes, payload patterns (CIC-IDS2017 Web Attack classes) |
| **Fraud-adjacent abuse** | API abuse, card testing, refund abuse | Money moves directly | Transaction anomalies (outside this week's scope) |

**For this project:** the three simulated scenarios cover the first six rows. A1 is phishing → ATO → exfiltration, A2 is SSH brute force → new admin, and A3 is an insider. CIC-IDS2017 covers DoS, DDoS, port scans, bots and web attacks for the network IDS.

---

## 3. MITRE ATT&CK

**MITRE ATT&CK** is a public knowledge base of attacker behaviour seen in real intrusions. It is organised as:

* **Tactics**: the attacker's *goal* at a stage (the "why"). There are 14 in the Enterprise matrix: Reconnaissance, Resource Development, Initial Access, Execution, Persistence, Privilege Escalation, Defense Evasion, Credential Access, Discovery, Lateral Movement, Collection, Command and Control, Exfiltration, Impact.
* **Techniques / sub-techniques**: *how* the goal is reached, each with an ID, for example **T1566.002** *Phishing: Spearphishing Link*, or **T1110.001** *Brute Force: Password Guessing*.

Why SOCs use it:
1. **A common language**: "T1078 from a new country" means the same thing to every analyst, tool and report.
2. **Coverage maps**: you can see which techniques you can detect and where the gaps are (a Day 5 deliverable).
3. **Kill-chain ordering**: tactics have a natural order, so alerts can be ordered into an attack story (Day 3 correlation).

Our three scenarios in ATT&CK terms:

| Scenario | Techniques |
|---|---|
| A1 Phishing → exfil | T1566.002 Phishing link → T1078 Valid Accounts → T1039 Data from Network Shared Drive → T1048 Exfiltration over alternative protocol |
| A2 SSH brute force → admin | T1110.001 Password Guessing → T1078 Valid Accounts → T1136.001 Create Local Account → T1098 Account Manipulation |
| A3 Insider | T1078 Valid Accounts (off-hours) → T1039 Data from Network Shared Drive → T1048.003 Exfiltration over unencrypted / email channel |

---

## 4. SIEM, SOAR and UEBA

| | **SIEM** (Security Information & Event Management) | **SOAR** (Security Orchestration, Automation & Response) | **UEBA** (User & Entity Behaviour Analytics) |
|---|---|---|---|
| Job | Collect, store, search and correlate logs; run detection rules | Run response *playbooks*: enrichment, ticketing, containment | Learn what is *normal* per user/host and score deviations |
| Answers | "What happened, where, when?" | "What do we do about it, and can it be automated?" | "Is this unusual *for this person*?" |
| Examples | Splunk, Elastic Security, Microsoft Sentinel, Wazuh | Splunk SOAR, Cortex XSOAR, Tines | Exabeam, Securonix, Sentinel UEBA |
| Weakness | Rules only catch *known* patterns, and they are noisy | Automation without checks can cause outages | Needs clean baselines; drift creates false positives |
| **In this project** | Redpanda + OpenSearch + Sigma rules + correlation | Playbooks with approval, audit log and rollback (Day 4) | Per-user baselines, impossible travel, decaying risk score (Day 2) |

The **Copilot** sits on top of all three. It reads from the SIEM, uses UEBA and ML scores, proposes SOAR actions, and explains everything in plain language. A human decides.

---

## 5. MTTD and MTTR

* **MTTD (Mean Time To Detect)**: average time from the *first malicious event* to the *first alert that a human sees*.
* **MTTR (Mean Time To Respond)**: average time from *detection* to *containment*. Some teams measure to full resolution, so we state our definition: *alert → approved containment action*.

```
attack starts ──── MTTD ────► alert raised ──── MTTR ────► contained
 (first event)                (incident opened)             (playbook approved & run)
```

Why they matter: industry reports (IBM *Cost of a Data Breach*) consistently find that breaches with a **detection and containment lifecycle under 200 days cost much less** than longer ones, and that financial services carries one of the highest breach costs per incident. Every hour cut from MTTD/MTTR reduces how much data leaves.

How we measure them (Day 5): the simulator records the true start of each attack (`ground_truth.json`). MTTD = first incident alert − attack start. MTTR = playbook approval time − incident creation. They are reported per scenario together with detection rate, false positives per day, alert → incident compression and pipeline latency.

---

## Glossary

| Term | Meaning |
|---|---|
| Alert | One detection firing on one event or a small group of events |
| Incident | A group of related alerts that tell one attack story |
| False positive (FP) | An alert on benign activity. PayRah's main pain point |
| IOC | Indicator of Compromise: an IP, domain, hash or URL known to be malicious |
| TTP | Tactics, Techniques and Procedures, i.e. attacker behaviour (ATT&CK) |
| Kill chain | The ordered stages of an attack (recon → access → … → exfiltration) |
| ECS / OCSF | Common schemas for security events (we use ECS) |
| Sigma | A vendor-neutral format for SIEM detection rules |
| Playbook | A defined, repeatable response procedure |

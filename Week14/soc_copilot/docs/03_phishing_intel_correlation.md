# Day 3: Phishing detection, threat intel & MITRE, alert correlation

*Code: `soc/phishing/`, `soc/intel/`, `soc/correlation/`. Results: `data/processed/phishing_results.json`, `url_model_results.json`, `mitre_mapping_eval.json`, `ioc_eval.json`, `correlation_eval.json`.*

## 1. Phishing email detection: TF-IDF+LR vs DistilBERT vs LLM zero-shot

**Data.** Public: zefang-liu/phishing-email-dataset (Hugging Face), 17,505 emails after dedup (37% phishing), split 80/20. **UrduLish:** 40 hand-written Roman-Urdu/English emails, test only. They are 20 local-style lures (JazzCash/Easypaisa, CNIC/OTP, FBR refund, PTA SIM block, CEO gift cards, vendor IBAN change) and 20 benign ones, including hard negatives such as a bank's genuine "never share your OTP" notice. **PayRah mailbox:** 2,445 simulated emails with headers and URLs (87 phishing).

| | English test F1 (3,501) | Same 100-email sample F1 | UrduLish F1 | UrduLish false-positive rate | Speed |
|---|---|---|---|---|---|
| **TF-IDF + LR** (word 1-2 + char 3-5) | **0.988** | **0.990** | 0.766 | 45% | 280 emails/s |
| **DistilBERT** (CPU fine-tune: 3k emails, 128 tokens, 1 epoch, 25 min) | 0.942 | 0.960 | 0.667 | **100%** | 7 emails/s |
| **LLM zero-shot** (Gemini 3.5 Flash-Lite) | – | 0.928 | **0.930** | **15%** | API, ~10 req/min free |

The LLM was scored on a stratified 100-email sample (free-tier quota). The other two are reported on the same 100 emails for a fair comparison.

**What this says**
* On English corpus mail the cheap model wins. The corpus has strong lexical cues, so TF-IDF+LR beats a CPU-budget DistilBERT. DistilBERT would need a GPU run (all 14k emails, 512 tokens, 2-3 epochs) to show its usual advantage.
* **On Roman Urdu both trained models break.** They never saw it, so *the language itself* looks suspicious. DistilBERT flags every UrduLish email; TF-IDF flags 45% of the benign ones (lunch orders, leave requests, "code freeze" notices). The LLM understands the language and the lure (`u02` lottery-fee scam, `u05` CEO gift cards) and wrongly flags only 3 of 20 benign emails.
* Hard negative: the bank's "never share your OTP" notice (`u23`) scores 0.84 with TF-IDF. It contains every scam word, with the opposite meaning.

**Text + header + URL features (production scorer).** Noisy-OR of: text model, URL model (section 2), blocklist, SPF/DKIM fail, Reply-To on another domain, and a look-alike PayRah sender domain.

| PayRah mailbox (87 phishing / 2,358 benign) | Precision | Recall | FPR |
|---|---|---|---|
| Text only | 0.13 | 0.82 | 19.6% |
| Text + headers + URLs (first version) | 0.24 | 1.00 | 11.4% |
| **+ "text alone cannot alert" rule** | **1.00** | **1.00** | **0%** |

All 269 false positives of the first version were genuine vendor notices, *"Security alert: new sign-in … if this was you, ignore"*, which read exactly like phishing. Every phishing email in the mailbox carried at least one non-text signal, so the text score is now capped at 0.6 unless a URL, blocklist or header signal corroborates it. (Simulated mail is cleaner than reality; expect a residual false-positive rate in production.)

The A1 lure scores **0.9996**: text 0.68, URL 0.98, SPF fail, Reply-To on gmail.com, look-alike `payrah-secure.com`.

## 2. Malicious URLs, employee explanations, "Report phishing" loop

**URL classifier** (pirocheto/phishing-url, 7,658 train / 3,772 test, URL string only):

| Model | Precision | Recall | F1 | ROC-AUC |
|---|---|---|---|---|
| **char n-gram (2-5) TF-IDF + LR** | 0.948 | 0.932 | **0.940** | **0.985** |
| lexical features + LightGBM (explainable) | 0.875 | 0.866 | 0.870 | 0.945 |

On PayRah's own links the model ranked well (AUC 0.99) but flagged short vendor links (aws.amazon.com/n/1234 scored 0.68-0.79; precision 0.11). This is domain shift. A **reputation layer** (PayRah + trusted vendor domains) fixed it (precision 1.0). The lexical model produces the human-readable red flags, for example for the A1 link: *"mentions 'payrah' but the real website is 'account-verify.top'; uses the '.top' ending, popular with throw-away scam sites; contains words like 'login'/'verify'; is not encrypted."*

**Employee-friendly explanation (LLM, in the email's own language)**, for the A1 lure:
> **Yeh email ek scam hai aur password churaane ki koshish hai.** Sender asli PayRah team nahi hai… Link mein jo website di gayi hai woh PayRah ki nahi hai, scammer ki hai. *Kya karein:* Is email par click mat karein, koi password na dein, aur ise foran delete kar dein.

**"Report phishing" feedback loop.** A report blocklists the lure's domain at once and retrains the text model with the email at weight 10. Demo: the most-missed UrduLish lure (`u03`, a fake HR salary letter) went from text score **0.19 → 0.97** after one report. An *unseen variant* from the same campaign (new wording, `payrah-payroll.portal-docs.top`) went from score 0.989 (caught only by the URL) to **1.0**, caught by the text model (0.15 → 0.86) **and** the blocklist.

## 3. Threat intel: MITRE ATT&CK RAG and IOC extraction

**MITRE RAG.** Knowledge base: the official enterprise-attack STIX bundle, 706 techniques (not revoked/deprecated), embedded with all-MiniLM-L6-v2. The LLM must choose from the retrieved candidates and cannot invent an ID.

| On 19 analyst-queue alerts (gold = analyst mapping) | Exact | Parent technique |
|---|---|---|
| Retrieval only (top-1), raw alert text | – | 5% |
| RAG, raw alert text (top-8) | 11% | 16% |
| **RAG + LLM query rewrite (top-15)** | **47%** | **58%** (68% with 2 reviewed alternatives) |
| Retrieval recall of the correct parent | 26% → **79%** | |

Alert text is full of names and IPs, while ATT&CK descriptions are generic ("Adversaries may…"). Rewriting the alert into ATT&CK vocabulary first was the single biggest gain. Two "errors" are arguably better than the gold label: *T1684.002 Email Spoofing* for a spoofed look-alike sender, and *T1567 Exfiltration Over Web Service* for mail to Gmail. They are counted separately and marked as post-hoc. The Copilot also overwrites any ATT&CK name with the official one.

**IOC extraction** on 10 hand-written CTI reports with gold IOC lists. The reports include traps: defanged values (`hxxp`, `[.]`), version numbers that look like IPs, file names that look like domains, private IPs, and benign services named as context.

| | Precision | Recall |
|---|---|---|
| Regex + refang + filters | **1.00** | **1.00** |
| LLM extraction | 0.89 | 0.97 |

Caveat: the regex and the test reports were written by the same author, so 100% is optimistic. The LLM's errors are judgement calls (listing gmail.com or api.telegram.org as IOCs), not parsing. Four regex bugs were found and fixed on the way: sentence-final IPs, e-mail local parts read as domains, scheme-less shortener links, and an over-broad "version" filter that dropped `posts to 162.0.229.118`.

## 4. Alert correlation → incidents

`soc/correlation/correlate.py`: alerts become nodes. Two alerts are linked if they share a **user, host or IP** and are ≤ 8 h apart. Entities seen in > 15% of alerts are ignored (high-degree cut). Only analyst-queue alerts form incidents; digest alerts attach as context but never bridge two incidents. Each connected component is one incident, ordered by kill-chain stage (credential access is placed before initial access, because guessing a password comes before getting in) and given a priority (max score + 5 per extra tactic + 10 for exfiltration/privilege escalation).

| | |
|---|---|
| Raw rule alerts (7 days) | 1,019 |
| Scored alerts | 79 |
| Analyst-queue alerts | 19 |
| **Incidents** | **3** (≈ 340 raw alerts per incident) |

## 5. Attack scenarios: each one is exactly 1 incident

| Attack | Incident alerts | Kill chain | Completeness | Purity | Priority |
|---|---|---|---|---|---|
| A1 phishing → account takeover → exfiltration | 7 (+1 context) | initial access → collection → exfiltration | 100% | 100% | P1 |
| A2 SSH brute force → new admin | 4 | credential access → initial access → persistence → privilege escalation | 100% | 100% | P1 |
| A3 insider | 8 | initial access → collection → exfiltration | 100% | 100% | P1 |

Verified by `tests/test_scenarios.py` (4 tests), which also runs in CI after a full replay. Two pipeline bugs surfaced here: old Kafka messages being re-indexed as duplicates, and a cross-topic race that lost A1's exfiltration stage. The fix for the race was to resolve VPN leases in event time inside UEBA.

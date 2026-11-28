# Model cards

One card per model. Format: *purpose · data · method · results · limits · do not use for*. All numbers come from `data/processed/*.json`; the commands that reproduce them are listed.

---

## 1. Network IDS (supervised): LightGBM, with RF and XGBoost as baselines
`python -m soc.detection.ids` · artefact `models/ids_lightgbm.joblib`

| | |
|---|---|
| **Purpose** | Classify network flows (CICFlowMeter features) as benign or a known attack family. |
| **Data** | CIC-IDS2017 (public). 2.50M flows after dedup/cleaning, 69 features. Trained on benign + DoS Hulk/GoldenEye/slowloris/Slowhttptest, DDoS, FTP-/SSH-Patator (train 287k / test 123k). PortScan, Bot, Web attacks, Infiltration and Heartbleed were held out as "unseen". |
| **Method** | 300 trees, √-balanced sample weights (full balanced weights made it diverge). Threshold set by an alert budget of ≤ 50 FP/day. |
| **Results** | Macro-F1 **0.998**; detection **99.92%** at **45 FP/day** (454k benign flows/day). RF 99.61% / XGB 99.89% at the same budget. |
| **Explainability** | TreeSHAP. Global top features: Destination Port, Init_Win_bytes_forward, min_seg_size_forward. Per-alert reasons such as "FTP-Patator: Destination Port = 21, Max Packet Length = 34". |
| **Limits** | **Shortcut features.** Changing only the destination port drops detection to **33.8%**; port + TCP window + timing together → **0.02%** (adversarial test). Unseen families: 0-48% detected. CIC-IDS2017 is a 2017 lab network, not PayRah traffic. |
| **Hardened variant** | Without port/window features and with augmented attack copies: **99.6%** under all perturbations, at a benign FPR of 0.29% (≈1,300 FP/day, against 71 before). Recommended only together with correlation, so single-flow alerts do not page. |
| **Do not use for** | Unseen attack families; blocking decisions on its own; traffic from other networks without re-validation. |

## 2. Anomaly detectors: autoencoder, Isolation Forest, One-Class SVM
`python -m soc.detection.anomaly` · artefacts `models/anomaly_autoencoder.pt`, `models/anomaly_iforest.joblib`

| | |
|---|---|
| **Purpose** | Flag flows unlike normal traffic (a zero-day signal). |
| **Data** | Trained on CIC-IDS2017 **Monday only** (200k benign flows); never sees an attack. |
| **Results** | ROC-AUC: AE **0.926**, IF 0.829, OCSVM 0.766. At the 99.5th-percentile threshold: 5,400-13,700 FP/day. Unseen **Heartbleed 91-100%** and **Infiltration 56-72%** detected, where the supervised IDS gets 0%. PortScan/Bot ≈ 0%. |
| **Limits** | Day-to-day drift: FPR 1.2-3.0% on Tue-Fri against 0.5% on Monday. Per-flow scores miss attacks that are only visible across many flows. |
| **Use as** | A low-priority hunting feed, correlated with other signals; never paging on its own. |

## 3. Log anomaly: per-host template z-scores (production) vs DeepLog
`python -m soc.detection.log_anomaly`

| | |
|---|---|
| **Data** | Drain3 template ids of PayRah's simulated logs; train days 1-6, test day 7 (747 host-windows, 16 attack windows). |
| **Results** | Host z-score threshold: **P 1.00 / R 0.75 / 0 FP windows**. Raw-count Isolation Forest P 0.17 / R 0.06 (saturates beyond the training range). DeepLog LSTM P 0.07 / R 0.13, 25 FP windows/day (PayRah logs have no fixed workflow order). |
| **Limits** | Needs a per-host, per-time-block baseline; A1's file reads look like a busy finance hour in counts alone. |

## 4. UEBA and alert scoring (rules + statistics, not trained models)
`soc/detection/ueba.py`, `soc/detection/scoring.py`

| | |
|---|---|
| **Purpose** | "Unusual for this person" detections, a decaying risk score (half-life 12 h), and 0-100 alert severity with a plain-language reason. |
| **Results** | 3/3 attacks, peak risk 154 / 114 / 79 against ≤ 10 for everyone else; 2 benign alerts in 5 days (digest only). Queue 145.6 → **2.7 alerts/day**; low-value alerts −100% (target −70%). |
| **Fixes from adversarial tests** | A 24-hour window (≥ 40 failures/IP) catches low-and-slow brute force (1 try every 3 min for 10 h), which the 10-minute rule missed. Adds 0 false positives. |
| **Limits** | 2-day warm-up; new joiners have no baseline; weekend behaviour drifts (PSI up to 2.8), so day-type-aware baselines are next; a patient insider spreading access over weeks stays under the per-hour rule. |

## 5. Phishing email classifiers
`python -m soc.phishing.compare` · artefact `models/phish_tfidf_lr.joblib`, `models/distilbert_phish/`

| Model | English test F1 (3,501) | Same 100-email sample F1 | UrduLish F1 / FPR (40) | Speed |
|---|---|---|---|---|
| **TF-IDF (word + char) + LR**, production text model | **0.988** | 0.990 | 0.766 / 45% | 280 emails/s |
| DistilBERT, fine-tuned on CPU (3k emails, 128 tokens, 1 epoch) | 0.942 | 0.960 | 0.667 / **100%** | 7 emails/s |
| LLM zero-shot (Gemini 3.5 Flash-Lite) | – | 0.928 | **0.930 / 15%** | API, rate-limited |

| | |
|---|---|
| **Data** | zefang-liu/phishing-email-dataset (Hugging Face, LGPL-3.0; 17.5k after dedup); 40 hand-written UrduLish emails (test only); the simulated PayRah mailbox with headers. |
| **Production scorer** | Noisy-OR of text, URL model, blocklist and header flags (SPF/DKIM fail, Reply-To mismatch, look-alike PayRah domain). **Text alone cannot reach the alert threshold.** Without corroboration it caps at 0.6, because genuine vendor "new sign-in" notices read like phishing (269 false positives before this rule, 0 after). PayRah mailbox: precision 1.0, recall 1.0 (simulated, clean). |
| **Feedback loop** | "Report phishing" blocklists the lure's domain at once and retrains with weight 10. One report moved the reported email from 0.19 to 0.97, and an unseen variant from the same campaign was caught by text and blocklist. |
| **Limits** | English-trained models treat Roman Urdu itself as suspicious (FPR 45-100%); the CPU DistilBERT is under-trained (a GPU run on all 14k emails at 512 tokens should be done before relying on it); the LLM is the best on UrduLish but rate-limited and sends mail content to a third party (not acceptable for real mail without a data agreement). |

## 6. Malicious URL classifier
`python -m soc.phishing.url_model` · artefact `models/url_model.joblib`

| | |
|---|---|
| **Data** | pirocheto/phishing-url (Hugging Face, CC-BY-4.0): 7,658 train / 3,772 test, balanced. Only the URL string is used (page-content and third-party features are ignored: not available in real time and prone to leakage). |
| **Results** | Char n-gram TF-IDF + LR **F1 0.940, ROC-AUC 0.985**; lexical-feature LightGBM F1 0.870 (used for the human-readable red flags). |
| **Reputation layer** | Without an allowlist of PayRah and trusted vendor domains, short vendor links scored 0.5-0.8 (precision 0.11 on the PayRah mailbox, a domain shift); with it, 1.0. |
| **Limits** | A brand name in the host triggers a flag (a brand only in the path does not); new legitimate vendors must be added to the allowlist. |

## 7. MITRE ATT&CK mapping (RAG) and IOC extraction
`python -m soc.intel.mitre`, `python -m soc.intel.ioc`

| | |
|---|---|
| **MITRE RAG** | 706 techniques indexed (all-MiniLM-L6-v2). LLM query rewrite → top-15 → the LLM chooses among the candidates only. On 19 alerts: exact 47%, **parent 58%**, 68% including two reviewed alternatives (T1684.002 Email Spoofing, T1567 Exfiltration Over Web Service). Retrieval recall@15 79%. Without the rewrite: 16%. |
| **IOC extraction** | Regex with refanging and filters for versions, file names, private IPs and benign services: **P 1.00 / R 1.00** on 10 hand-written reports (written by the same author as the regex: optimistic). LLM: P 0.89 / R 0.97 (judgement errors such as listing gmail.com). |

## 8. LLM use (Copilot, hunting, explanations, reports)

| | |
|---|---|
| **Models** | Gemini 3.5 Flash → 3.5 Flash-Lite → 3.1 Flash-Lite (free tier; each has its own quota) → Groq gpt-oss-120b fallback. Low reasoning effort. Every call is cached. |
| **Guardrails** | Read-only tools, injection scrubbing, PII masking, evidence verification, spec-validated hunting, human-approved actions, audit log. |
| **Results** | Investigations: 64/65 cited refs valid, technique recall 11/11, 6 injection phrases blocked with verdicts held. Hunting: 28/30 + 5/5 held-out; 3/3 unsafe refused. |
| **Limits** | Free-tier quotas (a whole day's evaluation can exhaust one model); non-deterministic wording; host names sometimes replaced by IPs in reports. |

"""Run the Sigma rules in soc/detection/sigma/ against OpenSearch.

pySigma's OpenSearch backend turns each YAML rule into a Lucene query. The rules already
use our ECS field names, so no field-mapping pipeline is needed. Every matching event
becomes one alert, which is how a plain rule-based SIEM behaves: the baseline that the
scored queue (soc.detection.scoring) is compared with.

    python -m soc.detection.sigma_rules
"""
from __future__ import annotations

import json
from pathlib import Path

from opensearchpy import OpenSearch, helpers
from sigma.backends.opensearch import OpensearchLuceneBackend
from sigma.collection import SigmaCollection

from soc import config

RULES = Path(__file__).parent / "sigma"


def compile_rules() -> list[dict]:
    backend = OpensearchLuceneBackend()
    out = []
    for f in sorted(RULES.glob("*.yml")):
        coll = SigmaCollection.from_yaml(f.read_text())
        rule = coll.rules[0]
        query = backend.convert(coll)[0]
        out.append({"file": f.name, "title": rule.title, "level": str(rule.level.name).lower(),
                    "tags": [str(t) for t in rule.tags], "lucene": query})
    return out


def run(os_: OpenSearch | None = None) -> list[dict]:
    os_ = os_ or OpenSearch(config.OPENSEARCH_URL, timeout=60)
    alerts = []
    for r in compile_rules():
        q = {"query": {"query_string": {"query": r["lucene"]}}}
        for h in helpers.scan(os_, index="payrah-logins,payrah-logs,payrah-emails", query=q):
            s = h["_source"]
            alerts.append({
                "@timestamp": s["@timestamp"], "rule": r["title"], "source": "sigma", "level": r["level"],
                "tags": r["tags"], "user": (s.get("user") or {}).get("name"),
                "host": (s.get("host") or {}).get("name"), "src_ip": (s.get("source") or {}).get("ip"),
                "evidence": [f"{h['_index']}/{h['_id']}"],
                "reason": f"Sigma rule '{r['title']}' matched",
            })
    return alerts


def main():
    rules = compile_rules()
    for r in rules:
        print(f"{r['file']:32s} -> {r['lucene']}")
    alerts = run()
    (config.PROCESSED / "sigma_alerts.jsonl").write_text("\n".join(json.dumps(a) for a in alerts))
    import pandas as pd
    df = pd.DataFrame(alerts)
    df["day"] = pd.to_datetime(df["@timestamp"], format="ISO8601", utc=True).dt.tz_convert("Asia/Karachi").dt.date
    print(f"\n{len(df)} Sigma alerts")
    print(df.groupby(["day", "rule"]).size().unstack(fill_value=0).to_string())


if __name__ == "__main__":
    main()

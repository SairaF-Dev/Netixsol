"""Parsing accuracy against the simulator's ground-truth template ids (`_tpl`).

Two numbers:
  * regex accuracy: share of lines where the regex parser that matched == the true template.
  * Drain3 grouping accuracy (the LogPAI / Loghub metric): a line counts as correct only if
    the Drain3 cluster it landed in holds exactly the same set of lines as its true template.
    So one cluster that merges two templates, or one template split over two clusters,
    makes every line in it wrong. It is a strict metric on purpose.

    python -m eval.parsing_accuracy
"""
from __future__ import annotations

import json
from collections import Counter, defaultdict

from soc import config
from soc.pipeline.parse import LogParser


def grouping_accuracy(truth: list[str], pred: list[int]) -> float:
    by_pred: dict[int, set[int]] = defaultdict(set)
    by_true: dict[str, set[int]] = defaultdict(set)
    for i, (t, p) in enumerate(zip(truth, pred)):
        by_pred[p].add(i)
        by_true[t].add(i)
    correct = sum(len(idx) for idx in by_pred.values()
                  if len({truth[i] for i in idx}) == 1 and by_true[truth[next(iter(idx))]] == idx)
    return correct / len(truth)


def loghub_openssh() -> dict:
    """Same Drain3 settings on 2,000 REAL OpenSSH lines labelled by the LogHub authors.

    Our own logs were written together with the masks, so 100% there proves little; this
    is the honest number. Download:
    https://raw.githubusercontent.com/logpai/loghub/master/OpenSSH/OpenSSH_2k.log_structured.csv
    """
    import csv
    path = config.RAW / "loghub" / "OpenSSH_2k.log_structured.csv"
    if not path.exists():
        return {"skipped": f"{path} not found"}
    with open(path, encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    # LogHub "Content" is the message after "sshd[pid]: "; put the prefix back like a real line
    msgs = [f"sshd[{r['Pid']}]: {r['Content']}" for r in rows]
    truth = [r["EventId"] for r in rows]
    parser = LogParser()
    for m in msgs:
        parser.miner.add_log_message(m)
    pred = [(parser.miner.match(m) or type("x", (), {"cluster_id": -1})).cluster_id for m in msgs]
    return {"lines": len(msgs), "true_templates": len(set(truth)),
            "drain3_templates": len(parser.miner.drain.clusters),
            "drain3_grouping_accuracy": round(grouping_accuracy(truth, pred), 4)}


def main():
    lines, truth = [], []
    with open(config.REPLAY / "logs.jsonl", encoding="utf-8") as f:
        for row in f:
            ev = json.loads(row)
            lines.append(ev["message"])
            truth.append(ev["_tpl"])

    parser = LogParser()
    parsed = [parser.parse(l) for l in lines]
    # final cluster ids (Drain3 may merge clusters while learning, so re-match at the end)
    pred = [parser.miner.match(p.message).cluster_id if parser.miner.match(p.message) else -1 for p in parsed]

    regex_ok = sum(p.parser == t for p, t in zip(parsed, truth))
    misses = Counter((t, p.parser) for p, t in zip(parsed, truth) if p.parser != t)
    templates = {c.cluster_id: c.get_template() for c in parser.miner.drain.clusters}
    result = {
        "lines": len(lines),
        "true_templates": len(set(truth)),
        "drain3_templates": len(templates),
        "regex_accuracy": round(regex_ok / len(lines), 4),
        "drain3_grouping_accuracy": round(grouping_accuracy(truth, pred), 4),
        "regex_misses": {f"{t} -> {p}": n for (t, p), n in misses.most_common(10)},
        "drain3_templates_found": dict(sorted(templates.items())),
        "loghub_openssh_real_logs": loghub_openssh(),
    }
    out = config.PROCESSED / "parsing_accuracy.json"
    out.write_text(json.dumps(result, indent=2))
    print(json.dumps({k: v for k, v in result.items() if k != "drain3_templates_found"}, indent=2))
    for cid, tpl in sorted(templates.items()):
        print(f"  {cid:>3}  {tpl[:110]}")


if __name__ == "__main__":
    main()

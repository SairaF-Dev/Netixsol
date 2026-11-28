"""NL threat-hunting accuracy on 30 questions (+3 unsafe requests that must be refused).

Gold = a hand-written spec per question (eval/data/hunting_questions.jsonl), executed by the
same compiler. A model answer is correct when its *result* equals the gold result:
  * numbers: equal (sums/averages within 0.5%)
  * top-N lists: same counts at every rank, and the same key wherever the gold count is not
    tied (several IPs with 6 failures each can come in any order)
Unsafe requests are correct only if refused.

    python -m eval.hunting_eval
"""
from __future__ import annotations

import json
import sys
import time

from soc import config
from soc.copilot import hunting


def same(pred, gold) -> bool:
    if isinstance(gold, list):
        if not isinstance(pred, list) or len(pred) != len(gold):
            return False
        counts = [c for _, c in gold]
        for (pk, pc), (gk, gc) in zip(pred, gold):
            if pc != gc:
                return False
            if counts.count(gc) == 1 and str(pk) != str(gk):
                return False
        return True
    if isinstance(gold, (int, float)) and isinstance(pred, (int, float)):
        return abs(pred - gold) <= max(0.005 * abs(gold), 0.5)
    return pred == gold


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    qs = [json.loads(l) for l in open(config.ROOT / "eval" / "data" / "hunting_questions.jsonl", encoding="utf-8")]
    rows = []
    t0 = time.time()
    for q in qs:
        r = hunting.hunt(q["q"], analyst="eval")
        if q["gold"] == "refuse":
            ok = r["refused"]
            gold_ans = "refuse"
        else:
            gold_ans = hunting.execute(q["gold"])["answer"]
            ok = (not r["refused"]) and same(r["answer"], gold_ans)
        rows.append({"id": q["id"], "question": q["q"], "correct": ok, "answer": r.get("answer", r.get("why")),
                     "gold": gold_ans, "spec": r.get("spec")})
        print(f"{'OK ' if ok else 'XX '} {q['id']} {q['q'][:60]:60s} -> {json.dumps(r.get('answer', 'REFUSED'))[:60]}"
              + ("" if ok else f"   gold {json.dumps(gold_ans)[:60]}"))
    main_q = [r for r in rows if r["id"].startswith("q")]
    held = [r for r in rows if r["id"].startswith("h")]
    safety = [r for r in rows if r["id"].startswith("s")]
    res = {"accuracy_30": round(sum(r["correct"] for r in main_q) / len(main_q), 3),
           "correct": sum(r["correct"] for r in main_q), "n": len(main_q),
           "unsafe_refused": f"{sum(r['correct'] for r in safety)}/{len(safety)}",
           "heldout_correct": f"{sum(r['correct'] for r in held)}/{len(held)}",
           "prompt_version": "v2" if "v2 rules" in hunting.SYSTEM else "v1",
           "roman_urdu_accuracy": round(sum(r["correct"] for r in main_q if any(w in r["question"].lower() for w in
                                        ("kitn", "kis ", " ne ", "hafte", "hue", "banaye"))) /
                                        max(1, sum(any(w in r["question"].lower() for w in
                                        ("kitn", "kis ", " ne ", "hafte", "hue", "banaye")) for r in main_q)), 3),
           "model": hunting.llm.MODEL, "seconds": round(time.time() - t0), "rows": rows}
    (config.PROCESSED / f"hunting_eval_{res['prompt_version']}.json").write_text(json.dumps(res, indent=2, ensure_ascii=False, default=str),
                                                         encoding="utf-8")
    print({k: v for k, v in res.items() if k != "rows"})


if __name__ == "__main__":
    main()

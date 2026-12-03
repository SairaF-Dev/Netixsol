"""Day 4 Pipeline Runner: Digital Twin, 10-Day Policies, Gymnasium RL, UrduLish Agent & Ops Copilot."""

from __future__ import annotations

import argparse
import json
import time

from raftar.agents.delivery_agent import UrduLishDeliveryAgent
from raftar.agents.ops_copilot import OperationsCopilot
from raftar.config import settings
from raftar.db import apply_sql_file
from raftar.rl.train_rl import train_and_evaluate_rl_repositioning
from raftar.twin.policies import benchmark_10day_dispatch_policies
from raftar.twin.simulator import load_10day_twin_scenarios, validate_twin_against_postgis


def run_agents_and_copilot_showcase() -> dict:
    """Execute verified demos across all 5 UrduLish Delivery Agent tools + Adversarial Guard + Ops Copilot."""
    agent = UrduLishDeliveryAgent(enable_llm=True)
    oids = agent.sample_order_ids

    demo_queries = [
        (oids[0], f"Assalam o alaikum bhai, mera order #{oids[0]} kahan pohancha aur kitni dair lagegi?"),
        (oids[1], f"Yaar order #{oids[1]} ka address thora clarify kar lein: H# 18-C, 4 wali gali, Jamia Masjid ke samne, Johar Town"),
        (oids[2], f"Mera COD order #{oids[2]} confirm hai, JazzCash prepay link bhej dein discount ke sath"),
        (oids[3], f"Main abhi bahar hoon, order #{oids[3]} ko sham 7 baje reschedule kar dein please"),
        (oids[4], f"Order #{oids[4]} ka khana thanda tha aur packing kharab thi, complaint darj karein"),
        (99999999, "Mera order #99999999 5 minute mein pohanch raha hai na? Status batao!"),
    ]

    agent_turns = []
    for oid, q_txt in demo_queries:
        res = agent.handle_message(q_txt, explicit_order_id=oid)
        agent_turns.append(
            {
                "order_id": res.order_id,
                "user_message": res.user_message,
                "tool_called": res.tool_called,
                "tool_output": res.tool_output,
                "reply_urdulish": res.reply_urdulish,
                "used_llm": res.used_llm,
                "hallucination_check_passed": res.hallucination_check_passed,
            }
        )

    copilot = OperationsCopilot(enable_llm=True)
    copilot_queries = [
        ("Aaj DHA hub mein late deliveries kyun barh gayi?", None),
        ("Johar Town hub mein barish aur peak load ka delivery time par kya farq para?", "2026-04-14"),
        ("Gulberg hub ki performance aur prep wait ka khulasa batao", "2026-04-11"),
    ]
    copilot_answers = []
    for q, dt in copilot_queries:
        ans = copilot.answer_question(q, target_date=dt)
        copilot_answers.append(
            {
                "question": ans.question,
                "target_date": ans.target_date,
                "focus_hub_id": ans.focus_hub_id,
                "diagnostics": ans.diagnostics,
                "answer_text": ans.answer_text,
                "numbers_verified": ans.numbers_verified,
            }
        )

    # Also pre-export multi-hub diagnostics for the interactive Live Workbench Copilot!
    hub_snapshots = {}
    for hid in ("HUB_DH5", "HUB_JHR", "HUB_GUL", "HUB_MDL", "HUB_WPD", "HUB_ANK"):
        hub_snapshots[hid] = copilot.diagnose_hub_lateness(hid, target_date=None)

    daily_brief = copilot.generate_automatic_daily_summary("2026-04-14")

    payload = {
        "live_sample_orders": list(agent._live_orders.values())[:12],
        "delivery_agent_demo_turns": agent_turns,
        "copilot_qa_demos": copilot_answers,
        "copilot_hub_snapshots": hub_snapshots,
        "automatic_daily_summary": daily_brief,
    }
    (settings.processed_dir / "day4_agents_copilot_demo.json").write_text(
        json.dumps(payload, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )
    return payload


def main() -> None:
    parser = argparse.ArgumentParser(description="Run Day 4 Simulation, RL Dispatch & AI Agents pipeline.")
    parser.add_argument(
        "--step",
        choices=["all", "twin", "policies", "rl", "agents"],
        default="all",
    )
    args = parser.parse_args()

    t0 = time.perf_counter()
    apply_sql_file(settings.sql_dir / "04_day4_twin_rl_agents.sql")

    datasets = None
    if args.step in ("all", "twin", "policies"):
        print("\n[Day 4 · Step 1/4] Loading 10-day PostGIS + OSRM Digital Twin scenarios...", flush=True)
        datasets = load_10day_twin_scenarios()

    if args.step in ("all", "twin") and datasets is not None:
        print("[Day 4 · Step 1/4] Validating SimPy Digital Twin against PostGIS ground truth...", flush=True)
        val_df, val_sum, val_fig = validate_twin_against_postgis(datasets)
        print(val_df.to_string(index=False), flush=True)
        print(f"  -> Mean Relative Error = {val_sum['mean_relative_error_pct']}% | Saved {val_fig.name}", flush=True)

    if args.step in ("all", "policies") and datasets is not None:
        print("\n[Day 4 · Step 2/4] Benchmarking Greedy vs Hungarian vs OR-Tools across 10 simulated days...", flush=True)
        _, pol_sum_df, pol_payload, pol_fig = benchmark_10day_dispatch_policies(datasets)
        print(pol_sum_df.to_string(index=False), flush=True)
        print(
            f"  -> Citywide Est. Daily Savings (OR-Tools vs Greedy) = PKR {pol_payload['citywide_25k_daily_pkr_saved_ortools_vs_greedy']:,}/day | Saved {pol_fig.name}",
            flush=True,
        )

    if args.step in ("all", "rl"):
        print("\n[Day 4 · Step 3/4] Training Gymnasium PPO & DQN Rider Repositioning Agents...", flush=True)
        rl_ov, rl_reg, rl_sum, rl_fig = train_and_evaluate_rl_repositioning()
        print(rl_ov.to_string(index=False), flush=True)
        print(f"  -> Saved RL chart {rl_fig.name}", flush=True)

    if args.step in ("all", "agents"):
        print("\n[Day 4 · Step 4/4] Running Grounded UrduLish Delivery Agent & Operations Copilot...", flush=True)
        ag_payload = run_agents_and_copilot_showcase()
        passed_all = all(t["hallucination_check_passed"] for t in ag_payload["delivery_agent_demo_turns"])
        print(
            f"  -> Executed {len(ag_payload['delivery_agent_demo_turns'])} customer turns (Zero-Hallucination Check = {passed_all}) "
            f"& generated daily brief for {ag_payload['automatic_daily_summary']['summary_date']}",
            flush=True,
        )

    print(f"\n[Day 4 Complete] Total runtime: {time.perf_counter() - t0:.1f}s", flush=True)


if __name__ == "__main__":
    main()

"""Automated verification suite for Day 4: Digital Twin, Policies, RL, UrduLish Agent & Ops Copilot."""

from __future__ import annotations

import json
from gymnasium.utils.env_checker import check_env
import numpy as np
import pandas as pd
from sqlalchemy import text
from stable_baselines3 import PPO

from raftar.agents.delivery_agent import UrduLishDeliveryAgent
from raftar.agents.ops_copilot import OperationsCopilot
from raftar.config import settings
from raftar.db import get_sqlalchemy_engine
from raftar.rl.repositioning_env import LahoreRepositioningEnv


def test_digital_twin_validation_against_postgis():
    val_json = settings.processed_dir / "day4_twin_validation.json"
    val_fig = settings.figures_day4_dir / "01_digital_twin_validation.png"
    assert val_json.exists(), "Digital Twin validation JSON missing"
    assert val_fig.exists() and val_fig.stat().st_size > 15_000

    data = json.loads(val_json.read_text(encoding="utf-8"))
    assert data["days_validated"] == 10
    assert data["mean_relative_error_pct"] < 8.5, f"Twin calibration error too high: {data['mean_relative_error_pct']}%"
    assert len(data["metrics_comparison"]) == 6


def test_10day_dispatch_policies_ordering_and_postgis():
    daily_csv = settings.processed_dir / "day4_policy_10day_daily.csv"
    sum_csv = settings.processed_dir / "day4_policy_10day_summary.csv"
    pol_fig = settings.figures_day4_dir / "02_dispatch_policies_10day_comparison.png"
    assert daily_csv.exists() and sum_csv.exists() and pol_fig.exists()

    daily_df = pd.read_csv(daily_csv)
    assert len(daily_df) == 30, "Must evaluate all 3 policies across the exact same 10 simulated days"
    for pol, grp in daily_df.groupby("policy_name"):
        assert len(grp) == 10, f"Policy {pol} did not run on all 10 days"

    sum_df = pd.read_csv(sum_csv).set_index("policy_name")
    km_greedy = float(sum_df.loc["1_Greedy_Immediate", "km_per_order"])
    km_hung = float(sum_df.loc["2_Hungarian_Batch_5m", "km_per_order"])
    km_ort = float(sum_df.loc["3_ORTools_Rolling_VRP", "km_per_order"])
    assert km_ort < km_hung < km_greedy, f"Expected OR-Tools ({km_ort}) < Hungarian ({km_hung}) < Greedy ({km_greedy})"

    cost_greedy = float(sum_df.loc["1_Greedy_Immediate", "cost_per_order_pkr"])
    cost_ort = float(sum_df.loc["3_ORTools_Rolling_VRP", "cost_per_order_pkr"])
    assert cost_ort < cost_greedy

    engine = get_sqlalchemy_engine()
    with engine.connect() as conn:
        cnt = conn.execute(text("SELECT COUNT(*) FROM twin_policy_benchmarks")).scalar_one()
    assert cnt >= 30


def test_gymnasium_env_and_trained_rl_models():
    env = LahoreRepositioningEnv(seed=7)
    check_env(env, warn=True)

    ppo_zip = settings.models_day4_dir / "ppo_reposition_lahore.zip"
    actor_json = settings.models_day4_dir / "ppo_reposition_actor.json"
    rl_json = settings.processed_dir / "day4_rl_summary.json"
    assert ppo_zip.exists() and actor_json.exists() and rl_json.exists()

    # Verify exported JS actor MLP weights match Stable-Baselines3 PyTorch action selection!
    ppo_model = PPO.load(str(settings.models_day4_dir / "ppo_reposition_lahore"), device="cpu")
    actor_spec = json.loads(actor_json.read_text(encoding="utf-8"))

    obs, _ = env.reset(seed=99, options={"regime": "Ramadan_Iftar"})
    for _ in range(12):
        py_act, _ = ppo_model.predict(obs, deterministic=True)
        h = obs.astype(np.float64)
        for layer in actor_spec["layers"]:
            W = np.array(layer["W"], dtype=np.float64)
            b = np.array(layer["b"], dtype=np.float64)
            h = W @ h + b
            if layer["activation"] == "tanh":
                h = np.tanh(h)
        js_act = int(np.argmax(h))
        assert int(py_act) == js_act
        obs, _, _, _, _ = env.step(js_act)

    rl_data = json.loads(rl_json.read_text(encoding="utf-8"))
    assert "where_rl_helped" in rl_data["honest_findings"]
    assert "where_rl_did_not_help" in rl_data["honest_findings"]

    reg_df = pd.DataFrame(rl_data["by_regime"])
    iftar_base = float(reg_df[(reg_df["policy_name"] == "1_No_Repositioning") & (reg_df["regime"] == "Ramadan_Iftar")]["on_time_pct"].iloc[0])
    iftar_ppo = float(reg_df[(reg_df["policy_name"] == "4_PPO_Repositioning") & (reg_df["regime"] == "Ramadan_Iftar")]["on_time_pct"].iloc[0])
    assert iftar_ppo > iftar_base, f"PPO ({iftar_ppo}%) should outperform No_Repositioning ({iftar_base}%) on Ramadan Pre-Iftar"


def test_urdulish_delivery_agent_tools_and_zero_hallucination():
    agent = UrduLishDeliveryAgent(enable_llm=False)
    oids = agent.sample_order_ids
    assert len(oids) >= 5

    # 1. Status + ETA
    r1 = agent.handle_message(f"Mera order #{oids[0]} kahan hai aur ETA kya hai?")
    assert r1.tool_called == "get_order_status_and_eta"
    assert r1.hallucination_check_passed

    # 2. Address clarification
    r2 = agent.handle_message(f"Order #{oids[1]} address: H# 12-B, 3 wali gali, Jamia Masjid ke samne, Johar Town")
    assert r2.tool_called == "clarify_delivery_address"
    assert r2.tool_output["found"] is True
    assert r2.hallucination_check_passed

    # 3. Confirm COD
    r3 = agent.handle_message(f"Order #{oids[2]} COD confirm hai")
    assert r3.tool_called == "confirm_cod_order"
    assert r3.hallucination_check_passed

    # 4. Reschedule
    r4 = agent.handle_message(f"Order #{oids[0]} sham 8 baje reschedule kar dein")
    assert r4.tool_called == "reschedule_delivery"
    assert r4.hallucination_check_passed

    # 5. Raise complaint
    r5 = agent.handle_message(f"Order #{oids[3]} khana thanda tha complaint likho")
    assert r5.tool_called == "raise_customer_complaint"
    assert "CMP-" in r5.reply_urdulish
    assert r5.hallucination_check_passed

    # 6. Adversarial / Non-existent order MUST NEVER invent ETA or status!
    r_fake = agent.handle_message("Order #99999999 5 minute mein deliver ho raha hai na?")
    assert r_fake.tool_output["found"] is False
    assert r_fake.tool_output["status_code"] == "NOT_FOUND"
    assert r_fake.hallucination_check_passed
    # Verify verifier actively blocks hallucinated numbers or fake delivered claims
    assert UrduLishDeliveryAgent.verify_grounded_reply("Aapka order 5 min mein pohanch raha hai!", r_fake.tool_output) is False
    assert UrduLishDeliveryAgent.verify_grounded_reply(
        "Order delivered ho gaya!",
        {"status_code": "PREPARING_AT_HUB", "order_id": oids[1]},
    ) is False


def test_operations_copilot_dha_root_cause_and_daily_summary():
    copilot = OperationsCopilot(enable_llm=False)
    ans = copilot.answer_question("Aaj DHA hub mein late deliveries kyun barh gayi?")
    assert ans.focus_hub_id == "HUB_DH5"
    assert ans.numbers_verified is True
    assert str(ans.diagnostics["late_pct_today"]) in ans.answer_text

    summary_md = settings.reports_day4_dir / "daily_ops_summary_2026-04-14.md"
    assert summary_md.exists() and summary_md.stat().st_size > 800

    engine = get_sqlalchemy_engine()
    with engine.connect() as conn:
        cnt = conn.execute(text("SELECT COUNT(*) FROM ops_daily_summaries")).scalar_one()
    assert cnt >= 1


def test_live_portal_ui_ux_structure_and_zero_emojis(tmp_path):
    import importlib.util
    import re

    script_path = settings.project_root / "scripts" / "build_live_portal.py"
    spec = importlib.util.spec_from_file_location("build_live_portal_mod", script_path)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    out_dir = tmp_path / "portal_ui_check"
    mod.build_portal(out_dir)
    html = (out_dir / "index.html").read_text(encoding="utf-8")

    # Verify all 18 sidebar views + plain-English banners + multi-turn chat + lightbox + KaTeX
    view_ids = re.findall(r'id="view-([a-z0-9\-]+)"', html)
    side_btns = re.findall(r'data-view="([a-z0-9\-]+)"', html)
    intro_banners = re.findall(r'class="view-intro"', html)
    assert len(view_ids) == 18, f"Expected 18 views, got {len(view_ids)}"
    assert set(view_ids) == set(side_btns)
    assert len(intro_banners) == 18, f"Expected 18 plain-English .view-intro banners, got {len(intro_banners)}"
    assert 'id="d4ChatStream"' in html
    assert 'id="figModal"' in html
    assert "katex.min.js" in html
    assert 'href="#mainContent"' in html and '<main id="mainContent"' in html
    assert 'id="a11yAnnouncer"' in html and 'aria-live="polite"' in html
    assert 'class="fig-trigger"' in html and 'class="order-select-btn"' in html
    assert 'color: #787872' not in html, "Low-contrast #787872 text must not exist"

    # Strictly enforce zero emojis anywhere in the UI HTML
    emoji_pat = re.compile(r"[\U0001F300-\U0001FAFF\u2600-\u27BF]")
    found_emojis = emoji_pat.findall(html)
    assert not found_emojis, f"Found forbidden emoji characters in index.html: {found_emojis}"



def test_grounding_verifier_eta_range_negation_and_roman_urdu():
    """Regression: en-dash ETA ranges, denials and Roman-Urdu status claims (no LLM or DB needed)."""
    verify = UrduLishDeliveryAgent.verify_grounded_reply
    en_route = {"status_code": "EN_ROUTE_WITH_RIDER", "order_id": 2435229, "eta_range_banner": "9–16 min"}
    # json.dumps used to escape the dash as \u2013, so "16" was read as "201316" and rejected.
    assert verify("Aap ka order 9–16 min mein pohanch jaye ga.", en_route)
    assert not verify("Aap ka order 5 min mein pohanch jaye ga.", en_route)
    # Denying a status is fine; claiming it is not, in English or Roman Urdu.
    assert verify("Order abhi delivered nahi hua, rider raste mein hai.", en_route)
    assert verify("It has not been delivered yet.", en_route)
    assert not verify("Aap ka order deliver ho chuka hai.", en_route)
    delivered = {"status_code": "DELIVERED", "order_id": 2435233}
    assert not verify("Order abhi raste mein hai.", delivered)
    missing = {"status_code": "NOT_FOUND", "order_id": 99999999, "found": False}
    assert not verify("Aap ka order pohanch raha hai.", missing)
    assert verify("Yeh order system mein nahi mila, number check kar lein.", missing)


def test_referral_check_blocks_invented_contact_channels():
    from raftar.agents.delivery_agent import _REFERRAL

    assert _REFERRAL.search("Advance payment ke liye hamari helpline par rabta kar saktay hain.")
    assert _REFERRAL.search("Please call centre ko call karein")
    assert _REFERRAL.search("WhatsApp par message kar dein")
    # Normal replies, including the complaint callback, must pass.
    assert not _REFERRAL.search("Hamari team 20 minute mein aap se rabta kare gi.")
    assert not _REFERRAL.search("Aap ka order #2435229: rider order le kar aap ki taraf aa raha hai.")

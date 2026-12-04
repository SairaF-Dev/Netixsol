"""Task 5: Operations Copilot (Root-Cause UrduLish Q&A + Automatic Daily Executive Summary)."""

from __future__ import annotations

from dataclasses import dataclass
import json
import re
from typing import Any
from google import genai
from google.genai import types
import pandas as pd
from sqlalchemy import text

from raftar.config import settings
from raftar.db import get_psycopg_conn, get_sqlalchemy_engine

HUB_KEYWORD_ALIASES: dict[str, tuple[str, ...]] = {
    "HUB_DH5": ("dha ph 5", "dha phase 5", "dha 5", "dha"),
    "HUB_DH3": ("dha ph 3", "dha phase 3", "dha 3"),
    "HUB_GUL": ("gulberg", "glbrg", "hub_gul"),
    "HUB_JHR": ("johar", "jhr", "hub_jhr"),
    "HUB_MDL": ("model town", "mdl", "hub_mdl"),
    "HUB_WPD": ("wapda", "wpd", "hub_wpd"),
    "HUB_SMN": ("samanabad", "smn", "hub_smn"),
    "HUB_ANK": ("anarkali", "walled city", "ank"),
    "HUB_MGH": ("mughalpura", "mgh"),
    "HUB_CNT": ("cantt", "saddar", "cnt"),
}


# Plain names a hub manager would use, so the LLM never sees (or repeats) database field names.
PLAIN_MEASURES = {
    "target_date": "date",
    "zone": "hub area",
    "orders_today": "orders that day",
    "baseline_daily_orders": "usual orders per day (30-day average)",
    "order_volume_change_pct": "change in orders vs usual (%)",
    "late_pct_today": "late deliveries that day (%)",
    "late_pct_baseline": "usual late deliveries (%)",
    "late_spike_pp": "rise in late deliveries (percentage points)",
    "avg_delivery_mins_today": "average delivery time that day (minutes)",
    "avg_delivery_mins_baseline": "usual average delivery time (minutes)",
    "avg_promised_mins_today": "average promised time (minutes)",
    "avg_prep_mins_today": "average kitchen wait that day (minutes)",
    "avg_prep_mins_baseline": "usual kitchen wait (minutes)",
    "avg_traffic_mult_today": "trips took this many times longer than in free traffic, that day",
    "avg_traffic_mult_baseline": "trips usually take this many times longer than in free traffic",
    "avg_road_km_today": "average trip length (km)",
    "avg_circuity_today": "how much longer roads are than a straight line (times)",
    "peak_hour": "busiest hour",
    "peak_hour_orders": "orders in the busiest hour",
    "hub_capacity_orders_hr": "orders the hub can handle per hour",
    "peak_capacity_overload_ratio": "busiest hour load vs capacity (times)",
    "active_riders_today": "riders on shift that day",
    "baseline_riders": "usual riders on shift",
    "rider_util_pct_today": "rider busy time (%)",
    "rain_orders_today": "orders placed in rain",
    "is_ramadan": "Ramadan day",
    "is_sale_day": "sale day",
    "cod_refusal_pct_today": "cash-on-delivery orders refused (%)",
}
_FIELD_JARGON = re.compile(r"\b[a-z]+_[a-z_]+\b|\b(?:util|mult|pct|avg)\b|\bHUB_[A-Z0-9]+\b", flags=re.I)


@dataclass
class CopilotAnswer:
    """Grounded Operations Copilot analytical response."""

    question: str
    target_date: str
    focus_hub_id: str
    diagnostics: dict[str, Any]
    answer_text: str
    used_llm: bool
    numbers_verified: bool
    llm_candidate: str | None = None  # the LLM's draft, kept even when rejected
    llm_verdict: str = "not_run"  # accepted | rejected: <reason> | error: <type> | not_run


class OperationsCopilot:
    """
    Operations Copilot backed by live PostGIS SQL diagnostics across `orders`, `hubs`,
    and `rider_daily_metrics`. Answers root-cause UrduLish / English ops questions
    (e.g. 'Aaj DHA hub mein late deliveries kyun barh gayi?') with exact verified numbers
    and generates automatic daily executive summaries.
    """

    def __init__(self, default_date: str = "2026-04-12", enable_llm: bool = True) -> None:
        self.default_date = default_date
        self.api_key = settings.gemini_api_key.strip()
        self.enable_llm = enable_llm and bool(self.api_key) and self.api_key != "your_gemini_api_key_here"
        self._client = (
            genai.Client(
                api_key=self.api_key,
                http_options=types.HttpOptions(timeout=18_000, retry_options=types.HttpRetryOptions(attempts=3)),
            )
            if self.enable_llm
            else None
        )

    @staticmethod
    def resolve_hub_from_query(query_text: str) -> str:
        q = query_text.lower()
        for hid, kws in HUB_KEYWORD_ALIASES.items():
            if any(k in q for k in kws):
                return hid
        return "HUB_DH5"

    def diagnose_hub_lateness(self, hub_id: str, target_date: str | None = None) -> dict[str, Any]:
        """
        Compare `hub_id` on `target_date` against its 30-day normal baseline in PostGIS,
        quantifying exact root causes: volume surge, rain/traffic slowdown, prep queue overload,
        rider turnout drop, road circuity, and messy-address doorstep delays.
        """
        engine = get_sqlalchemy_engine()
        with engine.connect() as conn:
            # If target_date not given, pick the highest-lateness anomalous day in last 14 days for rich root-cause analysis
            if target_date is None:
                best_row = conn.execute(
                    text(
                        """
                        SELECT order_date::text AS dt
                        FROM orders
                        WHERE hub_id = :hid AND order_date >= '2026-04-01'
                        GROUP BY order_date
                        ORDER BY AVG(CASE WHEN is_late THEN 1.0 ELSE 0.0 END) DESC
                        LIMIT 1
                        """
                    ),
                    {"hid": hub_id},
                ).mappings().first()
                target_date = str(best_row["dt"]) if best_row else self.default_date

            day_row = conn.execute(
                text(
                    """
                    SELECT
                        h.hub_id,
                        h.name AS hub_name,
                        h.zone,
                        h.capacity_orders_hr,
                        COUNT(*)::int AS orders_today,
                        AVG(CASE WHEN o.is_late THEN 100.0 ELSE 0.0 END)::float AS late_pct_today,
                        AVG(o.actual_delivery_mins)::float AS avg_delivery_mins_today,
                        AVG(o.promised_eta_mins)::float AS avg_promised_mins_today,
                        AVG(o.prep_wait_mins)::float AS avg_prep_mins_today,
                        AVG(o.traffic_multiplier)::float AS avg_traffic_mult_today,
                        AVG(o.road_distance_km)::float AS avg_road_km_today,
                        AVG(o.circuity_ratio)::float AS avg_circuity_today,
                        AVG(CASE WHEN o.address_confidence < 0.50 THEN 100.0 ELSE 0.0 END)::float AS messy_addr_pct_today,
                        AVG(CASE WHEN o.payment_method = 'COD' AND o.is_cod_refused THEN 100.0
                                 WHEN o.payment_method = 'COD' THEN 0.0 END)::float AS cod_refusal_pct_today,
                        SUM(CASE WHEN o.weather_condition = 'Rain' THEN 1 ELSE 0 END)::int AS rain_orders_today,
                        BOOL_OR(o.is_ramadan) AS is_ramadan,
                        BOOL_OR(o.is_sale_day) AS is_sale_day
                    FROM orders o
                    JOIN hubs h ON o.hub_id = h.hub_id
                    WHERE o.hub_id = :hid AND o.order_date = CAST(:dt AS date)
                    GROUP BY h.hub_id, h.name, h.zone, h.capacity_orders_hr
                    """
                ),
                {"hid": hub_id, "dt": target_date},
            ).mappings().first()

            base_row = conn.execute(
                text(
                    """
                    SELECT
                        (COUNT(*)::float / COUNT(DISTINCT order_date))::float AS avg_daily_orders_base,
                        AVG(CASE WHEN is_late THEN 100.0 ELSE 0.0 END)::float AS late_pct_base,
                        AVG(actual_delivery_mins)::float AS avg_delivery_mins_base,
                        AVG(prep_wait_mins)::float AS avg_prep_mins_base,
                        AVG(traffic_multiplier)::float AS avg_traffic_mult_base
                    FROM orders
                    WHERE hub_id = :hid
                      AND order_date < CAST(:dt AS date)
                      AND weather_condition != 'Rain'
                      AND NOT is_sale_day
                    """
                ),
                {"hid": hub_id, "dt": target_date},
            ).mappings().first()

            peak_hr_row = conn.execute(
                text(
                    """
                    SELECT order_hour, COUNT(*)::int AS peak_hr_orders
                    FROM orders
                    WHERE hub_id = :hid AND order_date = CAST(:dt AS date)
                    GROUP BY order_hour
                    ORDER BY COUNT(*) DESC
                    LIMIT 1
                    """
                ),
                {"hid": hub_id, "dt": target_date},
            ).mappings().first()

            rider_row = conn.execute(
                text(
                    """
                    SELECT
                        COUNT(*)::int AS active_riders_today,
                        AVG(utilization_pct)::float AS rider_util_today
                    FROM rider_daily_metrics
                    WHERE hub_id = :hid AND metric_date = CAST(:dt AS date)
                    """
                ),
                {"hid": hub_id, "dt": target_date},
            ).mappings().first()

            rider_base_row = conn.execute(
                text(
                    """
                    SELECT
                        (COUNT(*)::float / GREATEST(1, COUNT(DISTINCT metric_date)))::float AS active_riders_base,
                        AVG(utilization_pct)::float AS rider_util_base
                    FROM rider_daily_metrics
                    WHERE hub_id = :hid
                      AND metric_date < CAST(:dt AS date)
                      AND NOT is_rain_day
                    """
                ),
                {"hid": hub_id, "dt": target_date},
            ).mappings().first()

        orders_today = int(day_row["orders_today"])
        orders_base = round(float(base_row["avg_daily_orders_base"]), 1)
        vol_delta_pct = round((orders_today - orders_base) / max(orders_base, 1.0) * 100.0, 1)

        cap_hr = int(day_row["capacity_orders_hr"])
        peak_hr = int(peak_hr_row["order_hour"])
        peak_cnt = int(peak_hr_row["peak_hr_orders"])
        peak_overload_ratio = round(peak_cnt / max(cap_hr, 1), 2)

        riders_today = int(rider_row["active_riders_today"])
        riders_base = round(float(rider_base_row["active_riders_base"]), 1)

        diag = {
            "target_date": target_date,
            "hub_id": hub_id,
            "zone": str(day_row["zone"]),
            "orders_today": orders_today,
            "baseline_daily_orders": orders_base,
            "order_volume_change_pct": vol_delta_pct,
            "late_pct_today": round(float(day_row["late_pct_today"]), 2),
            "late_pct_baseline": round(float(base_row["late_pct_base"]), 2),
            "late_spike_pp": round(float(day_row["late_pct_today"] - base_row["late_pct_base"]), 2),
            "avg_delivery_mins_today": round(float(day_row["avg_delivery_mins_today"]), 1),
            "avg_delivery_mins_baseline": round(float(base_row["avg_delivery_mins_base"]), 1),
            "avg_promised_mins_today": round(float(day_row["avg_promised_mins_today"]), 1),
            "avg_prep_mins_today": round(float(day_row["avg_prep_mins_today"]), 1),
            "avg_prep_mins_baseline": round(float(base_row["avg_prep_mins_base"]), 1),
            "avg_traffic_mult_today": round(float(day_row["avg_traffic_mult_today"]), 2),
            "avg_traffic_mult_baseline": round(float(base_row["avg_traffic_mult_base"]), 2),
            "avg_road_km_today": round(float(day_row["avg_road_km_today"]), 2),
            "avg_circuity_today": round(float(day_row["avg_circuity_today"]), 2),
            "peak_hour": f"{peak_hr:02d}:00",
            "peak_hour_orders": peak_cnt,
            "hub_capacity_orders_hr": cap_hr,
            "peak_capacity_overload_ratio": peak_overload_ratio,
            "active_riders_today": riders_today,
            "baseline_riders": riders_base,
            "rider_util_pct_today": round(float(rider_row["rider_util_today"]), 1),
            "rain_orders_today": int(day_row["rain_orders_today"]),
            "is_ramadan": bool(day_row["is_ramadan"]),
            "is_sale_day": bool(day_row["is_sale_day"]),
            "cod_refusal_pct_today": round(float(day_row["cod_refusal_pct_today"]), 2),
        }
        return diag

    def answer_question(self, question: str, target_date: str | None = None) -> CopilotAnswer:
        """Answer an UrduLish or English operations question grounded strictly in PostGIS diagnostics."""
        date_m = re.search(r"\b(2026-\d{2}-\d{2})\b", question)
        eff_date = date_m.group(1) if date_m else target_date
        hub_id = self.resolve_hub_from_query(question)
        diag = self.diagnose_hub_lateness(hub_id=hub_id, target_date=eff_date)

        # Build crisp deterministic UrduLish + English root-cause synthesis
        def moved(before: float, after: float) -> str:
            return "barh kar" if after > before else ("kam ho kar" if after < before else "barabar,")

        drivers = []
        if diag["rain_orders_today"] > 0:
            drivers.append(
                f"Barish: {diag['rain_orders_today']} orders barish mein gaye. Safar free traffic se "
                f"{diag['avg_traffic_mult_today']} guna lamba laga (aam din {diag['avg_traffic_mult_baseline']} guna), aur shift par "
                f"{diag['active_riders_today']} riders the (aam din {round(diag['baseline_riders'])})"
            )
        if diag["is_sale_day"] or diag["order_volume_change_pct"] >= 12.0:
            drivers.append(
                f"Zyada orders: {diag['orders_today']} orders aaye, aam din {round(diag['baseline_daily_orders'])} aate hain "
                f"({diag['order_volume_change_pct']:+}%)"
            )
        if diag["peak_capacity_overload_ratio"] > 1.0:
            drivers.append(
                f"Kitchen par bojh: {diag['peak_hour']} wale ghante mein {diag['peak_hour_orders']} orders aaye jab ke kitchen "
                f"ghante mein {diag['hub_capacity_orders_hr']} bana sakta hai. Kitchen ka intezar {diag['avg_prep_mins_baseline']} "
                f"minute se {moved(diag['avg_prep_mins_baseline'], diag['avg_prep_mins_today'])} {diag['avg_prep_mins_today']} minute ho gaya"
            )
        drivers.append(
            f"Raste aur riders: aik delivery average {diag['avg_road_km_today']} km ki thi, aur riders apna "
            f"{diag['rider_util_pct_today']}% waqt masroof rahe"
        )

        det_answer = (
            f"{diag['zone']}, {diag['target_date']}: late deliveries aam din {diag['late_pct_baseline']}% hoti hain, is din "
            f"{diag['late_pct_today']}% rahin. Aik delivery average {diag['avg_delivery_mins_today']} minute mein hui "
            f"(aam din {diag['avg_delivery_mins_baseline']} minute). "
            + ("Wajoohaat:\n" if diag["late_pct_today"] > diag["late_pct_baseline"] else "Din theek raha, phir bhi yeh cheezen dekhne wali hain:\n")
            + "\n".join(f"  {i + 1}. {d}." for i, d in enumerate(drivers))
            + f"\nMashwara: {diag['peak_hour']} se 30 minute pehle "
              f"{'/'.join([z for z in ('Gulberg', 'Model Town', 'Johar Town') if not str(diag['zone']).startswith(z)][:2])} se 4-6 khali riders yahan bhej dein, aur "
              f"COD wapas hone wale orders ({diag['cod_refusal_pct_today']}%) kam karne ke liye risky orders par OTP confirmation lagayein."
        )

        ans_text = det_answer
        used_llm = False
        cand: str | None = None
        verdict = "not_run"
        if self._client is not None:
            try:
                sys_inst = (
                    "You are RaftarExpress's Operations Copilot. Answer hub managers in Roman Urdu mixed with simple "
                    "English, the way a senior colleague talks. Use ONLY numbers that appear in HUB_FACTS; never compute, "
                    "round differently or invent a number. Explain the main causes (late deliveries, order volume, kitchen "
                    "wait, traffic, riders on shift, busiest-hour overload) and end with one concrete recommendation. "
                    "HUB_FACTS names are descriptions: say them naturally in your own words ('kitchen wait 15.8 minute', not 'average kitchen wait that day (minutes) 15.8'); never copy brackets, never use abbreviations like util, mult, pct or avg, and no codes. "
                    "Latin letters only. At most 6 short lines."
                )
                facts = {PLAIN_MEASURES.get(k, k.replace("_", " ")): v for k, v in diag.items() if k != "hub_id"}
                resp = self._client.models.generate_content(
                    model=settings.gemini_model,
                    contents=f"QUESTION: {question}\nHUB_FACTS: {json.dumps(facts, ensure_ascii=False)}",
                    config=types.GenerateContentConfig(system_instruction=sys_inst, temperature=0.0),
                )
                cand = (resp.text or "").strip()
                problem = self._number_problem(cand, diag) if cand else "empty reply"
                if problem is None and (code := _FIELD_JARGON.search(cand)):
                    problem = f"uses a field name or abbreviation '{code.group(0)}'"
                if problem is None and re.search("[؀-ۿऀ-ॿ]", cand):
                    problem = "uses Urdu or Hindi script"
                if problem is None:
                    ans_text, used_llm, verdict = cand, True, "accepted"
                else:
                    verdict = f"rejected: {problem}"
            except Exception as exc:  # network, quota, safety block: the SQL template answers instead
                verdict = f"error: {type(exc).__name__}"

        return CopilotAnswer(
            question=question,
            target_date=diag["target_date"],
            focus_hub_id=hub_id,
            diagnostics=diag,
            answer_text=ans_text,
            used_llm=used_llm,
            numbers_verified=self._verify_numbers_subset(ans_text, diag),
            llm_candidate=cand,
            llm_verdict=verdict,
        )

    @staticmethod
    def _verify_numbers_subset(text_out: str, diag: dict[str, Any]) -> bool:
        return OperationsCopilot._number_problem(text_out, diag) is None

    @staticmethod
    def _number_problem(text_out: str, diag: dict[str, Any]) -> str | None:
        """The first number in `text_out` that is not in the diagnostics, or None."""
        allowed = {"1", "2", "3", "4", "6", "30", "100"}  # list numbering and the fixed "4-6 riders, 30 min" advice
        for m in re.findall(r"\d+(?:\.\d+)?", json.dumps(diag, ensure_ascii=False)):
            allowed.add(m)
            allowed.add(str(int(round(float(m)))))
        cleaned = re.sub(r"(\d),(\d{3})", r"\1\2", text_out)
        for tok in re.findall(r"\d+(?:\.\d+)?", cleaned):
            if tok not in allowed:
                return f"number {tok} is not in the diagnostics"
        return None

    def generate_automatic_daily_summary(self, summary_date: str = "2026-04-14") -> dict[str, Any]:
        """
        Generate an automatic daily operations executive summary across all 15 Lahore hubs,
        persisting to PostGIS `ops_daily_summaries`, Markdown report, and JSON.
        """
        engine = get_sqlalchemy_engine()
        with engine.connect() as conn:
            city_row = conn.execute(
                text(
                    """
                    SELECT
                        COUNT(*)::int AS total_orders,
                        ROUND(AVG(CASE WHEN NOT is_late THEN 100.0 ELSE 0.0 END)::numeric, 2)::float AS on_time_pct,
                        ROUND(AVG(CASE WHEN is_late THEN 100.0 ELSE 0.0 END)::numeric, 2)::float AS late_pct,
                        ROUND(AVG(actual_delivery_mins)::numeric, 2)::float AS mean_delivery_mins,
                        ROUND(PERCENTILE_CONT(0.90) WITHIN GROUP (ORDER BY actual_delivery_mins)::numeric, 2)::float AS p90_delivery_mins,
                        ROUND(AVG(road_distance_km)::numeric, 2)::float AS avg_road_km,
                        ROUND(AVG(prep_wait_mins)::numeric, 2)::float AS avg_prep_mins,
                        SUM(CASE WHEN payment_method = 'COD' AND is_cod_refused THEN 1 ELSE 0 END)::int AS cod_refused_orders,
                        COALESCE(SUM(CASE WHEN payment_method = 'COD' AND is_cod_refused THEN order_value_pkr ELSE 0 END), 0)::bigint AS cod_refused_gmv_pkr,
                        SUM(CASE WHEN weather_condition = 'Rain' THEN 1 ELSE 0 END)::int AS rain_orders,
                        BOOL_OR(is_ramadan) AS is_ramadan,
                        BOOL_OR(is_sale_day) AS is_sale_day
                    FROM orders
                    WHERE order_date = CAST(:dt AS date)
                    """
                ),
                {"dt": summary_date},
            ).mappings().first()

            hubs_table = pd.read_sql(
                text(
                    """
                    SELECT
                        o.hub_id,
                        h.zone,
                        COUNT(*)::int AS orders,
                        ROUND(AVG(CASE WHEN o.is_late THEN 100.0 ELSE 0.0 END)::numeric, 2)::float AS late_pct,
                        ROUND(AVG(o.actual_delivery_mins)::numeric, 1)::float AS avg_mins,
                        ROUND(AVG(o.prep_wait_mins)::numeric, 1)::float AS prep_mins,
                        ROUND(AVG(o.traffic_multiplier)::numeric, 2)::float AS traffic_mult,
                        ROUND(AVG(CASE WHEN o.payment_method = 'COD' AND o.is_cod_refused THEN 100.0
                                       WHEN o.payment_method = 'COD' THEN 0.0 END)::numeric, 2)::float AS cod_refusal_pct
                    FROM orders o
                    JOIN hubs h ON o.hub_id = h.hub_id
                    WHERE o.order_date = CAST(:dt AS date)
                    GROUP BY o.hub_id, h.zone
                    ORDER BY late_pct DESC
                    """
                ),
                conn,
                params={"dt": summary_date},
            )

        headline = dict(city_row)
        top_anomalies = hubs_table.head(4).to_dict(orient="records")
        best_hubs = hubs_table.tail(2).to_dict(orient="records")

        regime_tags = []
        if headline["rain_orders"] > 0:
            regime_tags.append(f"Rain Storm ({headline['rain_orders']:,} rain-affected orders)")
        if headline["is_sale_day"]:
            regime_tags.append("Mega-Sale Campaign")
        if headline["is_ramadan"]:
            regime_tags.append("Ramadan Schedule")
        if not regime_tags:
            regime_tags.append("Standard Operational Day")

        md_lines = [
            f"# RaftarExpress — Automatic Daily Operations Brief ({summary_date})",
            "",
            f"**Operating Regime:** {', '.join(regime_tags)}",
            "",
            "## 1. Citywide Headline KPIs (15 Hubs · 800 Riders)",
            f"- **Total Orders Processed:** `{headline['total_orders']:,}`",
            f"- **On-Time SLA Compliance:** `{headline['on_time_pct']}%` (Late Rate: `{headline['late_pct']}%`)",
            f"- **Delivery Duration:** Mean `{headline['mean_delivery_mins']} min` · P90 `{headline['p90_delivery_mins']} min`",
            f"- **Mean Prep Queue / Road Distance:** `{headline['avg_prep_mins']} min` prep · `{headline['avg_road_km']} km` linehaul",
            f"- **COD Doorstep Refusals:** `{headline['cod_refused_orders']:,}` orders (`PKR {headline['cod_refused_gmv_pkr']:,}` gross GMV exposed)",
            "",
            "## 2. Top Hotspot Hubs Requiring Dispatch Intervention",
            "| Hub ID | Zone | Orders | Late % | Mean ETA (m) | Prep Wait (m) | Traffic Mult | COD Refusal % |",
            "| :--- | :--- | ---: | ---: | ---: | ---: | ---: | ---: |",
        ]
        for r in top_anomalies:
            md_lines.append(
                f"| `{r['hub_id']}` | {r['zone']} | {r['orders']:,} | **{r['late_pct']}%** | "
                f"{r['avg_mins']} | {r['prep_mins']} | {r['traffic_mult']}x | {r['cod_refusal_pct']}% |"
            )

        w0 = top_anomalies[0]
        b0 = best_hubs[-1]
        md_lines.extend(
            [
                "",
                "## 3. Automated Next-Shift Prescriptions",
                f"1. **Proactive RL Rider Pre-Staging:** `{w0['zone']} ({w0['hub_id']})` recorded the highest late rate (`{w0['late_pct']}%`, prep `{w0['prep_mins']}m`, traffic `{w0['traffic_mult']}x`), while `{b0['zone']} ({b0['hub_id']})` ran at `{b0['late_pct']}%` late. Pre-stage `6` riders from central surplus hubs 30 min prior to tomorrow's peak.",
                f"2. **Pre-Dispatch COD Gate:** Enforce automated WhatsApp OTP / JazzCash PKR 100 discount on `HIGH`/`CRITICAL` COD baskets to recover ~60% of today's `PKR {headline['cod_refused_gmv_pkr']:,}` refused COD exposure.",
                "3. **OR-Tools Rolling VRP + P38 JIT Hold:** Keep 5-minute multi-drop chaining active during peak hours to trim deadhead km and hub counter idle time.",
            ]
        )
        md_text = "\n".join(md_lines)

        out_md = settings.reports_day4_dir / f"daily_ops_summary_{summary_date}.md"
        out_md.write_text(md_text, encoding="utf-8")

        with get_psycopg_conn() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO ops_daily_summaries (
                        summary_date, headline_kpis_json, hub_diagnostics_json, summary_markdown
                    ) VALUES (CAST(%s AS date), %s::jsonb, %s::jsonb, %s)
                    ON CONFLICT (summary_date) DO UPDATE SET
                        headline_kpis_json = EXCLUDED.headline_kpis_json,
                        hub_diagnostics_json = EXCLUDED.hub_diagnostics_json,
                        summary_markdown = EXCLUDED.summary_markdown,
                        created_at = CURRENT_TIMESTAMP;
                    """,
                    (summary_date, json.dumps(headline), json.dumps(hubs_table.to_dict(orient="records")), md_text),
                )
            conn.commit()

        return {
            "summary_date": summary_date,
            "regime_tags": regime_tags,
            "headline": headline,
            "hubs_ranked": hubs_table.to_dict(orient="records"),
            "markdown": md_text,
            "report_path": str(out_md),
        }

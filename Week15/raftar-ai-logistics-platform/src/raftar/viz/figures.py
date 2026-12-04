"""Report figures, one function per PNG.

Every function takes data in the shape the pipelines persist (CSV / JSON in
data/processed, or arrays recomputed from saved models), so a figure can be
redrawn without retraining anything. Pipelines call the same functions.
"""

from __future__ import annotations

from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from matplotlib.lines import Line2D
from matplotlib.patches import Patch

from raftar.config import settings
from raftar.viz.theme import (
    ACCENT,
    BORDER_STRONG,
    GREY,
    GREY_DARK,
    GREY_LIGHT,
    GREY_MID,
    INK,
    INK_2,
    MARK,
    MARK_SOFT,
    MUTED,
    NEGATIVE,
    SURFACE,
    apply_mpl_theme,
    fit_below_headline,
    headline,
    label_bars,
    xgrid,
    ygrid,
)

# Feature names as a reader would say them.
FEATURE_LABELS = {
    "osrm_base_mins": "Road travel time (OSRM)",
    "straight_line_km": "Straight-line distance",
    "circuity_ratio": "Road detour ratio",
    "road_distance_km": "Road distance",
    "address_confidence": "Address confidence",
    "pred_prep_mins": "Predicted prep time",
    "hist_traffic_index": "Traffic at that hour",
    "rider_hist_late_rate": "Rider's past late rate",
    "hub_id": "Hub",
    "hub_load_ratio": "Hub load",
    "rider_hist_km_per_min": "Rider's past speed",
    "rider_hist_avg_mins": "Rider's past average time",
    "order_hour": "Hour of day",
    "is_rain": "Raining",
    "hex_hist_cod_refusal_rate": "Area's past refusal rate",
    "is_messy_address": "Messy address",
    "order_value_pkr": "Order value",
    "area_name": "Area",
    "is_late_night": "Late night",
    "eta_uncertainty_mins": "ETA uncertainty",
    "is_high_value_cod": "High-value COD",
    "pred_delay_p90_mins": "Likely delay (P90)",
    "pred_delay_p50_mins": "Likely delay (P50)",
    "eta_p50_mins": "ETA (P50)",
    "eta_p90_mins": "ETA (P90)",
    "promised_eta_mins": "Promised ETA",
    "is_ramadan": "Ramadan",
    "is_iftar_window": "Iftar window",
    "is_sale_day": "Sale day",
    "hub_orders_hour": "Hub orders this hour",
    "capacity_orders_hr": "Hub capacity",
    "day_of_week": "Day of week",
    "is_weekend": "Weekend",
}

METHOD_LABELS = {
    "Rider_Chosen_Order": "Rider's own order",
    "Nearest_Neighbour": "Nearest stop next",
    "Two_Opt_Local_Search": "2-opt clean-up",
    "ORTools_CheapestArc_Greedy": "OR-Tools: cheapest arc",
    "ORTools_Savings_Greedy": "OR-Tools: savings",
    "ORTools_ParallelInsert_Greedy": "OR-Tools: parallel insert",
    "ORTools_SimulatedAnnealing": "OR-Tools: simulated annealing",
    "ORTools_TabuSearch": "OR-Tools: tabu search",
    "ORTools_GuidedLocalSearch": "OR-Tools: guided local search",
}


def _feat(name: str) -> str:
    return FEATURE_LABELS.get(name, name.replace("_", " ").capitalize())


def _save(fig, path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(path)
    plt.close(fig)
    return path


def _panel_title(ax, text: str) -> None:
    ax.set_title(text, loc="left", fontsize=12, fontweight="semibold", color=INK, pad=10)


def _legend(ax, handles, loc="upper left", **kw):
    return ax.legend(handles=handles, loc=loc, **kw)


def _top_space(fig, has_subtitle: bool = True) -> None:
    fit_below_headline(fig)


# =====================================================================================
# Day 1
# =====================================================================================
def circuity(df: pd.DataFrame, out: Path | None = None) -> Path:
    apply_mpl_theme()
    out = out or settings.figures_day1_dir / "01_straight_vs_road_distance.png"
    mean_c = float(df["circuity_ratio"].mean())
    med_c = float(df["circuity_ratio"].median())
    p90_c = float(df["circuity_ratio"].quantile(0.90))

    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(12, 5.0), gridspec_kw={"width_ratios": [1.05, 1]})

    max_val = float(df["road_distance_km"].quantile(0.99))
    ax1.scatter(df["straight_line_km"], df["road_distance_km"], s=9, color=GREY, alpha=0.45, linewidths=0)
    ax1.plot([0, max_val], [0, max_val], color=GREY_DARK, lw=1.3, ls=(0, (4, 3)))
    ax1.plot([0, max_val / mean_c], [0, max_val], color=MARK, lw=2.4)
    ax1.set_xlim(0, df["straight_line_km"].max() * 1.03)
    ax1.set_ylim(0, max_val * 1.05)
    xr = float(df["straight_line_km"].max())
    ax1.text(xr * 0.97, xr * 0.97 * 0.86, "same as the\nstraight line", color=GREY_DARK, fontsize=9, ha="right", va="top")
    ax1.text(xr * 0.03, max_val * 0.97, f"road is {mean_c:.2f}× longer\non average", color=ACCENT,
             fontsize=10, fontweight="semibold", ha="left", va="top")
    ax1.set_xlabel("Straight-line distance (km)")
    ax1.set_ylabel("Road distance (km)")
    ygrid(ax1)
    ax1.spines["left"].set_visible(True)
    ax1.spines["left"].set_color(BORDER_STRONG)
    _panel_title(ax1, "Every trip, straight line against road")

    clipped = df["circuity_ratio"].clip(upper=2.8)
    ax2.hist(clipped, bins=40, color=GREY_LIGHT, edgecolor=SURFACE, linewidth=0.6)
    ymax = ax2.get_ylim()[1]
    ax2.axvline(med_c, color=MARK, lw=2.2)
    ax2.axvline(p90_c, color=GREY_DARK, lw=1.4, ls=(0, (4, 3)))
    ax2.text(med_c - 0.02, ymax * 0.97, f"median {med_c:.2f}×", color=ACCENT, fontsize=9.5, fontweight="semibold", va="top", ha="right")
    ax2.text(p90_c + 0.02, ymax * 0.80, f"1 in 10 trips\n{p90_c:.2f}× or more", color=GREY_DARK, fontsize=9, va="top")
    ax2.set_xlabel("Road distance ÷ straight-line distance")
    ax2.set_ylabel("Trips")
    ygrid(ax2)
    _panel_title(ax2, "How much longer the road is")

    headline(
        fig,
        f"A typical Lahore trip is {(med_c - 1) * 100:.0f}% longer by road than on a map",
        f"{len(df):,} origin–destination pairs routed on the real road network (OSRM). Straight-line ETAs miss this detour.",
    )
    _top_space(fig)
    return _save(fig, out)


def h3_tradeoff(summary_df: pd.DataFrame, out: Path | None = None) -> Path:
    apply_mpl_theme()
    out = out or settings.figures_day1_dir / "02_h3_resolution_tradeoff.png"
    df = summary_df.sort_values("h3_resolution").reset_index(drop=True)
    chosen = 8

    fig, ax = plt.subplots(figsize=(10, 5.0))
    x = np.arange(len(df))
    cols = [MARK if r == chosen else GREY_LIGHT for r in df["h3_resolution"]]
    bars = ax.bar(x, df["mean_daily_orders_per_cell"], width=0.58, color=cols)
    ax.set_yscale("log")
    ax.set_ylim(1, df["mean_daily_orders_per_cell"].max() * 4)
    for i, (b, v) in enumerate(zip(bars, df["mean_daily_orders_per_cell"])):
        is_c = df.loc[i, "h3_resolution"] == chosen
        ax.text(b.get_x() + b.get_width() / 2, v * 1.12, f"{v:,.1f}", ha="center", va="bottom", fontsize=10,
                color=ACCENT if is_c else INK_2, fontweight="semibold" if is_c else "normal")

    def _edge(m):
        return f"{m / 1000:.1f} km" if m >= 1000 else f"{m:.0f} m"

    ax.set_xticks(x)
    ax.set_xticklabels(
        [f"Res {r}\n{_edge(e)} edge · {int(c):,} cells" for r, e, c in
         zip(df["h3_resolution"], df["edge_length_m"], df["active_lahore_cells"])],
        fontsize=9.5,
    )
    for lbl, r in zip(ax.get_xticklabels(), df["h3_resolution"]):
        if r == chosen:
            lbl.set_color(ACCENT)
            lbl.set_fontweight("semibold")
    from matplotlib.ticker import FuncFormatter, NullLocator

    ax.yaxis.set_major_formatter(FuncFormatter(lambda v, _: f"{v:,.0f}"))
    ax.yaxis.set_minor_locator(NullLocator())
    ax.set_ylabel("Orders per active cell per day (log scale)")
    ygrid(ax)
    ax.tick_params(axis="y", labelsize=9)

    c_row = df[df["h3_resolution"] == chosen].iloc[0]
    headline(
        fig,
        f"Resolution {chosen} keeps about {c_row['mean_daily_orders_per_cell']:.0f} orders a day in each hexagon",
        "Coarser cells merge whole towns; finer cells leave most hexagons with a handful of orders, too few to forecast.",
    )
    _top_space(fig)
    return _save(fig, out)


def address_eval(res_df: pd.DataFrame, metrics: dict, out: Path | None = None) -> Path:
    apply_mpl_theme()
    out = out or settings.figures_day1_dir / "03_address_accuracy_eval.png"
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(12, 4.9))

    err = np.sort(res_df["error_meters"].clip(upper=1000.0).to_numpy())
    cdf = np.arange(1, len(err) + 1) / len(err) * 100.0
    ax1.axvspan(0, 100, color=MARK_SOFT, lw=0)
    ax1.plot(err, cdf, color=MARK, lw=2.4, drawstyle="steps-post")
    ax1.axvline(100, color=GREY_DARK, lw=1.2, ls=(0, (4, 3)))
    ax1.text(110, 8, f"{metrics['pct_within_100m']:.0f}% within 100 m", color=ACCENT, fontsize=10, fontweight="semibold")
    ax1.set_xlim(0, 1000)
    ax1.set_ylim(0, 102)
    ax1.set_xlabel("Distance from the true door (m, capped at 1,000)")
    ax1.set_ylabel("Share of addresses (%)")
    ygrid(ax1)
    _panel_title(ax1, "Share of addresses placed within a given distance")

    src_names = {"osm_landmark_matched": "Matched to a landmark\non OpenStreetMap",
                 "nominatim+landmark_verified": "Street search, checked\nagainst a landmark"}
    g = (res_df.groupby("geocode_source")
         .agg(acc=("within_100m", lambda s_: float(s_.mean() * 100.0)), n=("address_id", "count"),
              med=("error_meters", "median"))
         .sort_values("n", ascending=False))
    x = np.arange(len(g))
    bars = ax2.bar(x, g["acc"], width=0.5, color=[MARK if i == 0 else GREY_LIGHT for i in range(len(g))])
    for i, (b, med) in enumerate(zip(bars, g["med"])):
        ax2.text(b.get_x() + b.get_width() / 2, b.get_height() + 2, f"{b.get_height():.0f}%",
                 ha="center", fontsize=10.5, color=ACCENT if i == 0 else INK_2, fontweight="semibold")
        ax2.text(b.get_x() + b.get_width() / 2, b.get_height() / 2, f"median\n{med:.0f} m", ha="center",
                 va="center", fontsize=9, color=INK if i == 0 else INK_2)
    ax2.set_xticks(x)
    ax2.set_xticklabels([f"{src_names.get(k, k)}\n{n} addresses" for k, n in zip(g.index, g["n"])])
    ax2.set_ylim(0, 112)
    ax2.set_ylabel("Within 100 m (%)")
    ygrid(ax2)
    _panel_title(ax2, "Accuracy by how the address was found")

    headline(
        fig,
        f"{metrics['pct_within_100m']:.0f}% of 200 messy Lahore addresses land within 100 m of the door",
        f"Median error {metrics['median_error_m']:.0f} m. Addresses written the way customers type them: landmarks, short forms, Roman Urdu.",
    )
    _top_space(fig)
    return _save(fig, out)


def eda_summary(area_df, refusal_diag_df, rider_hub_df, hourly_regime_df, out: Path | None = None) -> Path:
    apply_mpl_theme()
    out = out or settings.figures_day1_dir / "04_geospatial_eda_summary.png"
    fig, axes = plt.subplots(2, 2, figsize=(14, 10.2))
    ax1, ax2, ax3, ax4 = axes.ravel()

    # 1. demand by hour
    reg = hourly_regime_df[~hourly_regime_df["is_ramadan"].astype(bool)].sort_values("order_hour")
    ram = hourly_regime_df[hourly_regime_df["is_ramadan"].astype(bool)].sort_values("order_hour")
    ax1.plot(reg["order_hour"], reg["avg_orders_per_hour"], color=GREY_DARK, lw=2.0)
    ax1.plot(ram["order_hour"], ram["avg_orders_per_hour"], color=MARK, lw=2.4)
    ram_peak = ram.loc[ram["avg_orders_per_hour"].idxmax()]
    reg_peak = reg.loc[reg["avg_orders_per_hour"].idxmax()]
    ax1.annotate("Ramadan", (ram_peak["order_hour"], ram_peak["avg_orders_per_hour"]), xytext=(-8, 6),
                 textcoords="offset points", ha="right", color=ACCENT, fontweight="semibold", fontsize=10)
    ax1.annotate("Regular days", (reg_peak["order_hour"], reg_peak["avg_orders_per_hour"]), xytext=(6, 6),
                 textcoords="offset points", ha="left", color=GREY_DARK, fontsize=10)
    ax1.set_xticks([0, 4, 8, 12, 16, 20, 23])
    ax1.set_xticklabels(["00:00", "04:00", "08:00", "12:00", "16:00", "20:00", "23:00"])
    ax1.set_ylabel("Orders per hour, citywide")
    ygrid(ax1)
    _panel_title(ax1, "Ramadan moves the peak to sehri and before iftar")

    # 2. promised vs actual by area (dumbbell)
    a = area_df.assign(gap=area_df["avg_actual_mins"] - area_df["avg_promised_mins"]).sort_values("gap")
    y = np.arange(len(a))
    ax2.hlines(y, a["avg_promised_mins"], a["avg_actual_mins"], color=GREY_LIGHT, lw=2.2)
    ax2.scatter(a["avg_promised_mins"], y, color=GREY_DARK, s=30, zorder=3)
    ax2.scatter(a["avg_actual_mins"], y, color=MARK, s=42, zorder=3)
    ax2.set_yticks(y)
    ax2.set_yticklabels(a["area_name"], fontsize=9)
    ax2.set_xlabel("Minutes")
    xgrid(ax2)
    _legend(ax2, [
        Line2D([], [], marker="o", ls="", color=GREY_DARK, label="Promised"),
        Line2D([], [], marker="o", ls="", color=MARK, label="Actual"),
    ], loc="upper right")
    late_areas = int((a["gap"] > 0).sum())
    _panel_title(ax2, f"Actual time runs past the promise in {late_areas} of {len(a)} areas")

    # 3. refusal by delay x address quality
    order_b = ["On-Time (<= +5m)", "Mild Delay (+5..15m)", "Late (+15..25m)", "Severe Late (> +25m)"]
    nice_b = ["On time", "5–15 min late", "15–25 min late", "25+ min late"]
    piv = refusal_diag_df.pivot(index="delay_bucket", columns="addr_tier", values="refusal_rate_pct").reindex(order_b)
    good = piv.get("Good Conf (>=0.50)")
    low = piv.get("Low Conf (<0.50)")
    xb = np.arange(len(order_b))
    w = 0.36
    if good is not None:
        b1 = ax3.bar(xb - w / 2, good, width=w, color=GREY_LIGHT)
        label_bars(ax3, b1, "{:.1f}%", pad=0.25)
    if low is not None:
        b2 = ax3.bar(xb + w / 2, low, width=w, color=MARK)
        label_bars(ax3, b2, "{:.1f}%", color=ACCENT, pad=0.25)
    ax3.set_xticks(xb)
    ax3.set_xticklabels(nice_b)
    ax3.set_ylabel("COD orders refused at the door (%)")
    ygrid(ax3)
    _legend(ax3, [Patch(color=GREY_LIGHT, label="Clear address"), Patch(color=MARK, label="Messy address")])
    ratio = float(np.nanmean(low) / max(np.nanmean(good), 1e-6)) if good is not None and low is not None else float("nan")
    _panel_title(ax3, f"Messy addresses are refused {ratio:.1f}× as often, and lateness adds to it")

    # 4. rider shift
    rh = rider_hub_df.sort_values("avg_active_mins")
    yh = np.arange(len(rh))
    ax4.barh(yh, rh["avg_active_mins"], color=MARK, height=0.62)
    ax4.barh(yh, rh["avg_deadhead_mins"], left=rh["avg_active_mins"], color=GREY_DARK, height=0.62)
    ax4.barh(yh, rh["avg_idle_mins"], left=rh["avg_active_mins"] + rh["avg_deadhead_mins"], color=GREY_LIGHT, height=0.62)
    ax4.set_yticks(yh)
    ax4.set_yticklabels(rh["zone"], fontsize=9)
    ax4.set_xlabel("Minutes per shift")
    xgrid(ax4)
    _legend(ax4, [Patch(color=MARK, label="Delivering"), Patch(color=GREY_DARK, label="Riding empty"),
                  Patch(color=GREY_LIGHT, label="Idle")], loc="upper center", bbox_to_anchor=(0.5, -0.13), ncol=3)
    dh_share = float((rh["avg_deadhead_mins"] / (rh["avg_active_mins"] + rh["avg_deadhead_mins"] + rh["avg_idle_mins"])).mean() * 100)
    _panel_title(ax4, f"Riders spend about {dh_share:.0f}% of each shift riding empty")

    headline(fig, "What 60 days of Lahore orders show",
             "Demand by hour, delivery time by area, why COD orders get refused, and how riders spend a shift.")
    fit_below_headline(fig, h_pad=3.0, w_pad=3.0)
    return _save(fig, out)


# =====================================================================================
# Day 2
# =====================================================================================
def eta_comparison(comp_df: pd.DataFrame, imp_df: pd.DataFrame, out: Path | None = None) -> Path:
    apply_mpl_theme()
    out = out or settings.figures_day2_dir / "01_eta_model_comparison.png"
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(12.5, 5.0))

    names = {"Legacy_StraightLine": "Straight-line rule (today)", "OSRM_Baseline": "Road time only (OSRM)",
             "Linear_Regression": "Linear regression", "LightGBM": "LightGBM", "XGBoost": "XGBoost"}
    c = comp_df.sort_values("mae_mins", ascending=False).reset_index(drop=True)
    y = np.arange(len(c))
    best = int(c["mae_mins"].idxmin())
    cols = [MARK if i == best else (GREY_DARK if "Legacy" in m else GREY_LIGHT) for i, m in enumerate(c["model"])]
    bars = ax1.barh(y, c["mae_mins"], color=cols, height=0.6)
    ax1.set_xlim(0, c["mae_mins"].max() * 1.65)
    for i, (b, w5) in enumerate(zip(bars, c["pct_within_5m"])):
        ax1.text(b.get_width() + 0.06, b.get_y() + b.get_height() / 2,
                 f"{b.get_width():.2f} min  ·  {w5:.0f}% within 5 min", va="center", fontsize=9.5,
                 color=ACCENT if i == best else INK_2, fontweight="semibold" if i == best else "normal")
    ax1.set_yticks(y)
    ax1.set_yticklabels([names.get(m, m) for m in c["model"]])
    ax1.set_xlabel("Average error (minutes, unseen test week)")
    xgrid(ax1)
    _panel_title(ax1, "Average error by model")

    top = imp_df.head(10).iloc[::-1]
    ax2.barh([_feat(f) for f in top["feature"]], top["importance"], color=GREY_MID, height=0.6)
    ax2.set_xlabel("How often the model splits on it (LightGBM)")
    xgrid(ax2)
    _panel_title(ax2, "What the model leans on")

    legacy = float(comp_df.loc[comp_df["model"] == "Legacy_StraightLine", "mae_mins"].iloc[0])
    best_mae = float(comp_df["mae_mins"].min())
    headline(fig, f"Gradient boosting cuts ETA error from {legacy:.1f} to {best_mae:.1f} minutes",
             "Road distance and detours matter most; prep time and the rider's history come next.")
    _top_space(fig)
    return _save(fig, out)


def eta_quantile(calib_df: pd.DataFrame, live_df: pd.DataFrame, out: Path | None = None) -> Path:
    apply_mpl_theme()
    out = out or settings.figures_day2_dir / "02_eta_quantile_calibration_and_live.png"
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(12.5, 5.0))

    seg_names = {"Overall Test Set": "All test orders", "Clear Weather": "Clear weather", "Rainy Weather": "Rain",
                 "Sale Surge Days": "Sale days", "Messy Address (<0.50)": "Messy address"}
    cd = calib_df.iloc[::-1].reset_index(drop=True)
    y = np.arange(len(cd))
    for tgt in (50, 90):
        ax1.axvline(tgt, color=GREY, lw=1.2, ls=(0, (4, 3)))
    ax1.hlines(y, cd["empirical_p50_cov_pct"], cd["empirical_p90_cov_pct"], color=GREY_LIGHT, lw=2)
    ax1.scatter(cd["empirical_p50_cov_pct"], y, color=GREY_DARK, s=40, zorder=3)
    ax1.scatter(cd["empirical_p90_cov_pct"], y, color=MARK, s=50, zorder=3)
    for yi, v in zip(y, cd["empirical_p90_cov_pct"]):
        ax1.text(v + 1.4, yi, f"{v:.0f}%", va="center", fontsize=9.5, color=ACCENT, fontweight="semibold")
    for yi, v in zip(y, cd["empirical_p50_cov_pct"]):
        ax1.text(v - 1.4, yi, f"{v:.0f}%", va="center", ha="right", fontsize=9.5, color=GREY_DARK)
    ax1.text(50, len(cd) - 0.35, "target 50%", ha="center", fontsize=9, color=MUTED)
    ax1.text(90, len(cd) - 0.35, "target 90%", ha="center", fontsize=9, color=MUTED)
    ax1.set_yticks(y)
    ax1.set_yticklabels([seg_names.get(s, s) for s in cd["segment"]])
    ax1.set_xlim(30, 102)
    ax1.set_ylim(-0.6, len(cd) - 0.1)
    ax1.set_xlabel("Orders delivered within the estimate (%)")
    xgrid(ax1)
    _legend(ax1, [Line2D([], [], marker="o", ls="", color=GREY_DARK, label="Middle estimate (P50)"),
                  Line2D([], [], marker="o", ls="", color=MARK, label="Late-side estimate (P90)")],
            loc="upper center", bbox_to_anchor=(0.45, -0.17), ncol=2, fontsize=9)
    _panel_title(ax1, "Do the ranges hold up?")

    one_id = int(live_df["order_id"].iloc[0])
    t = live_df[live_df["order_id"] == one_id]
    stages = ["Order placed", "Picked up", "Halfway", "On the street"]
    p50 = t["remaining_p50_mins"].to_numpy()
    p90 = t["remaining_p90_mins"].to_numpy()
    sx = np.arange(len(stages))
    ax2.fill_between(sx, p50, p90, color=MARK_SOFT, lw=0)
    ax2.plot(sx, p50, color=MARK, lw=2.4, marker="o", ms=6)
    ax2.plot(sx, p90, color=GREY_MID, lw=1.2, ls=(0, (4, 3)))
    for i, b in enumerate(t["customer_banner"]):
        last = i == len(stages) - 1
        ax2.text(sx[i] - (0.08 if last else 0), p90[i] + (6 if last else 1.6), str(b), ha="right" if last else "center",
                 fontsize=9.5, color=INK, fontweight="semibold")
    ax2.set_xticks(sx)
    ax2.set_xticklabels(stages)
    ax2.set_ylim(0, float(p90.max()) * 1.3)
    ax2.set_xlim(-0.35, len(stages) - 0.45)
    ax2.set_ylabel("Minutes left to the door")
    ygrid(ax2)
    _panel_title(ax2, f"What the customer sees as one order moves (#{one_id})")

    overall = float(calib_df.iloc[0]["empirical_p90_cov_pct"])
    headline(fig, f"The late-side estimate holds: {overall:.0f}% of orders arrive before it",
             "Ranges stay honest in rain, on sale days and for messy addresses, and narrow as the rider gets closer.")
    _top_space(fig)
    return _save(fig, out)


def demand_wape(wape_df: pd.DataFrame, city_ts: pd.DataFrame, out: Path | None = None) -> Path:
    """city_ts columns: target_ts, actual, naive, lgbm (citywide sums per hour)."""
    apply_mpl_theme()
    out = out or settings.figures_day2_dir / "03_h3_demand_forecast_wape.png"
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(13, 5.0), gridspec_kw={"width_ratios": [1, 1.15]})

    reg_names = {"Regular Days": "Regular days", "Ramadan Days (Sehri & Pre-Iftar)": "Ramadan days",
                 "Sale Surge Days": "Sale days", "Rainy Hours": "Rainy hours",
                 "Ramadan <-> Regular Transition Day": "Ramadan changeover day"}
    w = wape_df.copy()
    w["name"] = [("All test days" if i == 0 else reg_names.get(r, r)) for i, r in enumerate(w["regime"])]
    w = w.iloc[::-1].reset_index(drop=True)
    y = np.arange(len(w))
    h = 0.36
    b1 = ax1.barh(y + h / 2, w["seasonal_naive_24h_wape_pct"], height=h, color=GREY_LIGHT)
    b2 = ax1.barh(y - h / 2, w["lightgbm_wape_pct"], height=h, color=MARK)
    ax1.set_xlim(0, w["seasonal_naive_24h_wape_pct"].max() * 1.15)
    label_bars(ax1, b1, "{:.0f}%", horizontal=True, color=GREY_DARK)
    label_bars(ax1, b2, "{:.0f}%", horizontal=True, color=ACCENT)
    ax1.set_yticks(y)
    ax1.set_yticklabels(w["name"])
    for lbl, nm in zip(ax1.get_yticklabels(), w["name"]):
        if nm == "All test days":
            lbl.set_fontweight("semibold")
            lbl.set_color(INK)
    ax1.set_xlabel("Forecast error, WAPE (%), lower is better")
    xgrid(ax1)
    _legend(ax1, [Patch(color=GREY_LIGHT, label="Same hour yesterday"), Patch(color=MARK, label="LightGBM")],
            loc="upper right")
    _panel_title(ax1, "Error per hexagon-hour, by kind of day")

    ts = city_ts.sort_values("target_ts")
    ax2.plot(ts["target_ts"], ts["actual"], color=INK, lw=1.6)
    ax2.plot(ts["target_ts"], ts["naive"], color=GREY, lw=1.4, ls=(0, (4, 3)))
    ax2.plot(ts["target_ts"], ts["lgbm"], color=MARK, lw=2.2)
    ax2.set_ylabel("Orders per hour, citywide")
    import matplotlib.dates as mdates

    ax2.xaxis.set_major_locator(mdates.HourLocator(byhour=[0, 6, 12, 18]))
    ax2.xaxis.set_major_formatter(mdates.DateFormatter("%d %b\n%H:%M"))
    ygrid(ax2)
    _legend(ax2, [Line2D([], [], color=INK, lw=1.6, label="Actual"),
                  Line2D([], [], color=MARK, lw=2.2, label="LightGBM, 24 h ahead"),
                  Line2D([], [], color=GREY, lw=1.4, ls=(0, (4, 3)), label="Same hour yesterday")],
            loc="upper left", ncol=3, fontsize=9)
    ax2.set_ylim(0, float(ts[["actual", "naive", "lgbm"]].max().max()) * 1.22)
    hours = len(ts)
    _panel_title(ax2, f"Citywide orders, last {hours // 24} test days")

    red = float(wape_df.iloc[0]["wape_reduction_vs_naive24_pct"])
    headline(fig, f"The forecaster cuts hexagon-level error by {red:.0f}% against 'same hour yesterday'",
             "24-hour-ahead forecasts for every H3 cell. The gain is largest when the calendar shifts, like the Ramadan changeover.")
    _top_space(fig)
    return _save(fig, out)


def cod_pr_tiers(y_true, imb_scores, unw_scores, tier_df: pd.DataFrame, metrics: dict, out: Path | None = None) -> Path:
    from sklearn.metrics import precision_recall_curve

    apply_mpl_theme()
    out = out or settings.figures_day2_dir / "04_cod_risk_pr_curve_and_tiers.png"
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(12.5, 5.0))

    p_i, r_i, _ = precision_recall_curve(y_true, imb_scores)
    p_u, r_u, _ = precision_recall_curve(y_true, unw_scores)
    base = float(metrics["base_refusal_rate_pct"])
    ax1.plot(r_u * 100, p_u * 100, color=GREY, lw=1.4, ls=(0, (4, 3)))
    ax1.plot(r_i * 100, p_i * 100, color=MARK, lw=2.3)
    ax1.axhline(base, color=GREY_DARK, lw=1.1)
    ax1.text(55, base - 0.8, f"picking at random: {base:.1f}%", ha="left", va="top", fontsize=9, color=GREY_DARK)
    rc, pc = float(metrics["recall_at_top_10pct"]), float(metrics["precision_at_top_10pct"])
    ax1.scatter([rc], [pc], s=70, color=INK, zorder=5)
    ax1.annotate(f"riskiest 10% of orders:\ncatches {rc:.0f}% of refusals,\n{pc:.0f}% of them refuse",
                 (rc, pc), xytext=(14, 18), textcoords="offset points", fontsize=9.5, color=INK,
                 arrowprops=dict(arrowstyle="-", color=GREY_DARK, lw=0.8))
    ax1.set_xlim(0, 100)
    ax1.set_ylim(0, max(40.0, pc * 2.0))
    ax1.set_xlabel("Refusals caught (%)")
    ax1.set_ylabel("Flagged orders that refuse (%)")
    ygrid(ax1)
    _legend(ax1, [Line2D([], [], color=MARK, lw=2.3, label=f"Weighted for rare refusals (PR-AUC {metrics['imbalance_lgbm_pr_auc']:.3f})"),
                  Line2D([], [], color=GREY, lw=1.4, ls=(0, (4, 3)), label=f"Unweighted (PR-AUC {metrics['unweighted_pr_auc']:.3f})")],
            loc="upper right", fontsize=9)
    _panel_title(ax1, "Catching refusals before dispatch")

    names = {"CRITICAL": "Critical", "HIGH": "High", "MEDIUM": "Medium", "LOW": "Low"}
    x = np.arange(len(tier_df))
    w = 0.36
    b1 = ax2.bar(x - w / 2, tier_df["mean_pred_prob_pct"], width=w, color=GREY_LIGHT)
    b2 = ax2.bar(x + w / 2, tier_df["empirical_refusal_rate_pct"], width=w, color=MARK)
    ax2.set_ylim(0, tier_df[["mean_pred_prob_pct", "empirical_refusal_rate_pct"]].max().max() * 1.2)
    label_bars(ax2, b1, "{:.1f}%", color=GREY_DARK)
    label_bars(ax2, b2, "{:.1f}%", color=ACCENT)
    ax2.set_xticks(x)
    ax2.set_xticklabels([f"{names.get(t, t)}\n{s:.0f}% of COD" for t, s in zip(tier_df["risk_tier"], tier_df["share_of_cod_pct"])])
    ax2.set_ylabel("Refusal rate (%)")
    ygrid(ax2)
    _legend(ax2, [Patch(color=GREY_LIGHT, label="Predicted"), Patch(color=MARK, label="Actual")], loc="upper right")
    _panel_title(ax2, "Predicted risk matches what happened")

    headline(fig, f"Flagging the riskiest 10% of COD orders catches {rc:.0f}% of refusals",
             f"{metrics['lift_at_top_10pct']:.1f}× better than picking at random. Refusals are rare ({base:.1f}%), so precision stays modest by nature.")
    _top_space(fig)
    return _save(fig, out)


def cod_shap(shap_matrix, shap_sample: pd.DataFrame, out: Path | None = None) -> Path:
    import shap
    from matplotlib.colors import LinearSegmentedColormap

    apply_mpl_theme()
    out = out or settings.figures_day2_dir / "05_cod_risk_shap_summary.png"
    cmap = LinearSegmentedColormap.from_list("lo_hi", [GREY_LIGHT, GREY_MID, MARK, ACCENT])
    sample = shap_sample.copy()
    sample.columns = [_feat(c) for c in sample.columns]
    plt.figure(figsize=(10.5, 6.4))
    shap.summary_plot(shap_matrix, sample, max_display=12, show=False, cmap=cmap, plot_size=None, alpha=0.75)
    fig = plt.gcf()
    for ax in fig.axes:
        ax.set_facecolor(SURFACE)
        ax.tick_params(colors=INK_2, labelcolor=INK_2)
        for side in ("top", "right", "left"):
            ax.spines[side].set_visible(False)
        ax.xaxis.label.set_color(MUTED)
        ax.yaxis.label.set_color(MUTED)
    fig.axes[0].set_xlabel("Push toward refusal (SHAP value, log-odds)")
    fig.axes[0].axvline(0, color=GREY_DARK, lw=0.8)
    if len(fig.axes) > 1:
        fig.axes[1].set_ylabel("Feature value", color=MUTED)
        fig.axes[1].tick_params(labelsize=9)
    headline(fig, "An area's refusal history and a messy address push risk up the most",
             "Each dot is one COD order. Right of zero means more likely to be refused; amber means a high value of that feature.")
    fit_below_headline(fig)
    return _save(fig, out)


def prep_jit(naive_wait, static_wait, ml_wait, naive_food, static_food, ml_food, out: Path | None = None) -> Path:
    apply_mpl_theme()
    out = out or settings.figures_day2_dir / "06_prep_time_jit_dispatch_savings.png"
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(12.5, 4.9))

    pol = ["Send rider\nright away", "Hold by\nhub median", "Hold by\nprep-time model"]
    r = [float(np.mean(naive_wait)), float(np.mean(static_wait)), float(np.mean(ml_wait))]
    f = [float(np.mean(naive_food)), float(np.mean(static_food)), float(np.mean(ml_food))]
    x = np.arange(3)
    bars = ax1.bar(x, r, width=0.56, color=[GREY_LIGHT, GREY_LIGHT, MARK])
    ax1.set_ylim(0, max(r) * 1.25)
    for i, (b, fw) in enumerate(zip(bars, f)):
        ax1.text(b.get_x() + b.get_width() / 2, b.get_height() + max(r) * 0.1, f"{b.get_height():.2f} min",
                 ha="center", fontsize=10.5, color=ACCENT if i == 2 else INK_2, fontweight="semibold" if i == 2 else "normal")
        ax1.text(b.get_x() + b.get_width() / 2, b.get_height() + max(r) * 0.03, f"food waits {fw:.2f} min",
                 ha="center", fontsize=8.5, color=MUTED)
    ax1.set_xticks(x)
    ax1.set_xticklabels(pol)
    ax1.set_ylabel("Rider wait at the counter (min per order)")
    ygrid(ax1)
    _panel_title(ax1, "Average rider wait per order")

    bins = np.linspace(0, 22, 36)
    ax2.hist(np.clip(naive_wait, 0, 22), bins=bins, density=True, color=GREY_LIGHT)
    ax2.hist(np.clip(ml_wait, 0, 22), bins=bins, density=True, histtype="step", color=MARK, lw=2.2)
    ax2.set_xlabel("Rider wait at the counter (min)")
    ax2.set_ylabel("Share of orders")
    ax2.set_yticks([])
    ygrid(ax2)
    _legend(ax2, [Patch(color=GREY_LIGHT, label=f"Right away (avg {np.mean(naive_wait):.1f} min)"),
                  Line2D([], [], color=MARK, lw=2.2, label=f"Model hold (avg {np.mean(ml_wait):.1f} min)")],
            loc="upper right")
    _panel_title(ax2, "Most long waits disappear")

    headline(fig, f"Timing the rider to the food cuts counter waits from {r[0]:.1f} to {r[2]:.1f} minutes",
             f"The model saves {r[1] - r[2]:.2f} min an order beyond a simple hub-median hold, while food barely waits.")
    _top_space(fig)
    return _save(fig, out)


# =====================================================================================
# Day 3
# =====================================================================================
def _method_bars(ax, df: pd.DataFrame, chosen: str, title: str) -> None:
    d = df.sort_values("total_road_km", ascending=True).reset_index(drop=True)
    y = np.arange(len(d))[::-1]
    base = float(df.loc[df["method"] == "Rider_Chosen_Order", "total_road_km"].iloc[0])
    cols = []
    for m in d["method"]:
        cols.append(MARK if m == chosen else (GREY_DARK if m == "Rider_Chosen_Order" else GREY_LIGHT))
    bars = ax.barh(y, d["total_road_km"], color=cols, height=0.62)
    ax.set_xlim(0, base * 1.28)
    ax.set_ylim(-0.6, len(d) - 0.05)
    n_all = int(d["stops_served"].max())
    for i, (b, m, pct) in enumerate(zip(bars, d["method"], d["km_saved_vs_baseline_pct"])):
        r = d.iloc[i]
        txt = f"{b.get_width():.0f} km" + ("" if m == "Rider_Chosen_Order" else f"  −{pct:.0f}%")
        flag = ""  # a short bar is only a win if it delivers everything on time
        if m != "Rider_Chosen_Order" and int(r["stops_served"]) < n_all:
            flag = f"  drops {n_all - int(r['stops_served'])} of {n_all} stops"
        elif m != "Rider_Chosen_Order" and float(r["express_on_time_pct"]) < 99.9:
            flag = "  misses a 1 pm drop"
        ax.text(b.get_width() + base * 0.015, b.get_y() + b.get_height() / 2, txt, va="center", fontsize=9,
                color=ACCENT if m == chosen else INK_2, fontweight="semibold" if m == chosen else "normal")
        if flag:
            ax.annotate(flag, (b.get_width() + base * 0.015, b.get_y() + b.get_height() / 2), xytext=(len(txt) * 5.2, 0),
                        textcoords="offset points", va="center", fontsize=9, color=NEGATIVE)
    ax.set_yticks(y)
    ax.set_yticklabels([METHOD_LABELS.get(m, m) for m in d["method"]], fontsize=9.5)
    for lbl, m in zip(ax.get_yticklabels(), d["method"]):
        if m == chosen:
            lbl.set_color(ACCENT)
            lbl.set_fontweight("semibold")
    ax.set_xlabel("Total road distance (km)")
    xgrid(ax)
    _panel_title(ax, title)


def vrp_benchmarks(df_18: pd.DataFrame, df_fleet: pd.DataFrame, out: Path | None = None) -> Path:
    apply_mpl_theme()
    out = out or settings.figures_day3_dir / "01_vrp_baseline_vs_ortools.png"
    chosen = "ORTools_GuidedLocalSearch"
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(13.5, 5.4))
    _method_bars(ax1, df_18, chosen, "One rider, 18 parcels, 25 kg limit")
    _method_bars(ax2, df_fleet, chosen, "16 riders across 4 hubs, 144 stops")
    fb = float(df_fleet.loc[df_fleet["method"] == "Rider_Chosen_Order", "total_road_km"].iloc[0])
    fo = float(df_fleet.loc[df_fleet["method"] == chosen, "total_road_km"].iloc[0])
    others = pd.concat([df_18, df_fleet])
    others = others[others["method"] != "Rider_Chosen_Order"]
    target_note = ("Every planner clears the 15% target. " if others["km_saved_vs_baseline_pct"].min() >= 15 else "")
    headline(fig, f"Planned routes cut fleet distance by {(1 - fo / fb) * 100:.0f}%, from {fb:.0f} to {fo:.0f} km",
             f"Same parcels, riders, deadlines and weight limits. {target_note}Amber is the solver the maps and simulator use; "
             "red notes mark shorter routes that drop a stop or miss a 1 pm drop.")
    _top_space(fig)
    return _save(fig, out)


def batching_rolling(metrics: dict, out: Path | None = None) -> Path:
    """metrics: the day3_rolling_batching_metrics.json payload."""
    apply_mpl_theme()
    out = out or settings.figures_day3_dir / "03_batching_and_rolling_stability.png"
    bm = metrics["directional_batching"]
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(12, 4.8))

    b = ax1.bar(["First come,\nfirst served", "Grouped by\ndirection"],
                [bm["fifo_unbatched_total_km"], bm["directional_batched_total_km"]], width=0.5, color=[GREY_LIGHT, MARK])
    ax1.set_ylim(0, bm["fifo_unbatched_total_km"] * 1.2)
    label_bars(ax1, b, "{:.0f} km", bold_index=1)
    ax1.set_ylabel("Fleet road distance (km)")
    ygrid(ax1)
    _panel_title(ax1, "Distance for the same orders")

    free, lock = metrics["unconstrained_reopt_rider_switches"], metrics["stability_locked_rider_switches"]
    b2 = ax2.bar(["Re-plan everything\nevery 5 min", "Lock stops a rider\nis already heading to"], [free, lock],
                 width=0.5, color=[GREY_LIGHT, MARK])
    ax2.set_ylim(0, free * 1.2)
    for i, (bb, pct) in enumerate(zip(b2, [metrics["unconstrained_churn_pct"], metrics["stability_locked_churn_pct"]])):
        ax2.text(bb.get_x() + bb.get_width() / 2, bb.get_height() + free * 0.02, f"{int(bb.get_height())} moves ({pct:.0f}%)",
                 ha="center", fontsize=10, color=ACCENT if i == 1 else INK_2, fontweight="semibold" if i == 1 else "normal")
    ax2.set_ylabel("Stops moved to another rider")
    ygrid(ax2)
    _panel_title(ax2, f"Reshuffles over one hour, {metrics['total_dynamic_orders']} live orders")

    headline(fig, f"Grouping by direction saves {bm['batching_km_saved_pct']:.0f}% of distance; locking cuts reshuffles by {metrics['churn_reduction_pct']:.0f}%",
             f"Re-planned every {metrics['rolling_horizon_interval_mins']} minutes with {metrics['mid_route_cancellations_handled']} cancellations "
             f"and {metrics['doorstep_failures_retained_on_bike']} failed doorsteps along the way. Bundles span "
             f"{bm['directional_mean_angular_spread_deg']:.0f}\u00b0 of compass instead of {bm['fifo_mean_angular_spread_deg']:.0f}\u00b0.")
    _top_space(fig)
    return _save(fig, out)


PARETO_SHORT = {
    "1": "Shortest distance", "2": "Express first", "3": "Balanced", "4": "Equal workload cap",
    "5": "Fair + prayer & meal breaks", "6": "Production",
}


def pareto(pareto_df: pd.DataFrame, out: Path | None = None) -> Path:
    apply_mpl_theme()
    out = out or settings.figures_day3_dir / "04_cost_ontime_fairness_tradeoff.png"
    fig, ax = plt.subplots(figsize=(10.5, 5.4))
    d = pareto_df.copy()
    d["key"] = d["policy"].str.split(".").str[0].str.strip()
    prod = d["key"] == "6"
    ax.scatter(d.loc[~prod, "cost_per_stop_pkr"], d.loc[~prod, "fairness_index_pct"], s=90, color=GREY_DARK, zorder=3)
    ax.scatter(d.loc[prod, "cost_per_stop_pkr"], d.loc[prod, "fairness_index_pct"], s=170, color=MARK,
               edgecolor=ACCENT, linewidth=1.2, zorder=4)
    offsets = {"1": (-10, 16), "2": (10, -16), "3": (-10, 8), "4": (10, -2), "5": (-10, 6), "6": (12, -6)}
    for _, r in d.iterrows():
        dx, dy = offsets.get(r["key"], (8, 4))
        is_p = r["key"] == "6"
        ax.annotate(f"{PARETO_SHORT.get(r['key'], r['policy'])}\nPKR {r['cost_per_stop_pkr']:.0f} · Gini {r['workload_gini']:.2f}",
                    (r["cost_per_stop_pkr"], r["fairness_index_pct"]), xytext=(dx, dy), textcoords="offset points",
                    ha="left" if dx > 0 else "right", va="center", fontsize=9.5,
                    color=ACCENT if is_p else INK_2, fontweight="semibold" if is_p else "normal")
    ax.set_xlim(d["cost_per_stop_pkr"].min() - 14, d["cost_per_stop_pkr"].max() + 22)
    ax.set_ylim(d["fairness_index_pct"].min() - 8, d["fairness_index_pct"].max() + 8)
    ax.set_xlabel("Routing cost per stop (PKR)")
    ax.set_ylabel("Workload fairness, 1 − Gini (%)")
    ygrid(ax)
    lo, hi = d["on_time_pct"].min(), d["on_time_pct"].max()
    headline(fig, "Spreading work fairly costs more per stop",
             f"Six dispatch policies on the same 144-stop wave, all {lo:.0f}–{hi:.0f}% on time. The breaks policy also "
             "changes the workload penalty, so its extra cost is not the break alone.")
    _top_space(fig)
    return _save(fig, out)


# =====================================================================================
# Day 4
# =====================================================================================
def twin_validation(daily: pd.DataFrame, val_df: pd.DataFrame, out: Path | None = None) -> Path:
    """daily: day4_twin_validation.json daily_trajectory as a frame; val_df: the KPI comparison table."""
    apply_mpl_theme()
    out = out or settings.figures_day4_dir / "01_digital_twin_validation.png"
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(12.5, 4.9))

    x = np.arange(len(daily))
    ax1.plot(x, daily["postgis_mean_mins"], color=INK, lw=1.8, marker="o", ms=4.5)
    ax1.plot(x, daily["twin_mean_mins"], color=MARK, lw=2.2, marker="o", ms=4.5)
    ax1.set_xticks(x)
    ax1.set_xticklabels([pd.Timestamp(s).strftime("%d %b") for s in daily["sim_date"]], rotation=0, fontsize=8.5)
    if "regime" in daily:
        for xi, rg in zip(x, daily["regime"]):
            if "Rain" in str(rg):
                ax1.axvspan(xi - 0.4, xi + 0.4, color=MARK_SOFT, lw=0, zorder=0)
                ax1.text(xi, ax1.get_ylim()[1], "rain", ha="center", va="top", fontsize=8.5, color=ACCENT)
    ax1.set_ylabel("Mean delivery time (min)")
    ygrid(ax1)
    _legend(ax1, [Line2D([], [], color=INK, lw=1.8, marker="o", ms=4.5, label="Real orders (PostGIS)"),
                  Line2D([], [], color=MARK, lw=2.2, marker="o", ms=4.5, label="Simulator")],
            loc="upper center", bbox_to_anchor=(0.5, 1.0))
    _panel_title(ax1, "Day by day over the 10 replayed days")

    names = {"Mean Delivery Duration (min)": "Mean delivery time", "P90 Delivery Duration (min)": "Slowest 10% (P90)",
             "On-Time SLA (%)": "On time", "Linehaul Road Distance (km/order)": "Road km per order",
             "Fleet Shift Utilization (%)": "Rider utilisation", "COD Doorstep Refusal (%)": "COD refusals"}
    v = val_df.sort_values("rel_error_pct").reset_index(drop=True)
    y = np.arange(len(v))
    mean_err = float(val_df["rel_error_pct"].mean())
    bars = ax2.barh(y, v["rel_error_pct"], color=GREY_LIGHT, height=0.58)
    for b, (_, r) in zip(bars, v.iterrows()):
        a, t = r["postgis_actual"], r["simpy_digital_twin"]
        ax2.text(b.get_width() + 0.25, b.get_y() + b.get_height() / 2, f"{b.get_width():.1f}%   real {a:.1f}, simulated {t:.1f}",
                 va="center", fontsize=9, color=INK_2)
    ax2.set_yticks(y)
    ax2.set_yticklabels([names.get(m, m) for m in v["metric"]])
    ax2.set_xlim(0, v["rel_error_pct"].max() * 1.9)
    ax2.set_ylim(-0.6, len(v) - 0.1)
    ax2.set_xlabel("Gap between simulator and real data (%)")
    xgrid(ax2)
    _panel_title(ax2, "Gap on each headline number")

    headline(fig, f"The simulator lands within {mean_err:.0f}% of real operations on average",
             "Replaying 10 days of real orders. It runs a little slow, most of all in the rain and in the slowest deliveries.")
    _top_space(fig)
    return _save(fig, out)


POLICY_NAMES = {"1_Greedy_Immediate": "Nearest free rider", "2_Hungarian_Batch_5m": "Batch every 2 min",
                "3_ORTools_Rolling_VRP": "Rolling OR-Tools"}
POLICY_COLS = {"1_Greedy_Immediate": GREY_LIGHT, "2_Hungarian_Batch_5m": GREY_MID, "3_ORTools_Rolling_VRP": MARK}


def policies_10day(daily_df: pd.DataFrame, summary_df: pd.DataFrame, out: Path | None = None) -> Path:
    apply_mpl_theme()
    out = out or settings.figures_day4_dir / "02_dispatch_policies_10day_comparison.png"
    fig, axes = plt.subplots(1, 3, figsize=(15, 4.9))

    for pol, grp in daily_df.groupby("policy_name"):
        g = grp.sort_values("sim_date")
        col = POLICY_COLS.get(pol, GREY)
        axes[0].plot([pd.Timestamp(s).strftime("%d %b") for s in g["sim_date"]], g["cost_per_order_pkr"],
                     color=GREY_DARK if col == GREY_MID else col, lw=2.4 if col == MARK else 1.8, marker="o", ms=4)
        last = g.iloc[-1]
        axes[0].annotate(POLICY_NAMES.get(pol, pol), (len(g) - 1, last["cost_per_order_pkr"]), xytext=(6, 0),
                         textcoords="offset points", va="center", fontsize=9,
                         color=ACCENT if col == MARK else INK_2, fontweight="semibold" if col == MARK else "normal")
    axes[0].tick_params(axis="x", rotation=0, labelsize=8)
    for i, lbl in enumerate(axes[0].get_xticklabels()):
        lbl.set_visible(i % 2 == 0)
    axes[0].set_xlim(-0.4, len(daily_df["sim_date"].unique()) + 2.6)
    axes[0].set_ylabel("Cost per delivered order (PKR)")
    ygrid(axes[0])
    _panel_title(axes[0], "Daily cost per order")

    s = summary_df.reset_index(drop=True)
    xp = np.arange(len(s))
    lh = (s["km_per_order"] - s["deadhead_km_per_order"]).to_numpy()
    dh = s["deadhead_km_per_order"].to_numpy()
    axes[1].bar(xp, lh, width=0.56, color=GREY_DARK)
    axes[1].bar(xp, dh, bottom=lh, width=0.56, color=GREY_LIGHT)
    best = int(np.argmin(s["km_per_order"]))
    for i, tot in enumerate(s["km_per_order"]):
        axes[1].text(i, tot + 0.2, f"{tot:.1f} km", ha="center", fontsize=10,
                     color=ACCENT if i == best else INK_2, fontweight="semibold" if i == best else "normal")
    axes[1].set_xticks(xp)
    axes[1].set_xticklabels([POLICY_NAMES.get(p, p).replace(" ", "\n", 1) for p in s["policy_name"]])
    axes[1].set_ylim(0, s["km_per_order"].max() * 1.2)
    axes[1].set_ylabel("Road km per order")
    ygrid(axes[1])
    _legend(axes[1], [Patch(color=GREY_DARK, label="With a parcel"), Patch(color=GREY_LIGHT, label="Riding empty")],
            loc="upper right")
    _panel_title(axes[1], "Distance per order")

    b = axes[2].bar(xp, s["on_time_pct"], width=0.56, color=[POLICY_COLS.get(p, GREY) for p in s["policy_name"]])
    axes[2].set_ylim(0, 112)
    best_ot = int(np.argmax(s["on_time_pct"]))
    label_bars(axes[2], b, "{:.0f}%", bold_index=best_ot)
    axes[2].set_xticks(xp)
    axes[2].set_xticklabels([POLICY_NAMES.get(p, p).replace(" ", "\n", 1) for p in s["policy_name"]])
    axes[2].set_ylabel("Delivered on time (%)")
    ygrid(axes[2])
    _panel_title(axes[2], "On-time delivery")

    ort = s[s["policy_name"] == "3_ORTools_Rolling_VRP"]
    saved = float(ort["cost_saved_vs_greedy_pct"].iloc[0]) if len(ort) else float(s["cost_saved_vs_greedy_pct"].max())
    note = ""
    if len(ort) and float(ort["on_time_pct"].iloc[0]) < float(s["on_time_pct"].max()):
        top = s.loc[s["on_time_pct"].idxmax()]
        note = (f" OR-Tools gives up some on-time delivery for that: {float(ort['on_time_pct'].iloc[0]):.0f}% against "
                f"{float(top['on_time_pct']):.0f}% for {POLICY_NAMES.get(top['policy_name'], top['policy_name']).lower()}.")
    headline(fig, f"Rolling OR-Tools dispatch costs {saved:.0f}% less per order than sending the nearest free rider",
             f"Three policies replayed on the same {int(s['total_orders'].iloc[0]):,} orders over 10 simulated days. "
             f"The nearest-free-rider reference ignores prep time and zones, so it is a weak baseline.{note}")
    _top_space(fig)
    return _save(fig, out)


def rl_learning(curve_df: pd.DataFrame, eval_df: pd.DataFrame, out: Path | None = None) -> Path:
    apply_mpl_theme()
    out = out or settings.figures_day4_dir / "03_rl_learning_and_regime_honesty.png"
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(13.5, 5.0), gridspec_kw={"width_ratios": [1, 1.2]})

    for algo, col, lw in [("DQN", GREY_DARK, 1.8), ("PPO", MARK, 2.4)]:
        sc = curve_df[curve_df["algorithm"] == algo].copy()
        sc["smooth"] = sc["total_reward"].rolling(25, min_periods=3).mean()
        ax1.plot(sc["timestep"], sc["total_reward"], color=col, lw=0.5, alpha=0.10)
        ax1.plot(sc["timestep"], sc["smooth"], color=col, lw=lw)
        last = sc.dropna(subset=["smooth"]).iloc[-1]
        ax1.annotate(algo, (last["timestep"], last["smooth"]), xytext=(6, 0) if algo == "PPO" else (0, 22),
                     textcoords="offset points", ha="left" if algo == "PPO" else "center",
                     va="center", fontsize=10, color=ACCENT if algo == "PPO" else GREY_DARK, fontweight="semibold")
    ax1.set_xlabel("Training steps (72 steps = one simulated day)")
    ax1.set_ylabel("Reward per episode (25-episode average)")
    ax1.xaxis.set_major_formatter(plt.FuncFormatter(lambda v, _: f"{v / 1000:.0f}k" if v else "0"))
    ygrid(ax1)
    _panel_title(ax1, "Reward climbs as the agents train")

    reg = ["Regular_Peak", "Ramadan_Iftar", "Sale_Surge", "Flash_Rain_Shock"]
    reg_lbl = ["Regular dinner", "Ramadan pre-iftar", "Sale surge", "Flash rain"]
    specs = [("1_No_Repositioning", "No repositioning", GREY_LIGHT), ("2_Reactive_Queue_Rule", "Simple queue rule", GREY),
             ("3_DQN_Repositioning", "DQN agent", GREY_DARK), ("4_PPO_Repositioning", "PPO agent", MARK)]
    x = np.arange(len(reg))
    w = 0.2

    def _val(p, r):
        row = eval_df[(eval_df["policy_name"] == p) & (eval_df["regime"] == r)]
        return float(row["on_time_pct"].iloc[0]) if len(row) else np.nan

    for i, (p, lbl, col) in enumerate(specs):
        ax2.bar(x + (i - 1.5) * w, [_val(p, r) for r in reg], width=w, color=col, label=lbl)
    gains = []
    for xi, r in zip(x, reg):
        best_rl = max(_val("3_DQN_Repositioning", r), _val("4_PPO_Repositioning", r))
        g = best_rl - _val("1_No_Repositioning", r)
        gains.append(g)
        ax2.text(xi, 101.5, f"+{g:.0f} pts", ha="center", fontsize=9.5,
                 color=ACCENT if g >= 5 else GREY_DARK, fontweight="semibold" if g >= 5 else "normal")
    ax2.set_xticks(x)
    ax2.set_xticklabels(reg_lbl)
    ax2.set_ylim(50, 106)
    ax2.set_ylabel("Delivered on time (%)")
    ygrid(ax2)
    ax2.legend(loc="upper center", bbox_to_anchor=(0.5, -0.09), ncol=4, fontsize=9)
    _panel_title(ax2, "Best RL agent against no repositioning")

    best_i = int(np.nanargmax(gains))
    worst_i = int(np.nanargmin(gains))
    when = {"Regular_Peak": "at regular dinner peaks", "Ramadan_Iftar": "before iftar in Ramadan",
            "Sale_Surge": "on sale days", "Flash_Rain_Shock": "in a sudden storm"}
    headline(fig, f"Moving riders ahead of demand helps most {when[reg[best_i]]}, least {when[reg[worst_i]]}",
             f"On-time delivery in four kinds of day. In a flash storm the best agent adds only {gains[worst_i]:.1f} points over leaving riders where they are.")
    _top_space(fig)
    return _save(fig, out)

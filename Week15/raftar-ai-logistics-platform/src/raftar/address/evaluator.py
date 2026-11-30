"""Evaluate Task 3 Address Intelligence pipeline on 200 labeled Lahore addresses."""

from __future__ import annotations

import json
from pathlib import Path
import folium
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from tqdm import tqdm

from raftar.address.benchmark import generate_200_labeled_addresses
from raftar.address.geocoder import HybridLahoreGeocoder
from raftar.address.llm_parser import GeminiAddressParser
from raftar.address.normalizer import normalize_address
from raftar.config import settings
from raftar.db import get_psycopg_conn
from raftar.routing.osrm_client import haversine_km


def evaluate_200_addresses(
    enable_nominatim: bool = True,
    use_llm: bool = True,
    save_to_db: bool = True,
) -> tuple[pd.DataFrame, dict, Path, Path]:
    """
    Run Normalizer -> Gemini LLM Parser -> Hybrid Nominatim+Landmark Geocoder
    across all 200 labeled Lahore addresses and compute % within 100m.
    """
    bench_df = generate_200_labeled_addresses(n_samples=200)
    normalized_list = [normalize_address(raw) for raw in bench_df["raw_address"].tolist()]

    parser = GeminiAddressParser(use_llm=use_llm)
    parsed_list = parser.parse_batch(normalized_list)

    geocoder = HybridLahoreGeocoder(enable_nominatim=enable_nominatim)

    records = []
    for row, norm_text, parsed in tqdm(
        zip(bench_df.itertuples(index=False), normalized_list, parsed_list),
        total=len(bench_df),
        desc="Geocoding 200 Lahore addresses",
    ):
        geo = geocoder.geocode(parsed)
        err_m = float(haversine_km(row.true_lat, row.true_lon, geo.lat, geo.lon)) * 1000.0
        records.append(
            {
                "address_id": int(row.address_id),
                "raw_address": row.raw_address,
                "normalized_address": norm_text,
                "parsed_house": parsed.house,
                "parsed_street": parsed.street,
                "parsed_block": parsed.block,
                "parsed_area": parsed.area,
                "parsed_landmark": parsed.landmark,
                "true_area": row.true_area,
                "true_lat": float(row.true_lat),
                "true_lon": float(row.true_lon),
                "pred_lat": round(geo.lat, 6),
                "pred_lon": round(geo.lon, 6),
                "geocode_source": geo.source,
                "confidence_score": round(geo.confidence, 3),
                "error_meters": round(err_m, 2),
                "within_100m": bool(err_m <= 100.0),
                "within_250m": bool(err_m <= 250.0),
            }
        )

    res_df = pd.DataFrame(records)
    csv_path = settings.processed_dir / "address_eval_200_results.csv"
    res_df.to_csv(csv_path, index=False)

    metrics = {
        "total_evaluated": int(len(res_df)),
        "pct_within_100m": round(float(res_df["within_100m"].mean() * 100.0), 2),
        "pct_within_250m": round(float(res_df["within_250m"].mean() * 100.0), 2),
        "median_error_m": round(float(res_df["error_meters"].median()), 2),
        "mean_error_m": round(float(res_df["error_meters"].mean()), 2),
        "mean_confidence": round(float(res_df["confidence_score"].mean()), 3),
        "high_conf_pct_within_100m": round(
            float(res_df.loc[res_df["confidence_score"] >= 0.80, "within_100m"].mean() * 100.0), 2
        )
        if (res_df["confidence_score"] >= 0.80).any()
        else 0.0,
        "parser_mode": parser.model_name if parser.use_llm else "heuristic_fallback",
        "source_breakdown": res_df["geocode_source"].value_counts().to_dict(),
    }
    (settings.processed_dir / "day1_address_eval_metrics.json").write_text(
        json.dumps(metrics, indent=2), encoding="utf-8"
    )

    if save_to_db:
        _persist_eval_to_postgis(res_df)

    fig_path = _plot_address_eval(res_df, metrics)
    map_path = _build_address_accuracy_map(res_df, metrics)
    return res_df, metrics, fig_path, map_path


def _persist_eval_to_postgis(res_df: pd.DataFrame) -> None:
    """Save the 200 evaluated addresses into PostGIS table `address_eval_results`."""
    with get_psycopg_conn() as conn:
        with conn.cursor() as cur:
            cur.execute("TRUNCATE TABLE address_eval_results;")
            insert_sql = """
                INSERT INTO address_eval_results (
                    address_id, raw_address, normalized_address,
                    parsed_house, parsed_street, parsed_block, parsed_area, parsed_landmark,
                    true_area, true_lat, true_lon, pred_lat, pred_lon,
                    geocode_source, confidence_score, error_meters, within_100m,
                    true_geom, pred_geom
                ) VALUES (
                    %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s,
                    ST_SetSRID(ST_MakePoint(%s, %s), 4326)::geography,
                    ST_SetSRID(ST_MakePoint(%s, %s), 4326)::geography
                )
            """
            for r in res_df.itertuples(index=False):
                cur.execute(
                    insert_sql,
                    (
                        int(r.address_id),
                        r.raw_address,
                        r.normalized_address,
                        r.parsed_house,
                        r.parsed_street,
                        r.parsed_block,
                        r.parsed_area,
                        r.parsed_landmark,
                        r.true_area,
                        float(r.true_lat),
                        float(r.true_lon),
                        float(r.pred_lat),
                        float(r.pred_lon),
                        r.geocode_source,
                        float(r.confidence_score),
                        float(r.error_meters),
                        bool(r.within_100m),
                        float(r.true_lon),
                        float(r.true_lat),
                        float(r.pred_lon),
                        float(r.pred_lat),
                    ),
                )
        conn.commit()


def _plot_address_eval(res_df: pd.DataFrame, metrics: dict) -> Path:
    fig, axes = plt.subplots(1, 2, figsize=(12.5, 4.8), dpi=140)
    ax1, ax2 = axes

    sorted_err = np.sort(res_df["error_meters"].clip(upper=1000.0).to_numpy())
    cdf = np.arange(1, len(sorted_err) + 1) / len(sorted_err) * 100.0
    ax1.plot(sorted_err, cdf, color="#006d2c", lw=2.4)
    ax1.axvline(100.0, color="#de2d26", linestyle="--", lw=1.8, label=f"100m Threshold ({metrics['pct_within_100m']:.1f}%)")
    ax1.set_xlabel("Geocoding Error (meters, clipped at 1,000m)")
    ax1.set_ylabel("Cumulative % of Addresses")
    ax1.set_title("Cumulative Geocoding Accuracy on 200 Lahore Addresses")
    ax1.set_ylim(0, 102)
    ax1.legend(loc="lower right")
    ax1.grid(alpha=0.25)

    bins = pd.cut(res_df["confidence_score"], bins=[0.0, 0.55, 0.75, 0.85, 1.0], include_lowest=True)
    calib = res_df.groupby(bins, observed=False).agg(
        acc_100m=("within_100m", lambda s: float(s.mean() * 100.0) if len(s) else 0.0),
        count=("address_id", "count"),
    )
    labels = [f"{iv}\n(n={cnt})" for iv, cnt in zip(calib.index.astype(str), calib["count"])]
    ax2.bar(labels, calib["acc_100m"], color="#3182bd", width=0.52)
    ax2.set_ylim(0, 105)
    ax2.set_ylabel("% Within 100m")
    ax2.set_xlabel("Confidence Score Tier")
    ax2.set_title("Confidence Score Calibration vs. Sub-100m Accuracy")
    ax2.grid(alpha=0.25, axis="y")

    plt.tight_layout()
    out_path = settings.figures_day1_dir / "03_address_accuracy_eval.png"
    fig.savefig(out_path)
    plt.close(fig)
    return out_path


def _build_address_accuracy_map(res_df: pd.DataFrame, metrics: dict) -> Path:
    m = folium.Map(
        location=[settings.lahore_center_lat, settings.lahore_center_lon],
        zoom_start=12,
        tiles="CartoDB positron",
    )
    fg_ok = folium.FeatureGroup(name=f"Within 100m ({metrics['pct_within_100m']:.1f}%)", show=True)
    fg_miss = folium.FeatureGroup(name="> 100m Error", show=True)

    for r in res_df.itertuples(index=False):
        color = "#1a9850" if r.within_100m else "#d73027"
        target_fg = fg_ok if r.within_100m else fg_miss
        folium.PolyLine(
            locations=[[r.true_lat, r.true_lon], [r.pred_lat, r.pred_lon]],
            color=color,
            weight=2,
            opacity=0.75,
        ).add_to(target_fg)
        folium.CircleMarker(
            location=[r.pred_lat, r.pred_lon],
            radius=5,
            color=color,
            fill=True,
            fill_opacity=0.9,
            tooltip=(
                f"<b>#{r.address_id}</b>: {r.raw_address}<br>"
                f"Parsed Landmark: {r.parsed_landmark} | Area: {r.parsed_area}<br>"
                f"Error: <b>{r.error_meters:.1f} m</b> | Confidence: {r.confidence_score:.2f} ({r.geocode_source})"
            ),
        ).add_to(target_fg)

    fg_ok.add_to(m)
    fg_miss.add_to(m)
    folium.LayerControl(collapsed=False).add_to(m)
    out_path = settings.maps_day1_dir / "02_address_accuracy_map.html"
    m.save(str(out_path))
    return out_path

"""Evaluate Task 3 Address Intelligence pipeline on 200 labeled Lahore addresses."""

from __future__ import annotations

import json
from pathlib import Path
import folium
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
    from raftar.viz.figures import address_eval

    return address_eval(res_df, metrics)


def _build_address_accuracy_map(res_df: pd.DataFrame, metrics: dict) -> Path:
    from raftar.viz import theme as T

    m = T.new_map([settings.lahore_center_lat, settings.lahore_center_lon], zoom_start=12)
    fg_ok = folium.FeatureGroup(name=f"Within 100 m ({metrics['pct_within_100m']:.0f}%)", show=True)
    fg_miss = folium.FeatureGroup(name="More than 100 m off", show=True)

    for r in res_df.itertuples(index=False):
        color = T.POSITIVE if r.within_100m else T.NEGATIVE
        target_fg = fg_ok if r.within_100m else fg_miss
        folium.PolyLine(
            locations=[[r.true_lat, r.true_lon], [r.pred_lat, r.pred_lon]],
            color=color,
            weight=2,
            opacity=0.8,
        ).add_to(target_fg)
        folium.CircleMarker(
            location=[r.pred_lat, r.pred_lon],
            radius=5,
            color=T.SURFACE,
            weight=1.5,
            fill=True,
            fill_color=color,
            fill_opacity=0.95,
            tooltip=(
                f"<b>#{r.address_id}</b> {r.raw_address}<br>"
                f"Landmark: {r.parsed_landmark}, {r.parsed_area}<br>"
                f"Off by <b>{r.error_meters:.0f} m</b>, {r.confidence_score * 100:.0f}% confidence"
            ),
        ).add_to(target_fg)

    fg_ok.add_to(m)
    fg_miss.add_to(m)
    T.add_key(m, "Map key", [("dot", T.POSITIVE, "Placed within 100 m"), ("dot", T.NEGATIVE, "More than 100 m off"),
                             ("line", T.GREY_DARK, "Line to the true door")])
    folium.LayerControl(collapsed=False).add_to(m)
    out_path = settings.maps_day1_dir / "02_address_accuracy_map.html"
    m.save(str(out_path))
    return out_path

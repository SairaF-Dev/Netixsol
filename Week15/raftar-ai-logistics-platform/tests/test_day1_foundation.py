"""Automated pytest suite for Week 15 Day 1 Geospatial Foundation."""

from __future__ import annotations

import numpy as np
import pandas as pd
from sqlalchemy import text

from raftar.address.llm_parser import heuristic_parse_address
from raftar.address.normalizer import normalize_address
from raftar.db import check_postgis_version, get_sqlalchemy_engine
from raftar.routing.osrm_client import OSRMClient, haversine_km
from raftar.simulation.lahore_hubs import generate_hubs_df, generate_riders_df
from raftar.spatial.h3_grid import assign_h3_columns, cell_to_geojson_polygon, lahore_cell_metrics


def test_haversine_accuracy():
    # Mall Road to Johar Town (~9.8 km straight line)
    dist = float(haversine_km(31.5204, 74.3587, 31.4697, 74.2728))
    assert 8.0 < dist < 12.0


def test_address_normalizer_pakistani_cues():
    raw = "H# 14/B, St#7, Blk G1, Butt Sweets ke samne, Jhr Twn, Lhr"
    norm = normalize_address(raw)
    assert "House 14-B" in norm
    assert "Street 7" in norm
    assert "Block G1" in norm
    assert "Opposite" in norm
    assert "Johar Town" in norm
    assert "Lahore" in norm

    parsed = heuristic_parse_address(norm)
    assert parsed.house == "14-B"
    assert parsed.street == "Street 7"
    assert parsed.block == "Block G1"


def test_h3_indexing_and_polygon_closure():
    hubs = generate_hubs_df()
    riders = generate_riders_df(hubs, n_riders=800)
    assert len(hubs) == 15
    assert len(riders) == 800
    assert {"h3_res7", "h3_res8", "h3_res9"}.issubset(hubs.columns)

    poly = cell_to_geojson_polygon(hubs.iloc[0]["h3_res8"])
    assert poly["type"] == "Polygon"
    ring = poly["coordinates"][0]
    assert len(ring) >= 7
    assert ring[0] == ring[-1]

    area_8, edge_8 = lahore_cell_metrics(8)
    assert 0.60 < area_8 < 0.95
    assert 400.0 < edge_8 < 620.0


def test_osrm_routing_and_matrix():
    osrm = OSRMClient()
    assert osrm.is_healthy(), "OSRM container must be running on port 5000"
    res = osrm.route(31.5102, 74.3441, 31.4697, 74.2728)
    assert res.road_distance_km >= res.straight_line_km * 0.98
    assert res.duration_mins > 1.0
    assert len(res.geometry_latlon) > 5

    dur_mat, dist_mat = osrm.travel_time_matrix(
        [(31.5102, 74.3441), (31.4839, 74.3257)],
        [(31.4697, 74.2728), (31.4622, 74.4085)],
    )
    assert dur_mat.shape == (2, 2)
    assert dist_mat.shape == (2, 2)
    assert not np.isnan(dur_mat).any()


def test_postgis_connection_and_schema():
    ver = check_postgis_version()
    assert "3." in ver

    engine = get_sqlalchemy_engine()
    with engine.connect() as conn:
        order_cnt = conn.execute(text("SELECT COUNT(*) FROM orders")).scalar_one()
        rider_cnt = conn.execute(text("SELECT COUNT(*) FROM riders")).scalar_one()
        eval_cnt = conn.execute(text("SELECT COUNT(*) FROM address_eval_results")).scalar_one()
        pct_100m = conn.execute(
            text("SELECT AVG(CASE WHEN within_100m THEN 100.0 ELSE 0.0 END) FROM address_eval_results")
        ).scalar_one()
        assert order_cnt >= 1_000_000, f"Expected ~1.5M orders across 60 days, got {order_cnt}"
        assert rider_cnt == 800
        assert eval_cnt == 200
        assert float(pct_100m) >= 85.0

"""Task 1: Lahore OSMnx street network extraction and Straight-Line vs Road routing analysis."""

from __future__ import annotations

import json
from pathlib import Path
import folium
import matplotlib.pyplot as plt
import networkx as nx
import numpy as np
import osmnx as ox
import pandas as pd

from raftar.config import settings
from raftar.routing.osrm_client import OSRMClient, haversine_km


# Showcase corridors in Lahore where straight-line distance severely underpredicts real road routing
SHOWCASE_CORRIDORS = [
    {
        "name": "Canal Bank U-Turn Trap (Johar Town -> Muslim Town)",
        "origin": (31.4697, 74.2728),
        "dest": (31.5194, 74.3262),
    },
    {
        "name": "Railway & Cantt Barrier (Gulberg III -> Saddar Cantt)",
        "origin": (31.5102, 74.3441),
        "dest": (31.5398, 74.3872),
    },
    {
        "name": "Ravi River Bridge Bottleneck (Walled City -> Shahdara)",
        "origin": (31.5880, 74.3150),
        "dest": (31.6215, 74.2935),
    },
    {
        "name": "Dense Old Streets (Anarkali -> Garhi Shahu)",
        "origin": (31.5686, 74.3105),
        "dest": (31.5634, 74.3528),
    },
    {
        "name": "Peripheral Ring Detour (DHA Phase 6 -> Model Town)",
        "origin": (31.4685, 74.4460),
        "dest": (31.4839, 74.3257),
    },
]


def load_or_download_lahore_graph(force: bool = False) -> nx.MultiDiGraph:
    """Download Lahore urban drivable street network via OSMnx and cache GraphML + road nodes CSV."""
    ox.settings.use_cache = True
    ox.settings.cache_folder = str(settings.project_root / "osmnx_cache")

    graphml_path = settings.processed_dir / "lahore_drive.graphml"
    nodes_csv_path = settings.processed_dir / "lahore_road_nodes.csv"

    if graphml_path.exists() and not force:
        print(f"[OSMnx] Loading cached Lahore graph from {graphml_path}")
        G = ox.load_graphml(graphml_path)
    else:
        # OSMnx v2 bbox tuple format is (west, south, east, north)
        bbox = (
            settings.core_west,
            settings.core_south,
            settings.core_east,
            settings.core_north,
        )
        print(f"[OSMnx] Downloading Lahore drivable road network for bbox={bbox}...")
        G = ox.graph_from_bbox(bbox=bbox, network_type="drive", simplify=True)
        ox.save_graphml(G, graphml_path)
        print(f"[OSMnx] Saved GraphML -> {graphml_path}")

    if not nodes_csv_path.exists() or force:
        nodes_gdf = ox.graph_to_gdfs(G, nodes=True, edges=False).reset_index()
        nodes_df = nodes_gdf[["osmid", "y", "x", "street_count"]].rename(
            columns={"y": "lat", "x": "lon"}
        )
        nodes_df.to_csv(nodes_csv_path, index=False)
        print(f"[OSMnx] Cached {len(nodes_df):,} road nodes -> {nodes_csv_path}")

    return G


def summarize_road_network(G: nx.MultiDiGraph) -> dict:
    """Extract core road network summary statistics and save JSON report."""
    edges_gdf = ox.graph_to_gdfs(G, nodes=False, edges=True)
    total_road_km = float(edges_gdf["length"].sum()) / 1000.0

    # Flatten list-valued highway tags
    hw_series = edges_gdf["highway"].apply(lambda x: x[0] if isinstance(x, list) else str(x))
    hw_km = (
        edges_gdf.assign(hw=hw_series)
        .groupby("hw")["length"]
        .sum()
        .div(1000.0)
        .sort_values(ascending=False)
        .round(2)
        .to_dict()
    )

    summary = {
        "nodes_count": int(G.number_of_nodes()),
        "edges_count": int(G.number_of_edges()),
        "total_directed_road_km": round(total_road_km, 2),
        "highway_breakdown_km": hw_km,
    }
    out_path = settings.processed_dir / "day1_road_network_summary.json"
    out_path.write_text(json.dumps(summary, indent=2), encoding="utf-8")
    return summary


def run_circuity_analysis(
    osrm: OSRMClient,
    n_pairs: int = 3000,
    seed: int = 42,
) -> tuple[pd.DataFrame, Path, Path]:
    """
    Compare straight-line Haversine distance vs real OSRM road distance & travel time
    across Lahore road nodes, plus build an interactive detour map and static chart.
    """
    nodes_csv = settings.processed_dir / "lahore_road_nodes.csv"
    if not nodes_csv.exists():
        load_or_download_lahore_graph()
    nodes_df = pd.read_csv(nodes_csv)

    rng = np.random.default_rng(seed)
    src_sample = nodes_df.sample(n=60, random_state=seed)[["lat", "lon"]].to_numpy()
    dst_sample = nodes_df.sample(n=max(50, n_pairs // 60), random_state=seed + 1)[
        ["lat", "lon"]
    ].to_numpy()

    sources = [(float(r[0]), float(r[1])) for r in src_sample]
    dests = [(float(r[0]), float(r[1])) for r in dst_sample]

    dur_mat, dist_mat = osrm.travel_time_matrix(sources, dests)

    records = []
    for i, (slat, slon) in enumerate(sources):
        for j, (dlat, dlon) in enumerate(dests):
            straight = float(haversine_km(slat, slon, dlat, dlon))
            road = float(dist_mat[i, j])
            dur = float(dur_mat[i, j])
            if straight < 0.4 or np.isnan(road) or road <= 0:
                continue
            records.append(
                {
                    "origin_lat": slat,
                    "origin_lon": slon,
                    "dest_lat": dlat,
                    "dest_lon": dlon,
                    "straight_line_km": round(straight, 3),
                    "road_distance_km": round(road, 3),
                    "osrm_duration_mins": round(dur, 2),
                    "circuity_ratio": round(max(1.0, road / straight), 3),
                    "extra_detour_km": round(max(0.0, road - straight), 3),
                }
            )

    df = pd.DataFrame(records)
    csv_path = settings.processed_dir / "day1_circuity_comparison.csv"
    df.to_csv(csv_path, index=False)

    # 1. Static publication chart: Straight-line vs Real Road Distance + Circuity Histogram
    fig, axes = plt.subplots(1, 2, figsize=(13, 5.2), dpi=140)
    ax1, ax2 = axes
    sc = ax1.scatter(
        df["straight_line_km"],
        df["road_distance_km"],
        c=df["circuity_ratio"],
        cmap="magma_r",
        alpha=0.45,
        s=14,
        vmin=1.0,
        vmax=2.2,
    )
    max_val = float(df["road_distance_km"].quantile(0.99))
    ax1.plot([0, max_val], [0, max_val], "--", color="#2b8cbe", lw=1.6, label="1:1 Straight-Line")
    mean_circ = float(df["circuity_ratio"].mean())
    median_circ = float(df["circuity_ratio"].median())
    p90_circ = float(df["circuity_ratio"].quantile(0.90))
    ax1.plot(
        [0, max_val],
        [0, max_val * mean_circ],
        "-",
        color="#e34a33",
        lw=1.8,
        label=f"Mean Road Fit ({mean_circ:.2f}x)",
    )
    ax1.set_xlim(0, df["straight_line_km"].max() * 1.03)
    ax1.set_ylim(0, max_val * 1.05)
    ax1.set_xlabel("Straight-Line Haversine Distance (km)")
    ax1.set_ylabel("Actual OSRM Road Distance (km)")
    ax1.set_title("Lahore Straight-Line vs. Real Road Distance")
    ax1.legend(loc="upper left")
    ax1.grid(alpha=0.25)
    plt.colorbar(sc, ax=ax1, label="Circuity Ratio (Road / Straight)")

    clipped_circ = df["circuity_ratio"].clip(upper=2.8)
    ax2.hist(clipped_circ, bins=40, color="#3182bd", edgecolor="white", alpha=0.88)
    ax2.axvline(median_circ, color="#de2d26", linestyle="--", lw=1.8, label=f"Median: {median_circ:.2f}x")
    ax2.axvline(p90_circ, color="#756bb1", linestyle=":", lw=1.8, label=f"P90: {p90_circ:.2f}x")
    ax2.set_xlabel("Circuity Ratio (Road km / Straight-Line km)")
    ax2.set_ylabel("OD Pair Count")
    ax2.set_title("Distribution of Route Detour (Circuity) in Lahore")
    ax2.legend()
    ax2.grid(alpha=0.25)

    plt.tight_layout()
    fig_path = settings.figures_day1_dir / "01_straight_vs_road_distance.png"
    fig.savefig(fig_path)
    plt.close(fig)

    # 2. Interactive Folium Detour Showcase Map
    m = folium.Map(
        location=[settings.lahore_center_lat, settings.lahore_center_lon],
        zoom_start=12,
        tiles="CartoDB positron",
    )
    colors = ["#e41a1c", "#377eb8", "#4daf4a", "#984ea3", "#ff7f00"]

    for idx, corridor in enumerate(SHOWCASE_CORRIDORS):
        res = osrm.route(
            corridor["origin"][0],
            corridor["origin"][1],
            corridor["dest"][0],
            corridor["dest"][1],
            include_geometry=True,
        )
        color = colors[idx % len(colors)]
        fg = folium.FeatureGroup(name=corridor["name"], show=True)

        # Straight-line dashed reference
        folium.PolyLine(
            locations=[res.origin, res.destination],
            color="#555555",
            weight=2.5,
            dash_array="7, 7",
            tooltip=f"{corridor['name']} — Straight-Line: {res.straight_line_km:.2f} km",
        ).add_to(fg)

        # Real OSRM road trajectory
        folium.PolyLine(
            locations=res.geometry_latlon,
            color=color,
            weight=4.5,
            opacity=0.88,
            tooltip=(
                f"<b>{corridor['name']}</b><br>"
                f"Road: {res.road_distance_km:.2f} km vs Straight: {res.straight_line_km:.2f} km<br>"
                f"Circuity: <b>{res.circuity_ratio:.2f}x</b> | Base Drive: {res.duration_mins:.1f} min"
            ),
        ).add_to(fg)

        folium.CircleMarker(
            location=res.origin,
            radius=6,
            color=color,
            fill=True,
            fill_opacity=1.0,
            popup=f"Origin: {corridor['name']}",
        ).add_to(fg)
        folium.CircleMarker(
            location=res.destination,
            radius=6,
            color="#111111",
            fill=True,
            fill_opacity=1.0,
            popup=f"Dropoff: {corridor['name']}",
        ).add_to(fg)
        fg.add_to(m)

    folium.LayerControl(collapsed=False).add_to(m)
    map_path = settings.maps_day1_dir / "00_circuity_detours.html"
    m.save(str(map_path))

    return df, fig_path, map_path

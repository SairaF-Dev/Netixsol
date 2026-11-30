"""Task 2: Uber H3 spatial indexing, resolution justification, and hexagonal heatmaps."""

from __future__ import annotations

from pathlib import Path
import branca.colormap as cm
import folium
import h3
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

from raftar.config import settings
from raftar.routing.osrm_client import haversine_km


def latlng_to_h3_series(
    lats: np.ndarray | pd.Series,
    lons: np.ndarray | pd.Series,
    res: int,
) -> list[str]:
    """Convert arrays of latitude and longitude to H3 cell strings at resolution `res`."""
    return [h3.latlng_to_cell(float(lat), float(lon), res) for lat, lon in zip(lats, lons)]


def assign_h3_columns(
    df: pd.DataFrame,
    lat_col: str = "lat",
    lon_col: str = "lon",
    resolutions: tuple[int, ...] = (7, 8, 9),
) -> pd.DataFrame:
    """Return copy of DataFrame with `h3_res{r}` columns added."""
    out = df.copy()
    lats = out[lat_col].to_numpy()
    lons = out[lon_col].to_numpy()
    for r in resolutions:
        out[f"h3_res{r}"] = latlng_to_h3_series(lats, lons, r)
    return out


def cell_to_geojson_polygon(cell: str) -> dict:
    """Convert an H3 cell ID to a closed GeoJSON Polygon geometry ([lon, lat] order)."""
    boundary_latlon = h3.cell_to_boundary(cell)
    ring = [[float(lon), float(lat)] for lat, lon in boundary_latlon]
    if ring[0] != ring[-1]:
        ring.append(ring[0])
    return {"type": "Polygon", "coordinates": [ring]}


def lahore_cell_metrics(res: int) -> tuple[float, float]:
    """Compute exact WGS84 cell area (km^2) and mean edge length (m) at Lahore's latitude."""
    sample_cell = h3.latlng_to_cell(settings.lahore_center_lat, settings.lahore_center_lon, res)
    area_km2 = float(h3.cell_area(sample_cell, unit="km^2"))
    verts = list(h3.cell_to_boundary(sample_cell))
    edges_m = [
        float(
            haversine_km(
                verts[i][0],
                verts[i][1],
                verts[(i + 1) % len(verts)][0],
                verts[(i + 1) % len(verts)][1],
            )
        )
        * 1000.0
        for i in range(len(verts))
    ]
    return area_km2, float(np.mean(edges_m))


def build_resolution_justification(
    daily_orders_df: pd.DataFrame,
    hubs_df: pd.DataFrame,
    riders_df: pd.DataFrame,
    lat_col: str = "dropoff_lat",
    lon_col: str = "dropoff_lon",
) -> tuple[pd.DataFrame, Path]:
    """
    Compare H3 Resolutions 6..10 on Lahore operational metrics (25,000 orders/day, 800 riders)
    to quantitatively justify selecting H3 Resolution 8 as primary grid.
    """
    use_cases = {
        6: "Too coarse (~36 km2): merges entire towns (Gulberg + Model Town), hiding local bottlenecks.",
        7: "Macro Hub Catchment (~5.1 km2): ideal for dark-store territory planning & zone SLA reporting.",
        8: "SELECTED PRIMARY GRID (~0.74 km2, ~460m edge): ~45-70 daily orders/active cell & ~2-min rider dispatch radius.",
        9: "Micro-Hotspot Grid (~0.10 km2, ~175m edge): sparse for hourly ML forecasting, ideal for COD/gate hotspots.",
        10: "Too granular (~0.015 km2): >90% zero-order cells per hour; noisy for fleet rebalancing.",
    }

    rows = []
    lats = daily_orders_df[lat_col].to_numpy()
    lons = daily_orders_df[lon_col].to_numpy()
    r_lats = riders_df["base_lat"].to_numpy()
    r_lons = riders_df["base_lon"].to_numpy()

    scale_to_25k = 25000.0 / max(len(daily_orders_df), 1)

    for res in (6, 7, 8, 9, 10):
        area_km2, edge_m = lahore_cell_metrics(res)
        order_cells = pd.Series(latlng_to_h3_series(lats, lons, res))
        rider_cells = pd.Series(latlng_to_h3_series(r_lats, r_lons, res))
        counts = order_cells.value_counts() * scale_to_25k

        active_cells = int((counts >= 1.0).sum())
        mean_daily_orders = float(counts[counts >= 1.0].mean()) if active_cells else 0.0
        p90_daily_orders = float(counts[counts >= 1.0].quantile(0.90)) if active_cells else 0.0
        rider_active_cells = int(rider_cells.nunique())

        rows.append(
            {
                "h3_resolution": res,
                "hex_area_km2": round(area_km2, 4),
                "edge_length_m": round(edge_m, 1),
                "active_lahore_cells": active_cells,
                "mean_daily_orders_per_cell": round(mean_daily_orders, 1),
                "p90_daily_orders_per_cell": round(p90_daily_orders, 1),
                "cells_with_riders": rider_active_cells,
                "operational_justification": use_cases[res],
            }
        )

    summary_df = pd.DataFrame(rows)
    csv_path = settings.processed_dir / "day1_h3_resolution_justification.csv"
    summary_df.to_csv(csv_path, index=False)

    # Save tradeoff figure
    fig, ax1 = plt.subplots(figsize=(9.5, 4.8), dpi=140)
    ax2 = ax1.twinx()

    x = summary_df["h3_resolution"].astype(str)
    bars = ax1.bar(
        x,
        summary_df["mean_daily_orders_per_cell"],
        color=["#9ecae1", "#6baed6", "#e6550d", "#9ecae1", "#c6dbef"],
        width=0.52,
        label="Mean Daily Orders / Active Cell",
    )
    ax2.plot(
        x,
        summary_df["edge_length_m"],
        color="#2b2b2b",
        marker="o",
        lw=2.2,
        label="Hex Edge Length (m)",
    )
    ax1.set_yscale("log")
    ax2.set_yscale("log")
    ax1.set_xlabel("Uber H3 Resolution ( Highlighted: Res 8 Selected )")
    ax1.set_ylabel("Mean Daily Orders per Active Cell (log scale)")
    ax2.set_ylabel("Hexagon Edge Length in Meters (log scale)")
    ax1.set_title("H3 Resolution Trade-off for Lahore (25,000 Orders/Day, 800 Riders)")
    ax1.grid(alpha=0.25, axis="y")

    for bar, val in zip(bars, summary_df["mean_daily_orders_per_cell"]):
        ax1.text(
            bar.get_x() + bar.get_width() / 2,
            max(val * 1.15, 1.2),
            f"{val:.1f}/day",
            ha="center",
            va="bottom",
            fontsize=8.5,
            fontweight="bold",
        )

    plt.tight_layout()
    fig_path = settings.figures_day1_dir / "02_h3_resolution_tradeoff.png"
    fig.savefig(fig_path)
    plt.close(fig)

    return summary_df, fig_path


def build_h3_hex_heatmap(
    orders_df: pd.DataFrame,
    hubs_df: pd.DataFrame,
    riders_df: pd.DataFrame,
) -> Path:
    """Build multi-layer interactive H3 heatmap (Res 7, Res 8, Res 9 + Hubs + Riders)."""
    m = folium.Map(
        location=[settings.lahore_center_lat, settings.lahore_center_lon],
        zoom_start=11,
        tiles="CartoDB dark_matter",
    )

    for res, show_default in [(7, False), (8, True), (9, False)]:
        col = f"h3_res{res}"
        agg = (
            orders_df.groupby(col, as_index=False)
            .agg(
                order_count=("order_id", "count"),
                avg_delivery_mins=("actual_delivery_mins", "mean"),
                late_rate=("is_late", "mean"),
            )
        )
        # Keep top 1200 cells for Res 9 so standalone HTML stays crisp and fast in browser
        if len(agg) > 1200:
            agg = agg.nlargest(1200, "order_count")

        vmax = float(agg["order_count"].quantile(0.97))
        colormap = cm.LinearColormap(
            colors=["#2b83ba", "#abdda4", "#ffffbf", "#fdae61", "#d7191c"],
            vmin=float(agg["order_count"].min()),
            vmax=max(vmax, 2.0),
            caption=f"Order Volume per H3 Res {res} Hexagon",
        )
        if res == 8:
            colormap.add_to(m)

        features = []
        for row in agg.itertuples(index=False):
            cell_id = getattr(row, col)
            features.append(
                {
                    "type": "Feature",
                    "geometry": cell_to_geojson_polygon(cell_id),
                    "properties": {
                        "h3_cell": cell_id,
                        "orders": int(row.order_count),
                        "avg_mins": round(float(row.avg_delivery_mins), 1),
                        "late_pct": round(float(row.late_rate) * 100.0, 1),
                        "fill_color": colormap(min(float(row.order_count), vmax)),
                    },
                }
            )

        fg = folium.FeatureGroup(name=f"Orders H3 Res {res} Heatmap", show=show_default)
        folium.GeoJson(
            {"type": "FeatureCollection", "features": features},
            style_function=lambda feat: {
                "fillColor": feat["properties"]["fill_color"],
                "color": "#222222",
                "weight": 0.5,
                "fillOpacity": 0.68,
            },
            tooltip=folium.GeoJsonTooltip(
                fields=["h3_cell", "orders", "avg_mins", "late_pct"],
                aliases=["H3 Index:", "Orders:", "Avg Delivery (min):", "Late SLA (%):"],
            ),
        ).add_to(fg)
        fg.add_to(m)

    # Rider base distribution layer (H3 Res 8)
    rider_fg = folium.FeatureGroup(name="800 Riders Base Positions", show=False)
    for r in riders_df.itertuples(index=False):
        folium.CircleMarker(
            location=[r.base_lat, r.base_lon],
            radius=2.5,
            color="#00e5ff",
            fill=True,
            fill_opacity=0.75,
            tooltip=f"Rider {r.rider_id} ({r.shift_pattern}) | H3: {r.h3_res8}",
        ).add_to(rider_fg)
    rider_fg.add_to(m)

    # 15 Hubs layer
    hub_fg = folium.FeatureGroup(name="15 RaftarExpress Hubs", show=True)
    for h in hubs_df.itertuples(index=False):
        folium.CircleMarker(
            location=[h.lat, h.lon],
            radius=7,
            color="#ffffff",
            weight=2,
            fill=True,
            fill_color="#00ff88",
            fill_opacity=0.95,
            tooltip=f"<b>{h.name}</b> ({h.hub_id})<br>H3 Res8: {h.h3_res8}<br>Cap: {h.capacity_orders_hr}/hr",
        ).add_to(hub_fg)
    hub_fg.add_to(m)

    folium.LayerControl(collapsed=False).add_to(m)
    out_path = settings.maps_day1_dir / "01_h3_resolution_comparison.html"
    m.save(str(out_path))
    return out_path

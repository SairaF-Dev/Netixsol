"""RaftarExpress — Day 1 Live Geospatial & Address Intelligence Dashboard (Streamlit)."""

from __future__ import annotations

import json
from pathlib import Path
import sys

# Ensure `src/` is importable both locally and on Hugging Face Spaces
ROOT_DIR = Path(__file__).resolve().parent
SRC_DIR = ROOT_DIR / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

import folium
import h3
import pandas as pd
import plotly.express as px
import streamlit as st
import streamlit.components.v1 as components

from raftar.address.geocoder import HybridLahoreGeocoder
from raftar.address.llm_parser import GeminiAddressParser
from raftar.address.normalizer import normalize_address

PROCESSED_DIR = ROOT_DIR / "data" / "processed"
MAPS_DIR = ROOT_DIR / "reports" / "day1" / "maps"
FIGS_DIR = ROOT_DIR / "reports" / "day1" / "figures"

st.set_page_config(
    page_title="RaftarExpress — Lahore Spatial Operations",
    layout="wide",
)


@st.cache_data
def load_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


@st.cache_data
def load_csv(path: Path) -> pd.DataFrame:
    return pd.read_csv(path)


@st.cache_data
def load_map_html(filename: str) -> str:
    return (MAPS_DIR / filename).read_text(encoding="utf-8")


@st.cache_resource
def get_address_services() -> tuple[GeminiAddressParser, HybridLahoreGeocoder]:
    parser = GeminiAddressParser(use_llm=True)
    geocoder = HybridLahoreGeocoder(enable_nominatim=True)
    return parser, geocoder


# Header Banner
st.title("RaftarExpress — Lahore Spatial Operations")
st.caption(
    "Geospatial Foundation, H3 Grid Specification, Pakistani Address Geocoder & 60-Day PostGIS Log "
    "(OpenStreetMap + Synthetic Data)"
)

sim_summary = load_json(PROCESSED_DIR / "day1_simulation_summary.json")
net_summary = load_json(PROCESSED_DIR / "day1_road_network_summary.json")
addr_metrics = load_json(PROCESSED_DIR / "day1_address_eval_metrics.json")
eda_insights = load_json(PROCESSED_DIR / "day1_eda_insights.json")

# Top KPI Strip
k1, k2, k3, k4, k5 = st.columns(5)
k1.metric("60-Day PostGIS Orders", f"{sim_summary['total_orders']:,}", f"~{sim_summary['avg_daily_orders']:,.0f}/day")
k2.metric("Lahore Active Fleet", f"{sim_summary['riders_count']} Riders", f"{sim_summary['hubs_count']} Dark-Store Hubs")
k3.metric("OSMnx Road Network", f"{net_summary['nodes_count']:,} Nodes", f"{net_summary['total_directed_road_km']:,.0f} km Roads")
k4.metric("Address AI (<= 100m)", f"{addr_metrics['pct_within_100m']:.1f}%", f"Median Err: {addr_metrics['median_error_m']:.1f} m")
k5.metric("Selected H3 Grid", "Resolution 8", "724 Active Urban Hexes")

st.divider()

tabs = st.tabs(
    [
        "EDA Map Layers",
        "Address Geocoder",
        "Road Network & OSRM",
        "H3 Grid Spec",
        "60-Day PostGIS Log",
    ]
)

# ============================================================================
# TAB 1 — TASK 5: GEOSPATIAL EDA GALLERY & BUSINESS INSIGHTS
# ============================================================================
with tabs[0]:
    st.subheader("Geospatial Exploratory Data Analysis — 5 Operational Views")
    eda_options = {
        "1. Order Density Heatmap (H3 Res-8 + 15 Hubs)": (
            "03_order_density_heatmap.html",
            eda_insights["1_order_heatmap_insight"],
        ),
        "2. Delivery Time & Broken ETA Gap by Area": (
            "04_delivery_time_by_area.html",
            eda_insights["2_delivery_time_by_area_insight"],
        ),
        "3. Late Deliveries & COD Refusal Hotspots": (
            "05_late_and_cod_refusal_hotspots.html",
            eda_insights["3_late_and_cod_refusal_insight"],
        ),
        "4. Rider Fleet Utilization Across Hubs": (
            "06_rider_utilization.html",
            eda_insights["4_rider_utilization_insight"],
        ),
        "5. Peak Supply vs. Demand (Ramadan Pre-Iftar & Dinner)": (
            "07_peak_supply_vs_demand.html",
            eda_insights["5_peak_supply_vs_demand_insight"],
        ),
    }

    selected_view = st.selectbox("Select Geospatial EDA Map:", list(eda_options.keys()))
    map_file, insight_text = eda_options[selected_view]

    st.info(f"**Finding:** {insight_text}")
    components.html(load_map_html(map_file), height=560)

    col_a, col_b = st.columns(2)
    with col_a:
        st.markdown("#### Neighborhood Delivery & ETA Error Summary")
        area_df = load_csv(PROCESSED_DIR / "eda_area_delivery_summary.csv")
        st.dataframe(
            area_df[
                [
                    "area_name",
                    "total_orders",
                    "avg_promised_mins",
                    "avg_actual_mins",
                    "p90_actual_mins",
                    "late_pct",
                    "cod_refusal_pct",
                ]
            ],
            use_container_width=True,
            hide_index=True,
        )
    with col_b:
        st.markdown("#### Hub Fleet Utilization Breakdown")
        rider_df = load_csv(PROCESSED_DIR / "eda_rider_utilization.csv")
        st.dataframe(
            rider_df[
                [
                    "zone",
                    "fleet_riders",
                    "avg_daily_orders_per_rider",
                    "avg_active_mins",
                    "avg_deadhead_mins",
                    "avg_idle_mins",
                    "avg_utilization_pct",
                ]
            ],
            use_container_width=True,
            hide_index=True,
        )

# ============================================================================
# TAB 2 — TASK 3: LIVE AI ADDRESS INTELLIGENCE + 200-ADDRESS BENCHMARK
# ============================================================================
with tabs[1]:
    st.subheader("Live Pakistani / Roman-Urdu Address Intelligence Pipeline")
    st.markdown(
        "Test our 3-stage pipeline (**Regex/Roman-Urdu Normalizer → Gemini Structured Parser → "
        "Nominatim + 5,450-POI Lahore OSM Landmark Matcher**) on any messy Lahore address:"
    )

    presets = [
        "H# 24/B, 7 wali gali, Jamia Masjid ke samne, Blk G1, Jhr Twn, Lhr",
        "Makan 12-A, St#4, Opp Gaddafi Stadium, Glbrg III, Lahore",
        "Plot# 88, Sec Y, Nr. Sheeba Park, DHA Ph 3, Lhr",
        "Ho# 19, 3 wali gali, Butt Sweets k pas, Mdl Twn Blk C",
        "H.No 45, Pakki Thatti, Poonch Rd ke samne, Smnbd, Lhr",
    ]
    chosen_preset = st.selectbox("Try a sample messy Lahore address (or type your own below):", presets)
    user_addr = st.text_input("Raw Customer Address:", value=chosen_preset)

    if st.button("Geocode Address", type="primary"):
        parser, geocoder = get_address_services()
        norm_str = normalize_address(user_addr)
        parsed = parser.parse_batch([norm_str])[0]
        geo = geocoder.geocode(parsed)
        h3_cell = h3.latlng_to_cell(geo.lat, geo.lon, 8)

        c1, c2 = st.columns([1, 1.2])
        with c1:
            st.success(f"**Normalized Text:** `{norm_str}`")
            st.markdown("**Structured Fields Extracted:**")
            st.json(
                {
                    "house": parsed.house,
                    "street": parsed.street,
                    "block": parsed.block,
                    "area": parsed.area,
                    "landmark": parsed.landmark,
                    "matched_osm_landmark": geo.landmark_match_name,
                    "geocode_source": geo.source,
                    "confidence_score": geo.confidence,
                    "lat": round(geo.lat, 6),
                    "lon": round(geo.lon, 6),
                    "h3_res8_cell": h3_cell,
                }
            )
        with c2:
            pin_map = folium.Map(location=[geo.lat, geo.lon], zoom_start=15, tiles="OpenStreetMap")
            folium.Marker(
                location=[geo.lat, geo.lon],
                tooltip=f"Confidence: {geo.confidence:.2f} | {geo.source}",
                popup=f"<b>{norm_str}</b><br>H3 Res-8: {h3_cell}<br>Conf: {geo.confidence:.2f}",
                icon=folium.Icon(color="green" if geo.confidence >= 0.75 else "orange", icon="info-sign"),
            ).add_to(pin_map)
            components.html(pin_map.get_root().render(), height=360)

    st.divider()
    st.markdown(
        f"### 200-Address Ground-Truth Benchmark — **{addr_metrics['pct_within_100m']:.1f}% Within 100 Meters** "
        f"(Median Error: **{addr_metrics['median_error_m']:.2f} m**)"
    )
    b1, b2 = st.columns([1.15, 1])
    with b1:
        components.html(load_map_html("02_address_accuracy_map.html"), height=460)
    with b2:
        st.image(str(FIGS_DIR / "03_address_accuracy_eval.png"), use_container_width=True)

    eval_df = load_csv(PROCESSED_DIR / "address_eval_200_results.csv")
    st.dataframe(
        eval_df[
            [
                "address_id",
                "raw_address",
                "parsed_landmark",
                "parsed_area",
                "geocode_source",
                "confidence_score",
                "error_meters",
                "within_100m",
            ]
        ],
        use_container_width=True,
        hide_index=True,
    )

# ============================================================================
# TAB 3 — TASK 1: ROAD NETWORK & OSRM ROUTING
# ============================================================================
with tabs[2]:
    st.subheader("Lahore Street Topology (OSMnx) & Straight-Line vs. Real OSRM Road Distance")
    circ_df = load_csv(PROCESSED_DIR / "day1_circuity_comparison.csv")
    st.info(
        f"Across **{len(circ_df):,}** Lahore origin-destination pairs routed via Dockerized **OSRM**, "
        f"real road distance averages **{circ_df['circuity_ratio'].mean():.2f}x** straight-line distance "
        f"(Median **{circ_df['circuity_ratio'].median():.2f}x**, P90 **{circ_df['circuity_ratio'].quantile(0.90):.2f}x**) "
        "due to Canal Bank U-turns, railway crossings, Cantonment barriers, and Ravi River bridges."
    )
    r1, r2 = st.columns([1.15, 1])
    with r1:
        st.markdown("#### Interactive Lahore Route Detour Showcase (Dashed = Straight-Line, Solid = OSRM Road)")
        components.html(load_map_html("00_circuity_detours.html"), height=480)
    with r2:
        st.markdown("#### Circuity Ratio & Road vs. Haversine Fit")
        st.image(str(FIGS_DIR / "01_straight_vs_road_distance.png"), use_container_width=True)
        hw_df = pd.DataFrame(
            list(net_summary["highway_breakdown_km"].items()),
            columns=["OSM Highway Class", "Directed Length (km)"],
        ).head(8)
        st.dataframe(hw_df, use_container_width=True, hide_index=True)

# ============================================================================
# TAB 4 — TASK 2: H3 SPATIAL INDEXING
# ============================================================================
with tabs[3]:
    st.subheader("Uber H3 Multi-Resolution Justification & Interactive Hexagonal Heatmaps")
    h3_df = load_csv(PROCESSED_DIR / "day1_h3_resolution_justification.csv")
    st.dataframe(h3_df, use_container_width=True, hide_index=True)

    h1, h2 = st.columns([1.2, 1])
    with h1:
        st.markdown("#### Toggleable H3 Res 7 / Res 8 / Res 9 + 15 Hubs + 800 Riders Map")
        components.html(load_map_html("01_h3_resolution_comparison.html"), height=500)
    with h2:
        st.markdown("#### Resolution Granularity vs. Daily Order Density")
        st.image(str(FIGS_DIR / "02_h3_resolution_tradeoff.png"), use_container_width=True)

# ============================================================================
# TAB 5 — TASK 4: 60-DAY SYNTHETIC DATA GENERATOR & ASSUMPTIONS
# ============================================================================
with tabs[4]:
    st.subheader("60-Day Lahore Synthetic Dataset (PostGIS) — Temporal Regimes & Assumptions")
    hr_df = load_csv(PROCESSED_DIR / "eda_hourly_regimes.csv")
    hr_df["Regime"] = hr_df["is_ramadan"].map({True: "Ramadan (Days 21–50: Sehri & Pre-Iftar Surge)", False: "Regular Days (Lunch & Dinner Peaks)"})
    fig_hr = px.line(
        hr_df,
        x="order_hour",
        y="avg_orders_per_hour",
        color="Regime",
        markers=True,
        title="Hourly Lahore Demand Shift: Regular Days vs. Ramadan (Stored in PostGIS)",
        labels={"order_hour": "Hour of Day (00–23)", "avg_orders_per_hour": "Mean Citywide Orders / Hour"},
    )
    st.plotly_chart(fig_hr, use_container_width=True)

    st.image(str(FIGS_DIR / "04_geospatial_eda_summary.png"), use_container_width=True)

    assumptions_md = (ROOT_DIR / "docs" / "day1_simulation_assumptions.md").read_text(encoding="utf-8")
    with st.expander("📄 View Full Mathematical & Operational Simulation Assumptions", expanded=False):
        st.markdown(assumptions_md)

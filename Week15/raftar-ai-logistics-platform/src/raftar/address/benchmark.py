"""Build Lahore OpenStreetMap Landmark Gazetteer & 200 Ground-Truth Messy Addresses."""

from __future__ import annotations

import re
from pathlib import Path
import numpy as np
import pandas as pd

from raftar.config import settings
from raftar.routing.osrm_client import haversine_km


# Known Lahore residential/commercial zones with canonical centers (for assigning OSM POIs to areas)
LAHORE_AREAS = [
    ("Johar Town", 31.4697, 74.2728, ["Block A", "Block B", "Block E", "Block F1", "Block G1", "Block H", "Block J2", "Block R1"]),
    ("Gulberg III", 31.5102, 74.3441, ["Block B2", "Block C1", "Block D1", "Block E1", "Block L", "Block M", "Ghalib Market"]),
    ("Gulberg II", 31.5245, 74.3492, ["Block A", "Block F", "Block K", "Main Market"]),
    ("DHA Phase 5", 31.4622, 74.4085, ["Sector A", "Sector B", "Sector C", "Sector G", "Sector J", "Sector M"]),
    ("DHA Phase 3", 31.4742, 74.3765, ["Sector W", "Sector X", "Sector Y", "Sector Z", "Sector XX"]),
    ("DHA Phase 1", 31.4805, 74.3910, ["Sector A", "Sector E", "Sector H", "Sector J", "Sector P"]),
    ("Model Town", 31.4839, 74.3257, ["Block A", "Block B", "Block C", "Block D", "Block G", "Block K", "Block M", "Block Q"]),
    ("Garden Town", 31.5028, 74.3220, ["abubakar Block", "ahmed Block", "ali Block", "babur Block", "shershah Block", "tipu Block"]),
    ("Faisal Town", 31.4775, 74.3045, ["Block A", "Block B", "Block C", "Block D"]),
    ("Allama Iqbal Town", 31.5124, 74.2845, ["huma Block", "kashmir Block", "nargis Block", "pak Block", "rachna Block", "sikandar Block"]),
    ("Wapda Town", 31.4348, 74.2644, ["Block D2", "Block E1", "Block F1", "Block G2", "Block H1", "Block K1"]),
    ("Township", 31.4508, 74.3095, ["Sector A1", "Sector A2", "Sector B1", "Sector C1", "Sector C2"]),
    ("Shadman", 31.5410, 74.3315, ["Shadman 1", "Shadman 2", "Colony Block A"]),
    ("Samanabad", 31.5355, 74.2980, ["Block A", "Block N", "Pakki Thatti", "Poonch Road"]),
    ("Gulshan-e-Ravi", 31.5522, 74.2795, ["Block A", "Block B", "Block C", "Block F", "Block G"]),
    ("Cantt", 31.5398, 74.3872, ["Cavalry Ground", "Sarwar Road", "Tufail Road", "RA Bazar"]),
    ("Mughalpura", 31.5695, 74.3665, ["Shalimar Link", "Lal Pul", "Gunj Bazar"]),
    ("Anarkali", 31.5686, 74.3105, ["New Anarkali", "Old Anarkali", "Urdu Bazar"]),
]

AREA_TYPOS = {
    "Johar Town": ["Jhr Twn", "Johar Twn", "Johar Town", "M.A Johar Town"],
    "Gulberg III": ["Glbrg III", "Gulberg 3", "Gulberg III", "Glbrg 3"],
    "Gulberg II": ["Glbrg II", "Gulberg 2", "Gulberg II"],
    "DHA Phase 5": ["DHA Ph 5", "DHA Ph.5", "DHA Phase 5"],
    "DHA Phase 3": ["DHA Ph 3", "DHA Phase 3", "DHA Ph#3"],
    "DHA Phase 1": ["DHA Ph 1", "DHA Phase 1"],
    "Model Town": ["Mdl Twn", "Model Twn", "Model Town"],
    "Garden Town": ["Grdn Twn", "Garden Twn", "Garden Town"],
    "Faisal Town": ["Fsl Twn", "Faisal Twn", "Faisal Town"],
    "Allama Iqbal Town": ["AIT", "Iqbal Twn", "Allama Iqbal Town"],
    "Wapda Town": ["Wapda Twn", "Wpda Town", "Wapda Town"],
    "Township": ["Twnshp", "Town ship", "Township"],
    "Shadman": ["Shdmn", "Shadman"],
    "Samanabad": ["Smnbd", "Samnabad", "Samanabad"],
    "Gulshan-e-Ravi": ["G.Ravi", "Gulshan Ravi", "Gulshan-e-Ravi"],
    "Cantt": ["Cantt.", "Lhr Cantt", "Cantt"],
    "Mughalpura": ["Mghlpura", "Mughalpura"],
    "Anarkali": ["Anarkali", "Anarkali Bazar"],
}


def _nearest_lahore_area(lat: float, lon: float) -> tuple[str, list[str], float]:
    area_lats = np.array([a[1] for a in LAHORE_AREAS])
    area_lons = np.array([a[2] for a in LAHORE_AREAS])
    dists = haversine_km(lat, lon, area_lats, area_lons)
    idx = int(np.argmin(dists))
    return LAHORE_AREAS[idx][0], LAHORE_AREAS[idx][3], float(dists[idx])


def build_or_load_osm_gazetteer(force: bool = False) -> pd.DataFrame:
    """
    Extract real named OpenStreetMap POIs, landmarks, parks, mosques, clinics, schools,
    and markets directly from the local `lahore.osm.pbf` extract (or OSMnx fallback).
    """
    gaz_path = settings.processed_dir / "lahore_osm_gazetteer.csv"
    if gaz_path.exists() and not force:
        return pd.read_csv(gaz_path)

    import geopandas as gpd
    import osmnx as ox

    lahore_pbf = settings.osrm_dir / "lahore.osm.pbf"
    frames: list[gpd.GeoDataFrame] = []

    if lahore_pbf.exists():
        print(f"[Gazetteer] Extracting named Lahore POIs & polygons directly from {lahore_pbf.name}...", flush=True)
        for layer_name in ("points", "multipolygons"):
            try:
                layer_gdf = gpd.read_file(lahore_pbf, layer=layer_name)
                layer_gdf = layer_gdf[layer_gdf["name"].notna()].copy()
                frames.append(layer_gdf)
            except Exception as exc:
                print(f"  [Gazetteer warn] layer {layer_name}: {exc}", flush=True)

    if frames:
        gdf = pd.concat(frames, ignore_index=True)
        gdf = gpd.GeoDataFrame(gdf, geometry="geometry", crs="EPSG:4326")
    else:
        ox.settings.use_cache = True
        ox.settings.cache_folder = str(settings.project_root / "osmnx_cache")
        bbox = (settings.core_west, settings.core_south, settings.core_east, settings.core_north)
        tags = {"amenity": True, "shop": True, "leisure": ["park"], "place": ["suburb", "neighbourhood"]}
        gdf = ox.features_from_bbox(bbox=bbox, tags=tags)
        gdf = gdf[gdf["name"].notna()].copy()

    centroids = gdf.geometry.representative_point()
    gdf["lat"] = centroids.y
    gdf["lon"] = centroids.x

    # Filter to urban Lahore core bounds
    gdf = gdf[
        gdf["lat"].between(settings.core_south, settings.core_north)
        & gdf["lon"].between(settings.core_west, settings.core_east)
    ].copy()

    tag_re = re.compile(r'"(amenity|shop|leisure|tourism|building|office)"=>"([^"]+)"')
    records = []
    seen = set()

    for row in gdf.itertuples():
        name = str(row.name).strip()
        if len(name) < 4 or not any(ch.isascii() and ch.isalpha() for ch in name):
            continue

        # Determine category from GDAL OSM columns or `other_tags` HSTORE string
        cat = None
        place_val = getattr(row, "place", None)
        amenity_val = getattr(row, "amenity", None)
        shop_val = getattr(row, "shop", None)
        leisure_val = getattr(row, "leisure", None)
        other_tags = str(getattr(row, "other_tags", "") or "")

        if isinstance(amenity_val, str) and amenity_val:
            cat = amenity_val
        elif isinstance(shop_val, str) and shop_val:
            cat = shop_val
        elif isinstance(leisure_val, str) and leisure_val:
            cat = leisure_val
        elif isinstance(place_val, str) and place_val:
            cat = place_val
        else:
            m = tag_re.search(other_tags)
            if m:
                cat = m.group(2)

        if not cat or cat in ("yes", "residential", "house", "apartments"):
            continue

        lat = float(row.lat)
        lon = float(row.lon)
        key = (name.lower(), round(lat, 3), round(lon, 3))
        if key in seen:
            continue
        seen.add(key)

        area_name, _, dist_km = _nearest_lahore_area(lat, lon)
        if dist_km > 6.5:
            continue

        records.append(
            {
                "name": name,
                "category": cat,
                "area": area_name,
                "lat": round(lat, 6),
                "lon": round(lon, 6),
            }
        )

    gaz_df = pd.DataFrame(records)
    gaz_df.to_csv(gaz_path, index=False)
    print(f"[Gazetteer] Saved {len(gaz_df):,} real Lahore OSM landmarks -> {gaz_path}", flush=True)
    return gaz_df


def generate_200_labeled_addresses(
    n_samples: int = 200,
    seed: int = 1501,
    force: bool = False,
) -> pd.DataFrame:
    """
    Create 200 ground-truth labeled Lahore addresses anchored to real OpenStreetMap landmarks
    with realistic house/street micro-offsets (15m - 60m) and authentic Pakistani address noise.
    Strictly OSM + synthetic house numbers (zero real customer PII).
    """
    out_path = settings.processed_dir / "labeled_addresses_200.csv"
    if out_path.exists() and not force:
        return pd.read_csv(out_path)

    gaz_df = build_or_load_osm_gazetteer()
    # Filter to concrete point landmarks (mosques, schools, parks, banks, clinics, restaurants, shops)
    poi_df = gaz_df[~gaz_df["category"].isin(["suburb", "neighbourhood", "quarter"])].copy()

    rng = np.random.default_rng(seed)
    sampled = poi_df.sample(n=n_samples, replace=False, random_state=seed).reset_index(drop=True)

    house_prefixes = ["H#", "House ", "H.No ", "Ho# ", "Makan ", "Plot# "]
    street_styles = [
        lambda s: f"St# {s}",
        lambda s: f"Gali {s}",
        lambda s: f"St.{s}",
        lambda s: f"{s} wali gali",
        lambda s: f"Lane {s}",
    ]
    landmark_cues = [
        lambda lm: f"Nr. {lm}",
        lambda lm: f"Opp {lm}",
        lambda lm: f"{lm} ke samne",
        lambda lm: f"{lm} k pas",
        lambda lm: f"backside of {lm}",
        lambda lm: f"near {lm}",
    ]

    rows = []
    for idx, poi in sampled.iterrows():
        area = str(poi["area"])
        area_blocks = next((a[3] for a in LAHORE_AREAS if a[0] == area), ["Block A"])
        block_raw = str(rng.choice(area_blocks)).title()

        house_num = f"{int(rng.integers(1, 260))}{rng.choice(['', '-A', '-B', '/1', '-C'])}"
        street_num = str(int(rng.integers(1, 32)))
        landmark_name = str(poi["name"])

        # True house coordinate sits 15m - 58m away from the adjacent OSM landmark
        dist_m = float(rng.uniform(15.0, 58.0))
        bearing = float(rng.uniform(0.0, 2.0 * np.pi))
        dlat = (dist_m * np.cos(bearing)) / 111_320.0
        dlon = (dist_m * np.sin(bearing)) / (111_320.0 * np.cos(np.radians(float(poi["lat"]))))
        true_lat = round(float(poi["lat"]) + dlat, 6)
        true_lon = round(float(poi["lon"]) + dlon, 6)

        h_str = f"{rng.choice(house_prefixes)}{house_num}"
        s_str = street_styles[int(rng.integers(0, len(street_styles)))](street_num)
        lm_str = landmark_cues[int(rng.integers(0, len(landmark_cues)))](landmark_name)
        area_noisy = str(rng.choice(AREA_TYPOS.get(area, [area])))
        blk_noisy = block_raw.replace("Block ", str(rng.choice(["Blk ", "Block ", "Blk#"])))
        blk_noisy = blk_noisy.replace("Sector ", str(rng.choice(["Sec ", "Sector "])))

        # Vary component order like real Pakistani e-commerce / food delivery customers
        order_variant = int(rng.integers(0, 3))
        if order_variant == 0:
            raw_addr = f"{h_str}, {s_str}, {blk_noisy}, {lm_str}, {area_noisy}, Lhr"
        elif order_variant == 1:
            raw_addr = f"{lm_str}, {h_str} {s_str}, {blk_noisy} {area_noisy}"
        else:
            raw_addr = f"{h_str}; {blk_noisy}, {s_str} ({lm_str}) {area_noisy} Lahore"

        rows.append(
            {
                "address_id": idx + 1,
                "raw_address": raw_addr,
                "true_house": house_num,
                "true_street": f"Street {street_num}",
                "true_block": block_raw,
                "true_area": area,
                "true_landmark": landmark_name,
                "landmark_lat": float(poi["lat"]),
                "landmark_lon": float(poi["lon"]),
                "true_lat": true_lat,
                "true_lon": true_lon,
            }
        )

    df = pd.DataFrame(rows)
    df.to_csv(out_path, index=False)
    print(f"[Benchmark] Generated {len(df)} labeled Lahore addresses -> {out_path}")
    return df

"""Download Pakistan OSM extract, clip Greater Lahore, and compile OSRM MLD graph."""

from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path
import requests
from tqdm import tqdm

PROJECT_ROOT = Path(__file__).resolve().parents[1]
RAW_DIR = PROJECT_ROOT / "data" / "raw"
OSRM_DIR = PROJECT_ROOT / "data" / "osrm"

GEOFABRIK_PAKISTAN_URL = "https://download.geofabrik.de/asia/pakistan-latest.osm.pbf"
LAHORE_BBOX = "74.10,31.28,74.58,31.70"


def run_cmd(cmd: list[str], desc: str) -> None:
    """Run a subprocess command and raise on failure."""
    print(f"\n[OSRM Prep] {desc}...")
    print("  $", " ".join(cmd))
    subprocess.run(cmd, check=True)


def download_pakistan_pbf(target_path: Path) -> None:
    """Stream-download Geofabrik Pakistan PBF if not already cached."""
    if target_path.exists() and target_path.stat().st_size > 50_000_000:
        print(f"[OSRM Prep] Using cached {target_path} ({target_path.stat().st_size / 1e6:.1f} MB)")
        return

    target_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = target_path.with_suffix(".pbf.part")
    print(f"[OSRM Prep] Downloading {GEOFABRIK_PAKISTAN_URL} -> {target_path}")
    with requests.get(GEOFABRIK_PAKISTAN_URL, stream=True, timeout=120) as resp:
        resp.raise_for_status()
        total = int(resp.headers.get("content-length", 0))
        with open(tmp_path, "wb") as f, tqdm(
            total=total, unit="B", unit_scale=True, desc="pakistan-latest.osm.pbf"
        ) as pbar:
            for chunk in resp.iter_content(chunk_size=1024 * 1024):
                if chunk:
                    f.write(chunk)
                    pbar.update(len(chunk))
    tmp_path.replace(target_path)


def clip_lahore_bbox(pak_pbf: Path, lahore_pbf: Path, force: bool = False) -> None:
    """Clip Pakistan PBF to Greater Lahore bounding box via Debian osmium-tool container."""
    if lahore_pbf.exists() and lahore_pbf.stat().st_size > 1_000_000 and not force:
        print(f"[OSRM Prep] Using cached Lahore clip {lahore_pbf} ({lahore_pbf.stat().st_size / 1e6:.1f} MB)")
        return

    OSRM_DIR.mkdir(parents=True, exist_ok=True)
    data_mount = f"{(PROJECT_ROOT / 'data').as_posix()}:/data"
    cmd = [
        "docker",
        "run",
        "--rm",
        "-v",
        data_mount,
        "debian:bookworm-slim",
        "sh",
        "-c",
        f"apt-get update -qq && apt-get install -y -qq osmium-tool >/dev/null && "
        f"osmium extract -b {LAHORE_BBOX} /data/raw/pakistan-latest.osm.pbf "
        f"-o /data/osrm/lahore.osm.pbf --overwrite",
    ]
    run_cmd(cmd, "Clipping Greater Lahore bounding box with osmium-tool")


def compile_osrm_graph(force: bool = False) -> None:
    """Run osrm-extract, osrm-partition, and osrm-customize on lahore.osm.pbf."""
    mldgr_file = OSRM_DIR / "lahore.osrm.mldgr"
    cells_file = OSRM_DIR / "lahore.osrm.cells"
    if mldgr_file.exists() and cells_file.exists() and not force:
        print("[OSRM Prep] Compiled OSRM MLD graph already exists. Skipping build.")
        return

    osrm_mount = f"{OSRM_DIR.as_posix()}:/data"
    image = "ghcr.io/project-osrm/osrm-backend:latest"

    run_cmd(
        ["docker", "run", "--rm", "-t", "-v", osrm_mount, image, "osrm-extract", "-p", "/opt/car.lua", "/data/lahore.osm.pbf"],
        "Running osrm-extract (car/motorbike road network)",
    )
    run_cmd(
        ["docker", "run", "--rm", "-t", "-v", osrm_mount, image, "osrm-partition", "/data/lahore.osrm"],
        "Running osrm-partition (Multi-Level Dijkstra)",
    )
    run_cmd(
        ["docker", "run", "--rm", "-t", "-v", osrm_mount, image, "osrm-customize", "/data/lahore.osrm"],
        "Running osrm-customize",
    )


def main() -> int:
    parser = argparse.ArgumentParser(description="Prepare Lahore OSRM routing graph.")
    parser.add_argument("--force", action="store_true", help="Force re-clip and re-compile")
    args = parser.parse_args()

    pak_pbf = RAW_DIR / "pakistan-latest.osm.pbf"
    lahore_pbf = OSRM_DIR / "lahore.osm.pbf"

    download_pakistan_pbf(pak_pbf)
    clip_lahore_bbox(pak_pbf, lahore_pbf, force=args.force)
    compile_osrm_graph(force=args.force)
    print("\n[OSRM Prep] Done! Start OSRM with: docker compose up -d osrm")
    return 0


if __name__ == "__main__":
    sys.exit(main())

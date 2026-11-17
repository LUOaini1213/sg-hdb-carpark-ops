"""Download the reference datasets into the raw cache (outside the repository).

  hdb_carpark_information   data.gov.sg d_23f946fa557947f93a8043bbef41dd09 (HDB, CSV)
  planning_area_mp2019      data.gov.sg d_4765db0e87b9c86336792efe8a1f7a66 (URA, GeoJSON)
  public_holidays_2026      data.gov.sg d_149b61ad0a22f61c09dc80f2df5bbec8 (MOM, CSV)
  lta_ev_charging_points    LTA DataMall static dataset (ZIP with a CSV)

Each download is recorded in <raw>/reference/manifest.json with URL, access time, size,
SHA-256 and, for data.gov.sg, the dataset's own lastUpdatedAt. ``scripts/build_reference.py``
turns these into the small tables committed under data/reference/.

Usage: python scripts/fetch_public_data.py [--raw-dir DIR] [--only NAME ...]
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path

USER_AGENT = "sg-hdb-carpark-ops/0.1 (portfolio desk study)"
DGS_META = "https://api-production.data.gov.sg/v2/public/api/datasets/{id}/metadata"
DGS_INIT = "https://api-open.data.gov.sg/v1/public/api/datasets/{id}/initiate-download"
DGS_POLL = "https://api-open.data.gov.sg/v1/public/api/datasets/{id}/poll-download"

DATASETS = {
    "hdb_carpark_information": {"kind": "datagovsg", "id": "d_23f946fa557947f93a8043bbef41dd09", "file": "hdb_carpark_information.csv"},
    "planning_area_mp2019": {"kind": "datagovsg", "id": "d_4765db0e87b9c86336792efe8a1f7a66", "file": "planning_area_mp2019.geojson"},
    "public_holidays_2026": {"kind": "datagovsg", "id": "d_149b61ad0a22f61c09dc80f2df5bbec8", "file": "public_holidays_2026.csv"},
    "lta_ev_charging_points": {"kind": "url", "file": "EVChargingPoints.zip",
                               "url": "https://datamall.lta.gov.sg/content/dam/datamall/datasets/Facts_Figures/Electric-Vehicle-Charging-Network/EVChargingPoints.zip"},
}


def default_raw_dir() -> Path:
    return Path(os.environ.get("HDBCP_RAW_DIR", Path.home() / ".cache" / "sg-hdb-carpark-ops"))


def get(url: str, timeout: float = 120.0, attempts: int = 6) -> bytes:
    """GET with back-off on HTTP 429/5xx (data.gov.sg rate-limits its download API)."""
    for attempt in range(1, attempts + 1):
        req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.read()
        except urllib.error.HTTPError as e:
            if e.code != 429 and e.code < 500 or attempt == attempts:
                raise
            wait = 20.0 * attempt
            print(f"  HTTP {e.code}; retrying in {wait:.0f}s", flush=True)
            time.sleep(wait)
    raise RuntimeError("unreachable")


def datagovsg_url(dataset_id: str) -> str:
    data = json.loads(get(DGS_INIT.format(id=dataset_id)))["data"]
    if data.get("url"):
        return data["url"]
    for _ in range(20):
        time.sleep(3)
        data = json.loads(get(DGS_POLL.format(id=dataset_id)))["data"]
        if data.get("status") == "DOWNLOAD_SUCCESS" and data.get("url"):
            return data["url"]
    raise RuntimeError(f"{dataset_id}: download not ready after polling")


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--raw-dir", type=Path, default=default_raw_dir())
    ap.add_argument("--only", nargs="*", default=None)
    args = ap.parse_args(argv)
    out_dir = args.raw_dir / "reference"
    out_dir.mkdir(parents=True, exist_ok=True)
    manifest_path = out_dir / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8")) if manifest_path.exists() else {}

    for name, spec in DATASETS.items():
        if args.only and name not in args.only:
            continue
        rec: dict = {"kind": spec["kind"]}
        if spec["kind"] == "datagovsg":
            meta = json.loads(get(DGS_META.format(id=spec["id"])))["data"]
            rec.update({"dataset_id": spec["id"], "dataset_name": meta.get("name"),
                        "managed_by": meta.get("managedBy"), "dataset_last_updated": meta.get("lastUpdatedAt"),
                        "page": f"https://data.gov.sg/datasets/{spec['id']}/view"})
            url = datagovsg_url(spec["id"])
            rec["download_api"] = DGS_INIT.format(id=spec["id"])
        else:
            url = spec["url"]
            rec["url"] = url
        body = get(url)
        target = out_dir / name / spec["file"]
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(body)
        rec.update({"file": f"{name}/{spec['file']}", "bytes": len(body), "sha256": hashlib.sha256(body).hexdigest(),
                    "accessed": datetime.now().astimezone().isoformat(timespec="seconds")})
        manifest[name] = rec
        manifest_path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
        print(f"{name}: {len(body):,} bytes -> {target}")
        time.sleep(10)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

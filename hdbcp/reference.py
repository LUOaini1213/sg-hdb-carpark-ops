"""Build the committed reference tables from the raw downloads (see scripts/fetch_public_data.py).

data/reference/carparks.csv          HDB Carpark Information + WGS84 coordinates + planning area
                                     + public EV charging points near each car park
data/reference/public_holidays_2026.csv
results/reference.json               counts and checks on the reference data
"""
from __future__ import annotations

import csv
import io
import json
import zipfile
from pathlib import Path

import numpy as np
import pandas as pd

from . import config, geo, svy21

MASTER_COLUMNS = ["car_park_no", "address", "x_coord", "y_coord", "car_park_type", "type_of_parking_system",
                  "short_term_parking", "free_parking", "night_parking", "car_park_decks", "gantry_height",
                  "car_park_basement"]


def read_master(path: Path) -> pd.DataFrame:
    df = pd.read_csv(path, dtype=str, keep_default_na=False, encoding="utf-8-sig")
    missing = [c for c in MASTER_COLUMNS if c not in df.columns]
    if missing:
        raise ValueError(f"master list is missing columns {missing}")
    df = df[MASTER_COLUMNS].rename(columns={"car_park_no": "carpark"})
    df["carpark"] = df["carpark"].str.strip()
    return df


def add_coordinates(df: pd.DataFrame) -> pd.DataFrame:
    """x_coord is the SVY21 easting and y_coord the northing."""
    out = df.copy()
    ll = [svy21.to_latlon(float(y), float(x)) for x, y in zip(out["x_coord"], out["y_coord"])]
    out["lat"] = [round(a, 6) for a, _ in ll]
    out["lon"] = [round(b, 6) for _, b in ll]
    return out


def add_planning_area(df: pd.DataFrame, geojson: dict) -> pd.DataFrame:
    out = df.copy()
    feats = geojson["features"]
    out["planning_area"] = geo.assign_areas(out["lon"], out["lat"], feats, "PLN_AREA_N")
    region = {f["properties"]["PLN_AREA_N"]: f["properties"]["REGION_N"] for f in feats}
    out["region"] = out["planning_area"].map(region)
    return out


def read_ev(zip_path: Path) -> tuple[pd.DataFrame, dict]:
    """LTA public EV charging points: one row per charging point (evCpId)."""
    z = zipfile.ZipFile(zip_path)
    name = next(i.filename for i in z.infolist() if i.filename.lower().endswith(".csv"))
    text = z.read(name).decode("utf-8-sig", errors="replace")
    rows = list(csv.DictReader(io.StringIO(text)))
    header = list(rows[0].keys()) if rows else []
    df = pd.DataFrame({
        "cp_id": [r["evCpId"] for r in rows],
        "charger": [r["EV Charger Registration Code"] for r in rows],
        "operator": [r["operator"] for r in rows],
        "kw": pd.to_numeric([r["charging Speed"] for r in rows], errors="coerce"),
        "postal": [r["PostalCode"] for r in rows],
        "block": [r["Block/House No"].strip().upper() for r in rows],
        "street": [r["Street Name"].strip().upper() for r in rows],
        "building": [r["Building Name"].strip().upper() for r in rows],
        "lat": pd.to_numeric([r["latitude"] for r in rows], errors="coerce"),
        "lon": pd.to_numeric([r["longitude"] for r in rows], errors="coerce"),
    })
    quirks = {"file": name, "header": header,
              "postal_codes_not_6_digits": int(sum(1 for p in df["postal"] if not (len(p) == 6 and p.isdigit())))}
    return df, quirks


def ev_near(master: pd.DataFrame, ev: pd.DataFrame, radii: list[int]) -> pd.DataFrame:
    out = master.copy()
    for r in radii:
        out[f"ev_points_{r}m"] = geo.count_within(out["lat"], out["lon"], ev["lat"], ev["lon"], r).astype(int)
    out["ev_nearest_m"] = np.round(geo.nearest_m(out["lat"], out["lon"], ev["lat"], ev["lon"]), 1)
    return out


def address_key(block: str, street: str) -> str:
    return f"BLK {block.strip().upper()} {street.strip().upper()}"


def ev_address_check(master: pd.DataFrame, ev: pd.DataFrame, radius_m: float) -> dict:
    """Charging points listed in a 'MULTI STOREY CAR PARK' whose block and street spell an HDB
    car park address exactly: how far are they from that car park's mapped point?"""
    addr = dict(zip(master["address"].str.upper().str.strip(), master.index))
    mscp = ev[ev["building"] == "MULTI STOREY CAR PARK"]
    keys = [address_key(b, s) for b, s in zip(mscp["block"], mscp["street"])]
    idx = [addr.get(k) for k in keys]
    hit = [(i, j) for i, j in zip(mscp.index, idx) if j is not None]
    if not hit:
        return {"mscp_points": int(len(mscp)), "address_matched": 0}
    ev_i, m_i = zip(*hit)
    d = geo.haversine_m(ev.loc[list(ev_i), "lat"].to_numpy(), ev.loc[list(ev_i), "lon"].to_numpy(),
                        master.loc[list(m_i), "lat"].to_numpy(), master.loc[list(m_i), "lon"].to_numpy())
    return {"mscp_points": int(len(mscp)), "address_matched": int(len(hit)),
            "matched_carparks": int(len(set(m_i))),
            "distance_p50_m": float(np.median(d)), "distance_p90_m": float(np.percentile(d, 90)),
            "share_within_radius": float(np.mean(d <= radius_m)), "radius_m": radius_m}


def simplify(points: list, tol: float) -> list:
    """Douglas-Peucker: drop vertices closer than ``tol`` to the line joining their neighbours."""
    if len(points) < 3:
        return list(points)
    keep = [False] * len(points)
    keep[0] = keep[-1] = True
    stack = [(0, len(points) - 1)]
    while stack:
        a, b = stack.pop()
        (x1, y1), (x2, y2) = points[a][:2], points[b][:2]
        dx, dy = x2 - x1, y2 - y1
        norm = (dx * dx + dy * dy) ** 0.5
        best, idx = -1.0, None
        for i in range(a + 1, b):
            px, py = points[i][:2]
            d = abs(dy * (px - x1) - dx * (py - y1)) / norm if norm else ((px - x1) ** 2 + (py - y1) ** 2) ** 0.5
            if d > best:
                best, idx = d, i
        if idx is not None and best > tol:
            keep[idx] = True
            stack += [(a, idx), (idx, b)]
    return [p for p, k in zip(points, keep) if k]


def outlines(geojson: dict, tol: float) -> dict:
    """Simplified outer rings of each planning area, rounded to 5 decimals (about 1 m)."""
    out: dict[str, list] = {}
    for f in geojson["features"]:
        g = f["geometry"]
        polys = [g["coordinates"]] if g["type"] == "Polygon" else g["coordinates"]
        rings = []
        for poly in polys:
            ring = simplify([(p[0], p[1]) for p in poly[0]], tol)
            if len(ring) >= 4:
                rings.append([[round(x, 5), round(y, 5)] for x, y in ring])
        out[f["properties"]["PLN_AREA_N"]] = rings
    return out


def read_holidays(path: Path) -> pd.DataFrame:
    df = pd.read_csv(path, dtype=str, encoding="utf-8-sig")
    df["holiday"] = df["holiday"].str.replace("’", "'", regex=False)
    return df[["date", "day", "holiday"]]


def build(raw: Path | None = None) -> dict:
    raw = raw or config.raw_dir()
    ref = raw / "reference"
    manifest = json.loads((ref / "manifest.json").read_text(encoding="utf-8"))
    cfg = config.analysis()
    radii = sorted({cfg["screening"]["ev_radius_m"], *cfg["screening"]["ev_radius_sensitivity_m"]})

    master = read_master(ref / manifest["hdb_carpark_information"]["file"])
    master = add_coordinates(master)
    gj = json.loads((ref / manifest["planning_area_mp2019"]["file"]).read_text(encoding="utf-8"))
    master = add_planning_area(master, gj)
    ev, quirks = read_ev(ref / manifest["lta_ev_charging_points"]["file"])
    master = ev_near(master, ev, radii)
    check = ev_address_check(master, ev, cfg["screening"]["ev_radius_m"])
    hol = read_holidays(ref / manifest["public_holidays_2026"]["file"])

    config.REFERENCE.mkdir(parents=True, exist_ok=True)
    keep = ["carpark", "address", "x_coord", "y_coord", "lat", "lon", "planning_area", "region", "car_park_type",
            "type_of_parking_system", "short_term_parking", "free_parking", "night_parking", "car_park_decks",
            "gantry_height", "car_park_basement"] + [f"ev_points_{r}m" for r in radii] + ["ev_nearest_m"]
    master[keep].to_csv(config.REFERENCE / "carparks.csv", index=False, lineterminator="\n")
    hol.to_csv(config.REFERENCE / "public_holidays_2026.csv", index=False, lineterminator="\n")
    (config.REFERENCE / "planning_area_outlines.json").write_text(
        json.dumps(outlines(gj, 0.0006), separators=(",", ":")) + "\n", encoding="utf-8", newline="\n")

    near_any = geo.count_within(ev["lat"], ev["lon"], master["lat"], master["lon"], cfg["screening"]["ev_radius_m"]) > 0
    summary = {
        "master": {
            "carparks": int(len(master)),
            "by_type": master["car_park_type"].value_counts().to_dict(),
            "by_system": master["type_of_parking_system"].value_counts().to_dict(),
            "night_parking_yes": int((master["night_parking"] == "YES").sum()),
            "planning_areas_with_carparks": int(master["planning_area"].nunique()),
            "unassigned_to_planning_area": int(master["planning_area"].isna().sum()),
            "dataset_last_updated": manifest["hdb_carpark_information"]["dataset_last_updated"][:10],
        },
        "ev": {
            "charging_points": int(len(ev)), "chargers": int(ev["charger"].nunique()),
            "operators": int(ev["operator"].nunique()),
            "points_in_mscp_building": int((ev["building"] == "MULTI STOREY CAR PARK").sum()),
            "points_within_radius_of_an_hdb_carpark": int(near_any.sum()),
            "carparks_with_points_within_radius": int((master[f"ev_points_{cfg['screening']['ev_radius_m']}m"] > 0).sum()),
            "radius_m": cfg["screening"]["ev_radius_m"],
            "address_check": check,
            "quirks": quirks,
        },
        "holidays_in_window": [r for r in hol.to_dict("records")
                               if cfg["window"]["start"][:10] <= r["date"] <= cfg["window"]["end"][:10]],
        "accessed": {k: v["accessed"][:10] for k, v in manifest.items()},
    }
    config.RESULTS.mkdir(parents=True, exist_ok=True)
    (config.RESULTS / "reference.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8", newline="\n")
    return summary

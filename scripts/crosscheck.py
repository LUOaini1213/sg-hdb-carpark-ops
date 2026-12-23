"""Recompute a few headline numbers a second way, with plain pandas and none of hdbcp's functions.

Needs the parsed raw cache written by ``python -m hdbcp.pipeline``. Writes results/crosscheck.json
with each number as the pipeline reported it, as recomputed here, and the difference. The
recomputation takes the list of healthy car parks from the pipeline's output, so it does not test the
health classes themselves. It uses simpler filters on purpose (for example, it keeps every reading of a healthy
car park instead of the pipeline's exact validity mask), so small differences are expected where
noted; a large one means one of the two is wrong.

Usage: python scripts/crosscheck.py
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from hdbcp import config  # noqa: E402  (paths and settings only)


def main() -> int:
    caches = sorted(config.raw_dir().glob("parsed_*.pkl"))
    if not caches:
        print("no parsed cache; run python -m hdbcp.pipeline first")
        return 2
    df, _meta = pd.read_pickle(caches[-1])
    R = {n: json.loads((config.RESULTS / f"{n}.json").read_text(encoding="utf-8"))
         for n in ("data_quality", "utilisation", "forecast")}
    rules = config.rules()
    n_snap = R["data_quality"]["window"]["snapshots_expected"]
    c = df[df["lot_type"] == "C"].copy()
    c["carpark"] = c["carpark"].astype(str)

    # 1. count never changed in the whole window, update time advancing, big enough for the rule
    g = c.groupby("carpark")
    never = ((g["avail"].nunique() == 1) & (g["update_ts"].nunique() > 1)
             & (g["total"].max() >= rules["flatline_min_total_lots"]) & (g["slot"].nunique() == n_snap))

    # 2. lot-weighted occupancy on weekday nights and middays, healthy and often-stale feeds only
    h = pd.read_csv(config.DERIVED / "carpark_feed_health.csv", dtype={"carpark": str})
    keep = set(h.loc[h["health"].isin(["healthy", "often_stale"]), "carpark"])
    x = c[c["carpark"].isin(keep)].copy()
    lag = (x["api_ts"] - x["update_ts"]).dt.total_seconds() / 60
    med = x.groupby("carpark")["total"].transform("median")
    r = rules["capacity_outlier_ratio"]
    x = x[(x["total"] > 0) & (x["avail"] >= 0) & (x["avail"] <= x["total"]) & (lag <= rules["stale_after_min"])
          & (x["total"] >= (1 - r) * med) & (x["total"] <= (1 + r) * med)]
    hol = set(pd.read_csv(config.REFERENCE / "public_holidays_2026.csv")["date"])
    weekday = (x["slot"].dt.day_of_week < 5) & ~x["slot"].dt.strftime("%Y-%m-%d").isin(hol)
    hour = x["slot"].dt.hour

    def occ(mask):
        y = x[mask]
        return float((y["total"] - y["avail"]).sum() / y["total"].sum())

    # 3. "no change" error one hour ahead in the test week
    grid = pd.date_range(R["data_quality"]["window"]["start"], R["data_quality"]["window"]["end"],
                         freq=f"{R['data_quality']['window']['step_min']}min")
    p = x.pivot_table(index="slot", columns="carpark", values="avail", aggfunc="first").reindex(grid)
    steps = R["forecast"]["horizon_min"] // R["data_quality"]["window"]["step_min"]
    test = p.index >= pd.Timestamp(R["forecast"]["split"])
    err = (p.shift(-steps)[test] - p[test]).abs().stack()

    checks = [
        {"name": "car parks frozen for the whole window", "pipeline": R["data_quality"]["flatline"]["carparks_frozen_whole_window"],
         "independent": int(never.sum()), "note": "same definition"},
        {"name": "weekday night occupancy", "pipeline": R["utilisation"]["overall"]["weekday_night"],
         "independent": occ(weekday & (hour < 6)), "note": "same filters, written again"},
        {"name": "weekday midday occupancy", "pipeline": R["utilisation"]["overall"]["weekday_midday"],
         "independent": occ(weekday & (hour >= 12) & (hour < 14)), "note": "same filters, written again"},
        {"name": "persistence MAE, test week", "pipeline": R["forecast"]["metrics"]["persistence"]["mae"],
         "independent": float(err.mean()),
         "note": "all healthy car parks and every pair with both readings; the pipeline also requires the seasonal baseline"},
    ]
    for ch in checks:
        ch["abs_diff"] = abs(float(ch["pipeline"]) - float(ch["independent"]))
    out = {"checks": checks, "persistence_pairs_independent": int(err.size)}
    (config.RESULTS / "crosscheck.json").write_text(json.dumps(out, indent=2) + "\n", encoding="utf-8", newline="\n")
    for ch in checks:
        print(f"{ch['name']}: pipeline {ch['pipeline']:.4f} independent {ch['independent']:.4f}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

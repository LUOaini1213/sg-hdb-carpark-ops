"""Data-quality checks an operations-technology team would run on the availability feed.

Every rule takes its threshold from the data contract (contracts/carpark_availability.yaml),
so the monitoring code and the contract cannot drift apart silently. Checks:

record level   nonpositive_total, negative_available, available_exceeds_total, unparseable,
               stale (update older than the threshold), dead (older than a day),
               future_timestamp (update stamped after the snapshot beyond clock-skew tolerance)
series level   flat-line episodes: lots_available unchanged for at least N hours, split by
               whether update_datetime kept advancing (count frozen) or not (feed dead)
set level      duplicate entries, car parks in the master list missing from the feed, feed car
               parks missing from the master list, intermittent presence, capacity changes
"""
from __future__ import annotations

import numpy as np
import pandas as pd

RECORD_RULES = ["unparseable", "nonpositive_total", "negative_available", "available_exceeds_total",
                "stale", "dead", "future_timestamp"]
INVALID_FOR_ANALYSIS = ["unparseable", "nonpositive_total", "negative_available", "available_exceeds_total", "stale"]


def add_lag(df: pd.DataFrame) -> pd.DataFrame:
    """Minutes between the snapshot timestamp and the car park's own update time."""
    out = df.copy()
    out["lag_min"] = (out["api_ts"] - out["update_ts"]).dt.total_seconds() / 60.0
    return out


def record_flags(df: pd.DataFrame, rules: dict) -> pd.DataFrame:
    """Boolean flag per record and rule. ``df`` must have ``lag_min`` (see add_lag)."""
    lag = df["lag_min"]
    f = pd.DataFrame(index=df.index)
    f["unparseable"] = df["total"].isna() | df["avail"].isna() | df["update_ts"].isna()
    f["nonpositive_total"] = df["total"] <= 0
    f["negative_available"] = df["avail"] < 0
    f["available_exceeds_total"] = df["avail"] > df["total"]
    f["stale"] = lag > rules["stale_after_min"]
    f["dead"] = lag > rules["dead_after_hours"] * 60.0
    f["future_timestamp"] = lag < -rules["clock_skew_tolerance_min"]
    return f


def duplicate_mask(df: pd.DataFrame) -> pd.Series:
    """Every row whose (slot, carpark, lot_type) appears more than once in the same snapshot."""
    return df.duplicated(["slot", "carpark", "lot_type"], keep=False)


def _run_ids(df: pd.DataFrame, rules: dict) -> tuple[pd.DataFrame, pd.Series]:
    """Sorted observations and a run id per observation.

    A run continues while consecutive observations of the same (carpark, lot_type) carry the
    same lots_available and are at most ``flatline_max_gap_min`` apart; any change of value,
    a longer gap or a new car park/lot type starts a new run.
    """
    d = df.dropna(subset=["avail"]).sort_values(["carpark", "lot_type", "slot"])
    key_change = (d["carpark"] != d["carpark"].shift()) | (d["lot_type"] != d["lot_type"].shift())
    gap = (d["slot"] - d["slot"].shift()).dt.total_seconds() / 60.0 > rules["flatline_max_gap_min"]
    new_run = key_change | gap | (d["avail"] != d["avail"].shift())
    return d, new_run.cumsum()


def flatline_runs(df: pd.DataFrame, rules: dict) -> pd.DataFrame:
    """Every run (see _run_ids) lasting at least ``flatline_min_hours`` from first to last
    observation, in a car park with at least ``flatline_min_total_lots`` lots of that type (a
    two-lot loading bay can sit full for a day), with whether update_datetime advanced during it."""
    cols = ["carpark", "lot_type", "start", "end", "n_obs", "hours", "value", "total", "update_advanced"]
    d, run_id = _run_ids(df, rules)
    if d.empty:
        return pd.DataFrame(columns=cols)
    g = d.groupby(run_id)
    runs = pd.DataFrame({
        "carpark": g["carpark"].first(), "lot_type": g["lot_type"].first(),
        "start": g["slot"].first(), "end": g["slot"].last(), "n_obs": g.size(),
        "value": g["avail"].first(), "total": g["total"].max(),
        "update_advanced": g["update_ts"].nunique() > 1,
    })
    runs["hours"] = (runs["end"] - runs["start"]).dt.total_seconds() / 3600.0
    runs = runs[(runs["hours"] >= rules["flatline_min_hours"]) & (runs["total"] >= rules["flatline_min_total_lots"])]
    return runs[cols].reset_index(drop=True)


def full_or_frozen(runs: pd.DataFrame, window_hours: float) -> list[str]:
    """Car parks whose flat-lines all kept a fresh update time, all sat at zero free lots and none of which
    filled the window: the count moved at other times, so they may have been full rather than faulty."""
    ok = (runs["value"] == 0) & runs["update_advanced"] & (runs["hours"] < window_hours)
    by_cp = ok.groupby(runs["carpark"]).all()
    return sorted(by_cp.index[by_cp])


def flatline_mask(df: pd.DataFrame, rules: dict) -> pd.Series:
    """True for records inside a flat-line run (same definition as flatline_runs)."""
    mask = pd.Series(False, index=df.index)
    d, run_id = _run_ids(df, rules)
    if d.empty:
        return mask
    g = d["slot"].groupby(run_id)
    hours = (g.transform("max") - g.transform("min")).dt.total_seconds() / 3600.0
    total = d["total"].groupby(run_id).transform("max")
    mask.loc[d.index] = ((hours >= rules["flatline_min_hours"]) & (total >= rules["flatline_min_total_lots"])).to_numpy()
    return mask


def capacity_outliers(df: pd.DataFrame, rules: dict) -> pd.Series:
    """Records whose total_lots is more than ``capacity_outlier_ratio`` away from the car park's
    median total for that lot type (e.g. a 465-lot car park briefly reporting 1 lot)."""
    med = df.groupby(["carpark", "lot_type"], observed=True)["total"].transform("median")
    r = rules["capacity_outlier_ratio"]
    return (df["total"] < (1.0 - r) * med) | (df["total"] > (1.0 + r) * med)


def longest_run_hours(df: pd.DataFrame, rules: dict) -> pd.Series:
    """Longest run of unchanged lots_available per (carpark, lot_type), in hours."""
    d, run_id = _run_ids(df, rules)
    g = d.groupby(run_id)
    runs = pd.DataFrame({"carpark": g["carpark"].first(), "lot_type": g["lot_type"].first(),
                         "hours": (g["slot"].last() - g["slot"].first()).dt.total_seconds() / 3600.0})
    return runs.groupby(["carpark", "lot_type"])["hours"].max()


def presence(df: pd.DataFrame, n_snapshots: int, master_ids, lot_type: str = "C") -> dict:
    """Coverage of the master list by the feed, for one lot type."""
    d = df[df["lot_type"] == lot_type]
    share = d.groupby("carpark")["slot"].nunique() / float(n_snapshots)
    master = set(master_ids)
    feed = set(share.index)
    return {
        "share_present": share,
        "master_not_in_feed": sorted(master - feed),
        "feed_not_in_master": sorted(feed - master),
        "in_both": sorted(master & feed),
    }


def intermittent(share_present: pd.Series, threshold: float) -> list[str]:
    """Car parks seen in fewer than ``threshold`` of all snapshots (but seen at least once)."""
    return sorted(share_present[(share_present < threshold) & (share_present > 0)].index)


def capacity_changes(df: pd.DataFrame, lot_type: str = "C") -> pd.DataFrame:
    """Car parks whose reported total_lots took more than one value during the window."""
    d = df[(df["lot_type"] == lot_type) & df["total"].notna()]
    g = d.groupby("carpark")["total"]
    out = pd.DataFrame({"n_distinct": g.nunique(), "min_total": g.min(), "max_total": g.max()})
    return out[out["n_distinct"] > 1].sort_values("n_distinct", ascending=False)


def carpark_health(df: pd.DataFrame, flags: pd.DataFrame, runs: pd.DataFrame, rules: dict,
                   lot_type: str = "C") -> pd.DataFrame:
    """One health class per car park for one lot type, worst first:

    invalid_capacity  total_lots <= 0, or more lots available than exist, in most records
    dead              the car park's update time is over a day old in most records
    frozen_count      at least one flat-line run while update_datetime kept advancing
    flat_dead         at least one flat-line run with update_datetime also frozen
    often_stale       stale in more than ``often_stale_share`` of its records
    healthy           none of the above
    """
    sel = df["lot_type"] == lot_type
    d = df.loc[sel, ["carpark"]].copy()
    fl = flags.loc[sel]
    d["bad_capacity"] = fl["nonpositive_total"] | fl["available_exceeds_total"]
    d["dead"] = fl["dead"]
    d["stale"] = fl["stale"]
    g = d.groupby("carpark")
    h = pd.DataFrame({"n": g.size(), "bad_capacity": g["bad_capacity"].mean(), "dead": g["dead"].mean(),
                      "stale": g["stale"].mean()})
    r = runs[runs["lot_type"] == lot_type]
    frozen = set(r.loc[r["update_advanced"], "carpark"])
    flat_dead = set(r.loc[~r["update_advanced"], "carpark"])
    cls = np.full(len(h), "healthy", dtype=object)
    often = h["stale"] > rules["often_stale_share"]
    cls[often.to_numpy()] = "often_stale"
    cls[h.index.isin(list(flat_dead))] = "flat_dead"
    cls[h.index.isin(list(frozen))] = "frozen_count"
    cls[(h["dead"] > 0.5).to_numpy()] = "dead"
    cls[(h["bad_capacity"] > 0.5).to_numpy()] = "invalid_capacity"
    h["health"] = cls
    return h


def summarise_record_flags(df: pd.DataFrame, flags: pd.DataFrame, n_examples: int = 3) -> dict:
    """Counts, shares and worst examples for each record-level rule."""
    out = {}
    n = len(df)
    for rule in RECORD_RULES:
        m = flags[rule]
        hit = df[m]
        by_cp = hit.groupby(["carpark", "lot_type"]).size().sort_values(ascending=False)
        examples = []
        for (cp, lt), cnt in by_cp.head(n_examples).items():
            row = hit[(hit["carpark"] == cp) & (hit["lot_type"] == lt)].iloc[-1]
            examples.append({"carpark": cp, "lot_type": lt, "records": int(cnt),
                             "total_lots": None if pd.isna(row["total"]) else int(row["total"]),
                             "lots_available": None if pd.isna(row["avail"]) else int(row["avail"]),
                             "update_datetime": None if pd.isna(row["update_ts"]) else row["update_ts"].isoformat(),
                             "snapshot": row["api_ts"].isoformat() if not pd.isna(row["api_ts"]) else None})
        out[rule] = {"records": int(m.sum()), "share_of_records": float(m.mean()) if n else 0.0,
                     "carpark_lot_types": int(len(by_cp)), "carparks": int(hit["carpark"].nunique()),
                     "examples": examples}
    return out

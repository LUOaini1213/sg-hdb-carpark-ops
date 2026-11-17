"""Occupancy profiles and car park classification from cleaned availability records."""
from __future__ import annotations

from datetime import date

import numpy as np
import pandas as pd


def occupancy(total, avail):
    """Share of lots occupied, (total - available) / total; NaN unless 0 <= available <= total > 0."""
    total = np.asarray(total, dtype=float)
    avail = np.asarray(avail, dtype=float)
    ok = (total > 0) & (avail >= 0) & (avail <= total)
    out = np.full(total.shape, np.nan)
    out[ok] = (total[ok] - avail[ok]) / total[ok]
    return out


def slot_of_day(slots: pd.Series, step_min: int = 30) -> pd.Series:
    """0 for 00:00, 1 for 00:30 (at 30-minute steps), ..."""
    return (slots.dt.hour * 60 + slots.dt.minute) // step_min


def daytype(slots: pd.Series, holidays: set[date]) -> pd.Series:
    """'weekend_ph' for Saturdays, Sundays and gazetted public holidays, else 'weekday'."""
    d = slots.dt.date
    weekend = slots.dt.day_of_week >= 5
    ph = d.isin(holidays)
    return pd.Series(np.where(weekend | ph, "weekend_ph", "weekday"), index=slots.index)


def in_hours(slots: pd.Series, start_h: float, end_h: float) -> pd.Series:
    """Slots whose clock time t satisfies start_h <= t < end_h (end may wrap past midnight)."""
    h = slots.dt.hour + slots.dt.minute / 60.0
    if start_h <= end_h:
        return (h >= start_h) & (h < end_h)
    return (h >= start_h) | (h < end_h)


def lot_weighted_profile(df: pd.DataFrame, by: list[str]) -> pd.DataFrame:
    """Occupied share of all lots in each group and slot of day: sum(total - avail) / sum(total)."""
    d = df.assign(occupied=df["total"] - df["avail"])
    g = d.groupby(by + ["daytype", "sod"], observed=True)
    out = g.agg(occupied=("occupied", "sum"), lots=("total", "sum"), carparks=("carpark", "nunique"),
                obs=("carpark", "size")).reset_index()
    out["occupancy"] = out["occupied"] / out["lots"]
    return out


def carpark_metrics(df: pd.DataFrame, cfg: dict, n_snapshots: int) -> pd.DataFrame:
    """Per car park: capacity, occupancy distribution, night and weekday-daytime levels, share of
    near-full observations. ``df`` holds valid car-lot records with ``occ``, ``daytype``, ``slot``."""
    night = in_hours(df["slot"], cfg["night_start_h"], cfg["night_end_h"])
    day = in_hours(df["slot"], cfg["day_start_h"], cfg["day_end_h"]) & (df["daytype"] == "weekday")
    sat = cfg["saturation_occupancy"]
    d = df.assign(night=night, wkday=day, ge_sat=df["occ"] >= sat)
    g = d.groupby("carpark")
    m = pd.DataFrame({
        "n_valid": g.size(),
        "capacity": g["total"].median(),
        "occ_mean": g["occ"].mean(),
        "occ_p50": g["occ"].median(),
        "occ_p95": g["occ"].quantile(0.95),
        "share_ge_saturation": g["ge_sat"].mean(),
        "share_full": g["avail"].apply(lambda s: float((s == 0).mean())),
    })
    m["night_occ"] = d[d["night"]].groupby("carpark")["occ"].median()
    m["weekday_day_occ"] = d[d["wkday"]].groupby("carpark")["occ"].median()
    m["share_valid"] = m["n_valid"] / float(n_snapshots)
    return m


def classify(m: pd.DataFrame, cfg: dict, saturation_share: float | None = None,
             underuse_p95: float | None = None) -> pd.DataFrame:
    """Persistently saturated / under-used flags. Car parks with fewer than ``min_capacity`` car lots
    (mostly loading bays, which fill and empty all at once) are 'small'; car parks with too little
    valid data are 'insufficient'; neither is classified."""
    s_share = cfg["saturated_share_min"] if saturation_share is None else saturation_share
    u_p95 = cfg["underused_p95_max"] if underuse_p95 is None else underuse_p95
    big = m["capacity"] >= cfg["min_capacity"]
    enough = (m["share_valid"] >= cfg["min_valid_share"]) & big
    out = pd.DataFrame(index=m.index)
    out["enough_data"] = enough
    out["saturated"] = enough & (m["share_ge_saturation"] >= s_share)
    out["underused"] = enough & (m["occ_p95"] < u_p95)
    out["status"] = np.where(~big, "small", np.where(~enough, "insufficient", np.where(
        out["saturated"], "saturated", np.where(out["underused"], "underused", "normal"))))
    return out

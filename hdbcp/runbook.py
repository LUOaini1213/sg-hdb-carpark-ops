"""Alert rules from inputs/runbook.yaml, back-tested on the per-snapshot quality series.

An alert fires when its condition holds for ``consecutive`` snapshots in a row; one episode is a
maximal run of breaching snapshots at least that long. The back-test says how often each alert
would have fired over the study window, which is how the thresholds were calibrated (so the
counts describe this window, not a validated false-alarm rate).
"""
from __future__ import annotations

import numpy as np
import pandas as pd


def episodes(breach, consecutive: int) -> list[tuple[int, int]]:
    """(first, last) positions of every run of True at least ``consecutive`` long."""
    b = np.asarray(breach, dtype=bool)
    out, start = [], None
    for i, v in enumerate(np.append(b, False)):
        if v and start is None:
            start = i
        elif not v and start is not None:
            if i - start >= consecutive:
                out.append((start, i - 1))
            start = None
    return out


def condition(snap: pd.DataFrame, alert: dict, n_master_eps: int) -> pd.Series:
    """Boolean breach series for one snapshot-level alert."""
    metric = alert["metric"]
    if metric == "missing_snapshot":
        return snap["carparks_reporting"].isna() | (snap["carparks_reporting"] == 0)
    if metric == "completeness":
        return (snap["eps_master_present"] / n_master_eps) < alert["below"]
    if metric in ("stale_share", "flatline_share"):
        return snap[metric] > alert["above"]
    if metric == "lag_p95_min":
        return snap["lag_p95_min"] > alert["above"]
    raise ValueError(f"unknown metric {metric}")


def backtest(snap: pd.DataFrame, alerts: dict, n_master_eps: int, step_min: int) -> dict:
    out = {}
    for name, a in alerts.items():
        cond = condition(snap, a, n_master_eps).fillna(False)
        eps = episodes(cond, a["consecutive"])
        slots = pd.to_datetime(snap["slot"]).tolist()
        out[name] = {
            "severity": a["severity"], "metric": a["metric"], "consecutive": a["consecutive"],
            "breaching_snapshots": int(cond.sum()), "episodes": len(eps),
            "longest_episode_hours": max(((e - s + 1) * step_min / 60.0 for s, e in eps), default=0.0),
            "first_episodes": [{"start": slots[s].isoformat(), "end": slots[e].isoformat()} for s, e in eps[:3]],
        }
    return out


def ticket_load(health: pd.DataFrame, episodes_df: pd.DataFrame, window_start, window_days: float) -> dict:
    """Car-park tickets: the car parks flagged at any time in the window, those already flat when it
    opened, and how many turned faulty for the first time during it, week by week.

    An episode whose first reading is the window's first snapshot was already running when the
    window opened. A later start in a car park that was flat at the start is a recurrence (the count
    moved briefly, then stuck again); a later start anywhere else is a first-time fault.
    """
    unhealthy = health[health["health"] != "healthy"]
    ep = episodes_df.copy()
    ep["start"] = pd.to_datetime(ep["start"])
    w0 = pd.Timestamp(window_start)
    at_start = ep[ep["start"] == w0]
    later = ep[ep["start"] > w0]
    recurring = later["carpark"].isin(set(at_start["carpark"]))
    first = later[~recurring].sort_values("start").drop_duplicates("carpark")
    weeks = int(round(window_days / 7.0))
    per_week = [int(((first["start"] - w0).dt.days // 7 == k).sum()) for k in range(weeks)]
    return {"flagged_in_window": int(len(unhealthy)),
            "flagged_by_class": unhealthy["health"].value_counts().to_dict(),
            "carparks_flat_at_start": int(at_start["carpark"].nunique()),
            "episodes": int(len(ep)), "episodes_running_at_start": int(len(at_start)),
            "episodes_started_in_window": int(len(later)), "recurrences": int(recurring.sum()),
            "first_time_faulty_carparks": int(len(first)), "first_time_faulty_by_week": per_week,
            "first_time_faulty_per_week_after_first": float(np.mean(per_week[1:])) if weeks > 1 else 0.0}

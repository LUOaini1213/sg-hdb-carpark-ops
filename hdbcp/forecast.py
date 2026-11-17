"""Next-hour availability forecast, validated against naive baselines on a time-ordered split.

Y is a (time x car park) matrix of lots_available on the fixed slot grid, NaN where the record
was missing or failed the data-quality rules. With horizon h steps:

persistence      y(t+h) = y(t)
seasonal naive   y(t+h) = y(t+h-W), W = one week of slots
profile delta    y(t+h) = y(t) + alpha * (P[c, d(t+h), s(t+h)] - P[c, d(t), s(t)])

P is the car park's mean availability by day type and slot of day, computed from the training
slots only; alpha is fitted on training pairs only. Predictions are clipped to [0, capacity].
"""
from __future__ import annotations

import numpy as np
import pandas as pd


def build_matrix(df: pd.DataFrame, slots: pd.DatetimeIndex, carparks: list[str], value: str = "avail") -> np.ndarray:
    """Pivot long records onto the slot grid (missing -> NaN)."""
    piv = df.pivot_table(index="slot", columns="carpark", values=value, aggfunc="first")
    return piv.reindex(index=slots, columns=carparks).to_numpy(dtype=float)


def fit_profile(Y: np.ndarray, day_idx: np.ndarray, sod_idx: np.ndarray, train: np.ndarray,
                n_day: int, n_sod: int, min_obs: int = 1) -> np.ndarray:
    """Mean of Y over training slots for each (day type, slot of day, car park); NaN if < min_obs."""
    C = Y.shape[1]
    P = np.full((n_day, n_sod, C), np.nan)
    for d in range(n_day):
        for s in range(n_sod):
            rows = train & (day_idx == d) & (sod_idx == s)
            if not rows.any():
                continue
            block = Y[rows]
            cnt = np.sum(~np.isnan(block), axis=0)
            tot = np.nansum(block, axis=0)
            with np.errstate(invalid="ignore", divide="ignore"):
                P[d, s] = np.where(cnt >= min_obs, tot / np.maximum(cnt, 1), np.nan)
    return P


def profile_delta(P: np.ndarray, day_idx: np.ndarray, sod_idx: np.ndarray, h: int) -> np.ndarray:
    """D[t] = P(t+h) - P(t) for every origin t that has a target inside the grid (NaN otherwise)."""
    T = len(day_idx)
    C = P.shape[2]
    D = np.full((T, C), np.nan)
    t = np.arange(T - h)
    D[t] = P[day_idx[t + h], sod_idx[t + h]] - P[day_idx[t], sod_idx[t]]
    return D


def origins_within(mask, h: int) -> np.ndarray:
    """Origins t with both t and its target t+h inside ``mask`` (e.g. the training period)."""
    m = np.asarray(mask, dtype=bool)
    out = np.zeros_like(m)
    out[: len(m) - h] = m[: len(m) - h] & m[h:]
    return out


def origins_after(mask, h: int) -> np.ndarray:
    """Origins t outside ``mask`` (the test period) whose target t+h is still on the grid."""
    m = np.asarray(mask, dtype=bool)
    out = ~m
    out[len(m) - h:] = False
    return out


def fit_alpha(Y: np.ndarray, D: np.ndarray, origins: np.ndarray, h: int) -> float:
    """Least-squares slope of the observed change on the profile change, over training origins."""
    t = np.flatnonzero(origins)
    dy = Y[t + h] - Y[t]
    dp = D[t]
    ok = ~np.isnan(dy) & ~np.isnan(dp)
    den = float(np.sum(dp[ok] ** 2))
    return float(np.sum(dy[ok] * dp[ok]) / den) if den > 0 else 0.0


def predictions(Y: np.ndarray, D: np.ndarray, alpha: float, h: int, week: int, cap: np.ndarray) -> dict:
    """Forecast for target t+h issued at every origin t (rows aligned to the origin)."""
    T, C = Y.shape
    pers = np.full((T, C), np.nan)
    seas = np.full((T, C), np.nan)
    prof = np.full((T, C), np.nan)
    t = np.arange(T - h)
    pers[t] = Y[t]
    tw = t[t + h - week >= 0]
    seas[tw] = Y[tw + h - week]
    delta = np.where(np.isnan(D[t]), 0.0, D[t])
    prof[t] = np.clip(Y[t] + alpha * delta, 0.0, cap)
    return {"persistence": pers, "seasonal_naive": seas, "profile_delta": prof}


def targets(Y: np.ndarray, h: int) -> np.ndarray:
    T = Y.shape[0]
    out = np.full_like(Y, np.nan)
    out[: T - h] = Y[h:]
    return out


def evaluate(y: np.ndarray, preds: dict, origins: np.ndarray, cap: np.ndarray) -> tuple[dict, np.ndarray]:
    """Error metrics on the origins where the target and every model's forecast exist."""
    rows = np.flatnonzero(origins)
    ok = ~np.isnan(y[rows])
    for p in preds.values():
        ok &= ~np.isnan(p[rows])
    out = {}
    yy = y[rows][ok]
    capm = np.broadcast_to(cap, y[rows].shape)[ok]
    for name, p in preds.items():
        e = p[rows][ok] - yy
        out[name] = {"mae": float(np.mean(np.abs(e))), "rmse": float(np.sqrt(np.mean(e ** 2))),
                     "bias": float(np.mean(e)), "mae_share_of_capacity": float(np.mean(np.abs(e) / capm)),
                     "within_5_lots": float(np.mean(np.abs(e) <= 5))}
    out["n_pairs"] = int(ok.sum())
    mask = np.zeros_like(y, dtype=bool)
    mask[rows] = ok
    return out, mask


def skill(model_mae: float, baseline_mae: float) -> float:
    """1 - MAE_model / MAE_baseline (positive = better than the baseline)."""
    return 1.0 - model_mae / baseline_mae


def mae_by_group(y: np.ndarray, preds: dict, mask: np.ndarray, group: np.ndarray) -> pd.DataFrame:
    """MAE per model for each value of ``group`` (one label per row of the grid)."""
    rows, cols = np.nonzero(mask)
    g = group[rows]
    data = {"group": g}
    for name, p in preds.items():
        data[name] = np.abs(p[rows, cols] - y[rows, cols])
    df = pd.DataFrame(data)
    out = df.groupby("group").mean()
    out["n_pairs"] = df.groupby("group").size()
    return out

"""Stage 1: raw snapshots -> derived aggregates (data/derived) and results/*.json.

Needs the raw cache (scripts/fetch_availability.py); writes only aggregates into the repository.
Usage: python -m hdbcp.pipeline [--no-cache]
"""
from __future__ import annotations

import gzip
import json
import sys
from datetime import date, datetime

import jsonschema
import numpy as np
import pandas as pd

from . import config, feed, forecast, quality, utilisation

DAYTYPES = ["weekday", "weekend_ph"]


def _r(x, nd: int = 6):
    """Round floats recursively for stable JSON."""
    if isinstance(x, dict):
        return {str(k): _r(v, nd) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [_r(v, nd) for v in x]
    if isinstance(x, (np.integer,)):
        return int(x)
    if isinstance(x, (float, np.floating)):
        return None if not np.isfinite(x) else round(float(x), nd)
    if isinstance(x, (pd.Timestamp, datetime, date)):
        return x.isoformat()
    return x


def sods_between(start_h: float, end_h: float, step: int) -> list[int]:
    """Slot-of-day indices whose start time t satisfies start_h <= t < end_h."""
    return [s for s in range(24 * 60 // step) if start_h <= s * step / 60.0 < end_h]


def sod_label(sod: int, step: int) -> str:
    return f"{sod * step // 60:02d}:{sod * step % 60:02d}"


def frozen_by_area(health: pd.DataFrame, master: pd.DataFrame, min_carparks: int = 20, top: int = 5) -> list[dict]:
    """Planning areas with the highest share of frozen counters (areas with at least ``min_carparks``)."""
    h = health[["health"]].join(master.set_index("carpark")[["planning_area"]], how="inner")
    g = h.groupby("planning_area")["health"]
    t = pd.DataFrame({"carparks": g.size(), "frozen": g.apply(lambda s: int((s == "frozen_count").sum()))})
    t["frozen_share"] = t["frozen"] / t["carparks"]
    t = t[t["carparks"] >= min_carparks].sort_values(["frozen_share", "carparks"], ascending=[False, False]).head(top)
    return [{"planning_area": i, "carparks": int(r.carparks), "frozen": int(r.frozen), "frozen_share": float(r.frozen_share)}
            for i, r in t.iterrows()]


def write_json(name: str, data: dict) -> None:
    config.RESULTS.mkdir(parents=True, exist_ok=True)
    (config.RESULTS / name).write_text(json.dumps(_r(data), indent=2, ensure_ascii=False) + "\n",
                                       encoding="utf-8", newline="\n")


def write_csv(df: pd.DataFrame, name: str, **kw) -> None:
    config.DERIVED.mkdir(parents=True, exist_ok=True)
    df.to_csv(config.DERIVED / name, lineterminator="\n", **kw)


def load(use_cache: bool = True) -> tuple[pd.DataFrame, pd.DataFrame]:
    start, end, step = config.window()
    raw = config.raw_dir()
    cache = raw / f"parsed_{start:%Y%m%d}_{end:%Y%m%d%H%M}_{step}.pkl"
    if use_cache and cache.exists():
        df, meta = pd.read_pickle(cache)
        return df, meta
    df, meta = feed.load_window(raw, start, end, step)
    df["carpark"] = df["carpark"].astype("category")
    df["lot_type"] = df["lot_type"].astype("category")
    if not meta["missing_file"].any():      # never cache a partial download
        pd.to_pickle((df, meta), cache)
    return df, meta


def schema_check(every: int = 47) -> dict:
    """Validate every ``every``-th cached snapshot against the contract's JSON Schema. 47 rather than 48:
    at half-hour steps, 48 would only ever look at midnight."""
    start, end, step = config.window()
    schema = json.loads((config.CONTRACTS / "carpark_availability.schema.json").read_text(encoding="utf-8"))
    validator = jsonschema.Draft202012Validator(schema)
    checked = failed = 0
    messages: list[str] = []
    for t in feed.slots(start, end, step)[::every]:
        p = config.raw_dir() / "availability" / t.strftime("%Y%m%d") / f"{t.strftime('%H%M')}.json.gz"
        if not p.exists():
            continue
        with gzip.open(p, "rb") as fh:
            errs = list(validator.iter_errors(json.loads(fh.read())))
        checked += 1
        if errs:
            failed += 1
            messages.extend(f"{t:%Y-%m-%d %H:%M}: {e.message[:120]}" for e in errs[:2])
    return {"snapshots_checked": checked, "snapshots_failing": failed, "every_nth": every, "messages": messages[:10]}


def run(use_cache: bool = True) -> dict:
    cfg = config.analysis()
    rules = config.rules()
    pub = config.published()
    ucfg = cfg["utilisation"]
    start, end, step = config.window(cfg)
    slots = pd.DatetimeIndex(feed.slots(start, end, step))
    n_snap = len(slots)

    master = pd.read_csv(config.REFERENCE / "carparks.csv", dtype={"carpark": str})
    master_eps = master[master["type_of_parking_system"] == "ELECTRONIC PARKING"]
    holidays = {date.fromisoformat(d) for d in pd.read_csv(config.REFERENCE / "public_holidays_2026.csv")["date"]}

    df, meta = load(use_cache)
    df = df.copy()
    df["carpark"] = df["carpark"].astype(str)
    df["lot_type"] = df["lot_type"].astype(str)
    df = quality.add_lag(df)

    # ------------------------------------------------------------------ data quality
    flags = quality.record_flags(df, rules)
    dup = quality.duplicate_mask(df)
    runs = quality.flatline_runs(df, rules)
    flat = quality.flatline_mask(df, rules)
    longest = quality.longest_run_hours(df, rules)
    pres = quality.presence(df, n_snap, master_eps["carpark"], cfg["lot_type"])
    pres_all_master = quality.presence(df, n_snap, master["carpark"], cfg["lot_type"])
    inter = quality.intermittent(pres["share_present"], rules["intermittent_presence_below"])
    caps = quality.capacity_changes(df, cfg["lot_type"])
    cap_out = quality.capacity_outliers(df, rules)
    health = quality.carpark_health(df, flags, runs, rules, cfg["lot_type"])
    rec_summary = quality.summarise_record_flags(df, flags)

    lt = df["lot_type"] == cfg["lot_type"]
    # flat runs in car parks too small for the rule (reported, not flagged)
    small_rules = dict(rules, flatline_min_total_lots=0)
    small_runs = quality.flatline_runs(df[lt & (df["total"] < rules["flatline_min_total_lots"])], small_rules)
    c_runs = runs[runs["lot_type"] == cfg["lot_type"]]
    n_feed_c = int(df.loc[lt, "carpark"].nunique())
    longest_c = longest.xs(cfg["lot_type"], level="lot_type")
    lag_c = df.loc[lt, "lag_min"]
    coupon_in_feed = sorted(set(df.loc[lt, "carpark"]) & set(master.loc[master["type_of_parking_system"] == "COUPON PARKING", "carpark"]))

    # per-snapshot health series (used for the runbook's alert backtest)
    c = df[lt]
    eps_ids = set(master_eps["carpark"])
    per_slot = pd.DataFrame({
        "carparks_reporting": c.groupby("slot")["carpark"].nunique(),
        "eps_master_present": c[c["carpark"].isin(eps_ids)].groupby("slot")["carpark"].nunique(),
        "stale": flags.loc[lt].groupby(c["slot"])["stale"].sum(),
        "fresh_15min": (c["lag_min"] <= 15).groupby(c["slot"]).sum(),
        "invalid": (flags.loc[lt, quality.INVALID_FOR_ANALYSIS[:4]].any(axis=1)).groupby(c["slot"]).sum(),
        "in_flatline": flat.loc[lt].groupby(c["slot"]).sum(),
        "lag_p95_min": c.groupby("slot")["lag_min"].quantile(0.95),
    }).reindex(slots)
    per_slot.index.name = "slot"
    per_slot["completeness_vs_eps_master"] = per_slot["eps_master_present"] / len(master_eps)
    per_slot["stale_share"] = per_slot["stale"] / per_slot["carparks_reporting"]
    per_slot["flatline_share"] = per_slot["in_flatline"] / per_slot["carparks_reporting"]

    health_counts = health["health"].value_counts().to_dict()
    episodes = c_runs.assign(kind=np.where(c_runs["update_advanced"], "frozen_count", "flat_dead"))
    frozen_cps = sorted(set(c_runs.loc[c_runs["update_advanced"], "carpark"]))
    frozen_whole = sorted(set(c_runs.loc[c_runs["update_advanced"] & (c_runs["hours"] >= (n_snap - 1) * step / 60.0), "carpark"]))
    window_hours = (n_snap - 1) * step / 60.0
    maybe_full = quality.full_or_frozen(c_runs, window_hours)
    frozen_values = c_runs.loc[c_runs["update_advanced"]].drop_duplicates("carpark")
    dq = {
        "window": {"start": start, "end": end, "step_min": step, "snapshots_expected": n_snap,
                   "snapshots_received": int((~meta["missing_file"]).sum()),
                   "snapshots_empty": int(((meta["n_entries"] == 0) & ~meta["missing_file"]).sum()),
                   "api_ts_minus_slot_s_median": float((meta["api_ts"] - meta["slot"]).dt.total_seconds().median())},
        "records": {"total": int(len(df)), "by_lot_type": df["lot_type"].value_counts().to_dict(),
                    "duplicates": int(dup.sum())},
        "record_rules": rec_summary,
        "lag_minutes_car_lots": {"levels": [50, 90, 95, 99],
                                 "p50": float(lag_c.quantile(0.5)), "p90": float(lag_c.quantile(0.9)),
                                 "p95": float(lag_c.quantile(0.95)), "p99": float(lag_c.quantile(0.99)),
                                 "share_over_15": float((lag_c > 15).mean()), "share_over_60": float((lag_c > 60).mean()),
                                 "share_negative": float((lag_c < 0).mean()), "min": float(lag_c.min())},
        "flatline": {
            "rule_hours": rules["flatline_min_hours"],
            "rule_min_total_lots": rules["flatline_min_total_lots"],
            "small_carparks_with_flat_day": int(small_runs["carpark"].nunique()),
            "episodes_car_lots": int(len(c_runs)),
            "carparks_with_episode": int(c_runs["carpark"].nunique()),
            "carparks_frozen_count": len(frozen_cps),
            "carparks_frozen_whole_window": len(frozen_whole),
            "carparks_flat_dead": int(c_runs.loc[~c_runs["update_advanced"], "carpark"].nunique()),
            "frozen_at_zero": int((frozen_values["value"] == 0).sum()),
            "maybe_full_not_frozen": len(maybe_full),
            "maybe_full_stuck_over_7d": int(c_runs.loc[c_runs["carpark"].isin(maybe_full) & (c_runs["hours"] >= 168), "carpark"].nunique()),
            "carparks_by_min_hours": {str(x): int(c_runs.loc[c_runs["hours"] >= x, "carpark"].nunique()) for x in (48, 168)},
            "frozen_at_capacity": int((frozen_values["value"] == frozen_values["total"]).sum()),
            "share_of_car_records_in_flatline": float(flat[lt].mean()),
            "longest_run_hours_distribution": {
                "carparks": int(len(longest_c)),
                "over_6h": int((longest_c >= 6).sum()), "over_12h": int((longest_c >= 12).sum()),
                "over_24h": int((longest_c >= 24).sum()), "over_48h": int((longest_c >= 48).sum()),
                "over_7d": int((longest_c >= 168).sum()),
                "between_12h_and_24h": int(((longest_c >= 12) & (longest_c < 24)).sum()),
                "healthy_percentile": 99,
                "healthy_p99_hours": float(longest_c[longest_c < rules["flatline_min_hours"]].quantile(0.99)),
            },
            "examples": [{"carpark": r.carpark, "start": r.start, "end": r.end, "hours": r.hours, "value": r.value,
                          "total": r.total, "update_advanced": bool(r.update_advanced)}
                         for r in c_runs.sort_values(["hours", "carpark"], ascending=[False, True]).head(5).itertuples()],
        },
        "coverage": {
            "master_carparks": int(len(master)), "master_eps": int(len(master_eps)),
            "feed_carparks_car_lots": n_feed_c,
            "eps_master_not_in_feed": len(pres["master_not_in_feed"]),
            "eps_master_not_in_feed_examples": pres["master_not_in_feed"][:8],
            "feed_not_in_master": len(pres_all_master["feed_not_in_master"]),
            "feed_not_in_master_examples": pres_all_master["feed_not_in_master"][:8],
            "coupon_carparks_in_feed": len(coupon_in_feed),
            "intermittent": len(inter), "intermittent_examples": inter[:8],
            "completeness_vs_eps_master_median": float(per_slot["completeness_vs_eps_master"].median()),
            "completeness_vs_eps_master_min": float(per_slot["completeness_vs_eps_master"].min()),
        },
        "capacity_changes": {"carparks": int(len(caps)),
                             "outlier_records": int((cap_out & lt).sum()),
                             "outlier_carparks": int(df.loc[cap_out & lt, "carpark"].nunique()),
                             "outlier_ratio": rules["capacity_outlier_ratio"],
                             "examples": [{"carpark": i, **{k: float(v) for k, v in r.items()}} for i, r in caps.head(5).iterrows()]},
        "round_thousand_capacity": sorted(df.loc[lt].groupby("carpark")["total"].median().pipe(lambda s: s[s == 1000]).index),
        "health": {"counts": health_counts, "carparks": int(len(health)),
                   "shares": {k: v / len(health) for k, v in health_counts.items()},
                   "unhealthy": int((health["health"] != "healthy").sum()),
                   "unhealthy_share": float((health["health"] != "healthy").mean()),
                   "frozen_share": float((health["health"] == "frozen_count").mean()),
                   "by_planning_area": frozen_by_area(health, master)},
        "per_snapshot": {"stale_share_p50": float(per_slot["stale_share"].median()),
                         "stale_share_max": float(per_slot["stale_share"].max()),
                         "lag_p95_min_median": float(per_slot["lag_p95_min"].median()),
                         "flatline_share_median": float(per_slot["flatline_share"].median())},
        "schema_check": schema_check(),
        "parking_at_hdb_pilot": {cp: (health["health"].get(cp) if cp in health.index else "not in feed")
                                 for cp in pub["parking_at_hdb_pilot"]["carparks"]},
        "parking_at_hdb_pilot_summary": {
            "listed": len(pub["parking_at_hdb_pilot"]["carparks"]),
            "in_master_eps": int(sum(cp in eps_ids for cp in pub["parking_at_hdb_pilot"]["carparks"])),
            "in_feed": int(sum(cp in health.index for cp in pub["parking_at_hdb_pilot"]["carparks"]))},
    }
    # service-level baselines against the contract's proposed targets
    sl = config.contract()["service_levels"]
    valid_rec = ~flags.loc[lt, ["unparseable", "nonpositive_total", "negative_available", "available_exceeds_total", "future_timestamp"]].any(axis=1)
    live = 1.0 - len(set(c_runs["carpark"])) / n_feed_c
    dq["service_levels"] = {
        "completeness": {"observed": dq["coverage"]["completeness_vs_eps_master_median"], "proposed_target": sl["completeness"]["proposed_target"]},
        "freshness": {"observed": float(1.0 - flags.loc[lt, "stale"].mean()), "proposed_target": sl["freshness"]["proposed_target"]},
        "validity": {"observed": float(valid_rec.mean()), "proposed_target": sl["validity"]["proposed_target"]},
        "liveness": {"observed": float(live), "proposed_target": sl["liveness"]["proposed_target"]},
    }
    for k, v in dq["service_levels"].items():
        v["meets_target"] = bool(v["observed"] >= v["proposed_target"])

    # ------------------------------------------------------------------ utilisation
    usable_health = {"healthy", "often_stale"}
    good_cp = set(health.index[health["health"].isin(usable_health)])
    valid = lt & ~flags[quality.INVALID_FOR_ANALYSIS].any(axis=1) & ~flat & ~cap_out & df["carpark"].isin(good_cp)
    u = df.loc[valid, ["slot", "carpark", "total", "avail"]].copy()
    u["occ"] = utilisation.occupancy(u["total"], u["avail"])
    u["daytype"] = utilisation.daytype(u["slot"], holidays).to_numpy()
    u["sod"] = utilisation.slot_of_day(u["slot"], step).to_numpy()
    attrs = master.set_index("carpark")[["car_park_type", "planning_area", "region", "type_of_parking_system",
                                          "night_parking", "free_parking", "short_term_parking", "address", "lat", "lon"]]
    u = u.join(attrs[["car_park_type", "planning_area"]], on="carpark")
    u["car_park_type"] = u["car_park_type"].fillna("NOT IN MASTER LIST")
    u["planning_area"] = u["planning_area"].fillna("NOT IN MASTER LIST")
    u["all"] = "All car parks"

    prof_all = utilisation.lot_weighted_profile(u, ["all"])
    prof_type = utilisation.lot_weighted_profile(u, ["car_park_type"])
    prof_town = utilisation.lot_weighted_profile(u, ["planning_area"])
    write_csv(prof_all.drop(columns=["all"]), "profile_all.csv", index=False)
    write_csv(prof_type, "profile_by_type.csv", index=False)
    write_csv(prof_town, "profile_by_planning_area.csv", index=False)

    m = utilisation.carpark_metrics(u, ucfg, n_snap)
    night_mask = utilisation.in_hours(u["slot"], ucfg["night_start_h"], ucfg["night_end_h"])
    m["night_occ_p90"] = u[night_mask].groupby("carpark")["occ"].quantile(0.9)
    cls = utilisation.classify(m, ucfg)
    m = m.join(cls)
    for s in ucfg["sensitivity"]["saturation_occupancy"]:
        m[f"share_ge_{int(round(s * 100))}"] = (u["occ"] >= s).groupby(u["carpark"]).mean()

    # what the classification would say if the data-quality rules were ignored
    naive = df.loc[lt & ~flags[["unparseable", "nonpositive_total", "negative_available", "available_exceeds_total"]].any(axis=1),
                   ["slot", "carpark", "total", "avail"]].copy()
    naive["occ"] = utilisation.occupancy(naive["total"], naive["avail"])
    naive["daytype"] = utilisation.daytype(naive["slot"], holidays).to_numpy()
    mn = utilisation.carpark_metrics(naive, ucfg, n_snap)
    cn = utilisation.classify(mn, ucfg)
    both = cls.join(cn.add_suffix("_naive"), how="outer")
    flipped_to_sat = both[(both["status_naive"] == "saturated") & (both["status"] != "saturated")]
    flipped_to_under = both[(both["status_naive"] == "underused") & (both["status"] != "underused")]

    flipped_maybe_full = sorted(set(flipped_to_sat.index) & set(maybe_full))

    def lot_occ(mask):
        x = u[mask]
        return float((x["total"] - x["avail"]).sum() / x["total"].sum())

    night_sods = sods_between(ucfg["night_start_h"], ucfg["night_end_h"], step)
    midday_sods = sods_between(12, 14, step)

    def level(profile: pd.DataFrame, daytype: str, which: list[int]) -> float | None:
        p = profile[(profile["daytype"] == daytype) & profile["sod"].isin(which)]
        return float(p["occupied"].sum() / p["lots"].sum()) if len(p) else None

    wk = u["daytype"] == "weekday"
    we = u["daytype"] == "weekend_ph"
    prof_all_wk = prof_all[prof_all["daytype"] == "weekday"].set_index("sod")["occupancy"]
    mt = m.join(attrs)
    type_rows = []
    for t, g in prof_type.groupby("car_park_type"):
        type_rows.append({"car_park_type": t, "carparks": int(mt["car_park_type"].eq(t).sum()),
                          "night_weekday": level(g, "weekday", night_sods), "midday_weekday": level(g, "weekday", midday_sods),
                          "midday_weekend": level(g, "weekend_ph", midday_sods)})
    type_rows.sort(key=lambda r: -r["carparks"])
    town_rows = []
    for t, g in prof_town.groupby("planning_area"):
        sel = mt["planning_area"] == t
        town_rows.append({"planning_area": t, "carparks": int(sel.sum()), "lots": float(mt.loc[sel, "capacity"].sum()),
                          "night_weekday": level(g, "weekday", night_sods), "midday_weekday": level(g, "weekday", midday_sods),
                          "saturated": int(mt.loc[sel, "saturated"].sum()), "underused": int(mt.loc[sel, "underused"].sum())})
    min_area_carparks = 10
    town_rows = [r for r in town_rows if r["carparks"] >= min_area_carparks and r["planning_area"] != "NOT IN MASTER LIST"]
    town_rows.sort(key=lambda r: -(r["night_weekday"] or 0))

    peak_cps = pub["short_term"]["peak_hour_charge_carparks"]
    sat_list = m[m["status"] == "saturated"].sort_values("share_ge_saturation", ascending=False)
    under_list = m[m["status"] == "underused"].sort_values("occ_p95")
    round_k = [cp for cp in dq["round_thousand_capacity"] if cp in m.index]
    util = {
        "night_label": f"{int(ucfg['night_start_h']):02d}:00-{int(ucfg['night_end_h']) - 1:02d}:59",
        "min_area_carparks": min_area_carparks,
        "underuse_percentile": 95,
        "round_thousand_capacity": {"carparks": round_k, "value": 1000,
                                    "occ_p95_max": float(m.loc[round_k, "occ_p95"].max()) if round_k else None},
        "valid_car_records": int(valid.sum()),
        "carparks_analysed": int(u["carpark"].nunique()),
        "carparks_classified": int(m["enough_data"].sum()),
        "overall": {
            "weekday_night": level(prof_all, "weekday", night_sods), "weekday_midday": level(prof_all, "weekday", midday_sods),
            "weekday_min": float(prof_all_wk.min()), "weekday_min_time": sod_label(int(prof_all_wk.idxmin()), step),
            "weekday_max": float(prof_all_wk.max()), "weekday_max_time": sod_label(int(prof_all_wk.idxmax()), step),
            "weekend_midday": level(prof_all, "weekend_ph", midday_sods), "weekend_night": level(prof_all, "weekend_ph", night_sods),
            "weekday_all_day": lot_occ(wk), "weekend_all_day": lot_occ(we),
        },
        "by_type": type_rows,
        "by_planning_area": town_rows,
        "classification": {
            "saturated": int(m["saturated"].sum()), "underused": int(m["underused"].sum()),
            "normal": int((m["status"] == "normal").sum()), "insufficient": int((m["status"] == "insufficient").sum()),
            "small": int((m["status"] == "small").sum()), "min_capacity": ucfg["min_capacity"],
            "saturated_examples": [{"carpark": i, "share_ge_saturation": r.share_ge_saturation, "capacity": r.capacity,
                                    "night_occ": r.night_occ} for i, r in sat_list.head(5).iterrows()],
            "underused_examples": [{"carpark": i, "occ_p95": r.occ_p95, "capacity": r.capacity}
                                   for i, r in under_list.head(5).iterrows()],
            "underused_spare_lots_at_p95": float(((1 - m.loc[m["underused"], "occ_p95"]) * m.loc[m["underused"], "capacity"]).sum()),
            "saturated_lots": float(m.loc[m["saturated"], "capacity"].sum()),
        },
        "sensitivity": {
            # keyed by the threshold in percent
            "saturated_by_occupancy": {str(int(round(s * 100))): int(((m[f"share_ge_{int(round(s * 100))}"] >= ucfg["saturated_share_min"]) & m["enough_data"]).sum())
                                       for s in ucfg["sensitivity"]["saturation_occupancy"]},
            "underused_by_p95": {str(int(round(p * 100))): int(utilisation.classify(m, ucfg, underuse_p95=p)["underused"].sum())
                                 for p in ucfg["sensitivity"]["underused_p95_max"]},
        },
        "if_quality_rules_ignored": {
            "saturated": int(cn["saturated"].sum()), "underused": int(cn["underused"].sum()),
            "extra_saturated": int(len(flipped_to_sat)), "extra_underused": int(len(flipped_to_under)),
            "extra_saturated_maybe_full": len(flipped_maybe_full),
            "saturated_if_maybe_full_counted": int(cls["saturated"].sum()) + len(flipped_maybe_full),
            "examples": sorted(set(flipped_to_sat.index) | set(flipped_to_under.index))[:6],
        },
        "peak_hour_charge_carparks": {
            "listed": len(peak_cps),
            "in_analysis": int(m.index.isin(peak_cps).sum()),
            "excluded": [{"carpark": cp, "health": health["health"].get(cp, "not in feed"),
                          "maybe_full": cp in maybe_full, "longest_flat_hours": longest_c.get(cp)}
                         for cp in peak_cps if cp not in m.index],
            "median_weekday_day_occ": float(m.loc[m.index.isin(peak_cps), "weekday_day_occ"].median()),
            "all_median_weekday_day_occ": float(m["weekday_day_occ"].median()),
            "saturated": int(m.loc[m.index.isin(peak_cps), "saturated"].sum()),
        },
    }

    # ------------------------------------------------------------------ forecast
    fc = cfg["forecast"]
    split = pd.Timestamp(fc["split"])
    h = fc["horizon_min"] // step
    week = 7 * 24 * 60 // step
    train_slot = slots < split
    tr = df["slot"] < split
    flags_tr = quality.record_flags(df[tr], rules)
    runs_tr = quality.flatline_runs(df[tr], rules)
    health_tr = quality.carpark_health(df[tr], flags_tr, runs_tr, rules, cfg["lot_type"])
    fc_cps = sorted(set(health_tr.index[health_tr["health"].isin(usable_health)]) & set(master["carpark"]))
    flat_tr = quality.flatline_mask(df[tr], rules)
    cap_tr = quality.capacity_outliers(df[tr], rules)
    ok_tr = (df.loc[tr, "lot_type"] == cfg["lot_type"]) & ~flags_tr[quality.INVALID_FOR_ANALYSIS].any(axis=1) & ~flat_tr & ~cap_tr
    ok_full = lt & ~flags[quality.INVALID_FOR_ANALYSIS].any(axis=1) & ~flat & ~cap_out
    fit_rows = df[tr][ok_tr]
    cap_s = fit_rows.groupby("carpark")["total"].max().reindex(fc_cps)
    fc_cps = [c for c in fc_cps if pd.notna(cap_s.get(c)) and cap_s[c] > 0]
    cap = cap_s.reindex(fc_cps).to_numpy(dtype=float)
    Y_fit = forecast.build_matrix(fit_rows, slots, fc_cps)
    Y_eval = forecast.build_matrix(df[ok_full], slots, fc_cps)
    day_idx = np.array([DAYTYPES.index(x) for x in utilisation.daytype(pd.Series(slots), holidays)])
    sod_idx = utilisation.slot_of_day(pd.Series(slots), step).to_numpy()
    P = forecast.fit_profile(Y_fit, day_idx, sod_idx, train_slot, len(DAYTYPES), 24 * 60 // step)
    D = forecast.profile_delta(P, day_idx, sod_idx, h)
    train_origins = forecast.origins_within(train_slot, h)
    alpha = forecast.fit_alpha(Y_fit, D, train_origins, h)
    preds = forecast.predictions(Y_eval, D, alpha, h, week, cap)
    y = forecast.targets(Y_eval, h)
    test_origins = forecast.origins_after(train_slot, h)
    metrics, mask = forecast.evaluate(y, preds, test_origins, cap)
    by_sod = forecast.mae_by_group(y, preds, mask, sod_idx)
    by_day = forecast.mae_by_group(y, preds, mask, np.array([s.date().isoformat() for s in slots]))
    write_csv(by_sod.rename_axis("sod"), "forecast_mae_by_slot.csv")
    write_csv(by_day.rename_axis("date"), "forecast_mae_by_day.csv")
    days_won = int((by_day["profile_delta"] < by_day["persistence"]).sum())
    fres = {
        "horizon_min": fc["horizon_min"], "split": split, "train_days": int(train_slot.sum() // (24 * 60 // step)),
        "test_days": int((~train_slot).sum() // (24 * 60 // step)), "carparks": len(fc_cps),
        "alpha": alpha, "metrics": metrics,
        "skill_vs_persistence": forecast.skill(metrics["profile_delta"]["mae"], metrics["persistence"]["mae"]),
        "skill_vs_seasonal": forecast.skill(metrics["profile_delta"]["mae"], metrics["seasonal_naive"]["mae"]),
        "test_days_model_beats_persistence": days_won, "test_days_scored": int(len(by_day)),
        "biggest_gain_sod": int((by_sod["persistence"] - by_sod["profile_delta"]).idxmax()),
        "biggest_gain_time": sod_label(int((by_sod["persistence"] - by_sod["profile_delta"]).idxmax()), step),
        "persistence_worst_time": sod_label(int(by_sod["persistence"].idxmax()), step),
        "persistence_worst_mae": float(by_sod["persistence"].max()),
        "profile_delta_mae_at_persistence_worst": float(by_sod.loc[by_sod["persistence"].idxmax(), "profile_delta"]),
        "model_worse_than_persistence_slots": int((by_sod["profile_delta"] > by_sod["persistence"]).sum()),
        "biggest_gain_lots": float((by_sod["persistence"] - by_sod["profile_delta"]).max()),
    }

    # ------------------------------------------------------------------ derived tables
    cm = attrs.join(m, how="right")
    cm = cm.join(health[["health"]], how="left")
    cm.index.name = "carpark"
    keep = ["address", "car_park_type", "type_of_parking_system", "planning_area", "region", "night_parking", "lat", "lon",
            "capacity", "n_valid", "share_valid", "occ_mean", "occ_p50", "occ_p95", "night_occ", "night_occ_p90",
            "weekday_day_occ", "share_ge_saturation", "share_full", "status", "health"]
    write_csv(cm[keep].sort_index(), "carpark_metrics.csv", float_format="%.4f")
    hl = health.join(attrs[["car_park_type", "planning_area", "lat", "lon", "address"]], how="left")
    hl["longest_flat_hours"] = longest_c.reindex(hl.index)
    hl["share_present"] = pres["share_present"].reindex(hl.index)
    hl.index.name = "carpark"
    write_csv(hl.sort_index(), "carpark_feed_health.csv", float_format="%.4f")
    write_csv(per_slot, "snapshot_quality.csv", float_format="%.4f")
    write_csv(episodes.sort_values(["carpark", "start"]), "flatline_episodes.csv", index=False)

    write_json("data_quality.json", dq)
    write_json("utilisation.json", util)
    write_json("forecast.json", fres)
    return {"data_quality": dq, "utilisation": util, "forecast": fres}


if __name__ == "__main__":
    out = run(use_cache="--no-cache" not in sys.argv)
    print(json.dumps(_r({k: {kk: vv for kk, vv in v.items() if not isinstance(vv, (dict, list))} for k, v in out.items()}), indent=1))

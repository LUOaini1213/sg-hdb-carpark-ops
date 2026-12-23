"""Parsing and data-quality rules on hand-made data; every expected value is worked out by hand
in the comments."""
import json
import math
from datetime import datetime

import pandas as pd
import pytest

from conftest import FIXTURES, T0, concat, series
from hdbcp import feed, quality

SNAP = json.loads((FIXTURES / "snapshot_small.json").read_text(encoding="utf-8"))
SLOT = datetime(2026, 11, 10, 8, 0)


def parsed():
    rows, meta = feed.parse_snapshot(SNAP, SLOT)
    return quality.add_lag(feed.frame(rows)), meta


# ------------------------------------------------------------------ parsing

def test_to_int_and_parse_sgt():
    assert feed.to_int("105") == 105.0
    assert feed.to_int(" 7 ") == 7.0
    assert feed.to_int("-1") == -1.0
    assert math.isnan(feed.to_int("x")) and math.isnan(feed.to_int("1.5")) and math.isnan(feed.to_int(None))
    assert feed.parse_sgt("2026-11-10T08:00:36+08:00") == datetime(2026, 11, 10, 8, 0, 36)
    assert feed.parse_sgt("2026-11-10T00:00:36+00:00") == datetime(2026, 11, 10, 8, 0, 36)   # UTC -> SGT
    assert feed.parse_sgt("2026-11-10T07:58:45") == datetime(2026, 11, 10, 7, 58, 45)       # naive kept
    assert feed.parse_sgt("") is None and feed.parse_sgt("not a time") is None


def test_parse_snapshot_rows_and_meta():
    df, meta = parsed()
    # 6 car parks, A88 has two lot types -> 7 rows
    assert len(df) == 7
    assert meta == {"slot": SLOT, "api_ts": datetime(2026, 11, 10, 8, 0, 36), "n_entries": 6}
    a88 = df[df["carpark"] == "A88"].set_index("lot_type")
    assert a88.loc["C", "total"] == 44 and a88.loc["C", "avail"] == 3
    assert a88.loc["Y", "total"] == 12 and a88.loc["Y", "avail"] == 15
    assert math.isnan(df.loc[df["carpark"] == "BAD1", "avail"].iloc[0])


def test_empty_snapshot():
    rows, meta = feed.parse_snapshot({"items": []}, SLOT)
    assert rows == [] and meta["n_entries"] == 0 and meta["api_ts"] is None


def test_lag_minutes():
    df, _ = parsed()
    lag = df.groupby("carpark")["lag_min"].first()
    assert lag["HE12"] == pytest.approx(1.85)          # 08:00:36 - 07:58:45 = 111 s
    assert lag["OLD1"] == pytest.approx(90.6)          # 08:00:36 - 06:30:00
    assert lag["BAD1"] == pytest.approx(-4.4)          # update stamped 4 min 24 s after the snapshot
    # 2025-11-01 13:45 -> 2026-11-10 08:00:36 = 373 days 18 h 15.6 min
    assert lag["WGL"] == pytest.approx(373 * 1440 + 18 * 60 + 15.6)


def test_slots_and_load_window_reports_missing(tmp_path):
    s = feed.slots(datetime(2026, 1, 1, 0, 0), datetime(2026, 1, 1, 1, 0), 30)
    assert s == [datetime(2026, 1, 1, 0, 0), datetime(2026, 1, 1, 0, 30), datetime(2026, 1, 1, 1, 0)]
    import gzip
    d = tmp_path / "availability" / "20261110"
    d.mkdir(parents=True)
    with gzip.open(d / "0800.json.gz", "wb") as fh:
        fh.write(json.dumps(SNAP).encode())
    df, meta = feed.load_window(tmp_path, SLOT, datetime(2026, 11, 10, 8, 30), 30)
    assert len(df) == 7
    assert list(meta["missing_file"]) == [False, True]


# ------------------------------------------------------------------ record rules

def test_record_flags_by_hand(rules):
    df, _ = parsed()
    f = quality.record_flags(df, rules).assign(cp=df["carpark"], lt=df["lot_type"]).set_index(["cp", "lt"])
    hit = {rule: sorted(f.index[f[rule]].map(lambda t: f"{t[0]}/{t[1]}")) for rule in quality.RECORD_RULES}
    assert hit == {
        "unparseable": ["BAD1/C"],                    # lots_available "x"
        "nonpositive_total": ["A33/C"],               # total 0
        "negative_available": [],
        "available_exceeds_total": ["A88/Y"],         # 15 > 12
        "stale": ["OLD1/C", "WGL/C"],                 # 90.6 and 538,215.6 min > 60
        "dead": ["WGL/C"],                            # > 24 h
        "future_timestamp": [],                       # -4.4 min is inside the 5 min tolerance
    }


def test_thresholds_are_exclusive_and_come_from_the_contract(rules):
    df = concat(series("S59", [10], update=59), series("S61", [10], update=61),
                series("F6", [10], update=-6), series("F4", [10], update=-4), series("N1", [-1]))
    df = quality.add_lag(df)
    lag = dict(zip(df["carpark"], df["lag_min"]))
    assert lag["S59"] == pytest.approx(59.6) and lag["F6"] == pytest.approx(-5.4)
    f = quality.record_flags(df, rules).set_index(df["carpark"])
    assert not f.loc["S59", "stale"] and f.loc["S61", "stale"]
    assert f.loc["F6", "future_timestamp"] and not f.loc["F4", "future_timestamp"]
    assert f.loc["N1", "negative_available"]
    tight = dict(rules, stale_after_min=30)
    assert quality.record_flags(df, tight).set_index(df["carpark"]).loc["S59", "stale"]


def test_summary_counts_and_examples(rules):
    df, _ = parsed()
    s = quality.summarise_record_flags(df, quality.record_flags(df, rules))
    assert s["stale"]["records"] == 2 and s["stale"]["carparks"] == 2
    assert s["stale"]["share_of_records"] == pytest.approx(2 / 7)
    ex = s["available_exceeds_total"]["examples"][0]
    assert ex == {"carpark": "A88", "lot_type": "Y", "records": 1, "total_lots": 12, "lots_available": 15,
                  "update_datetime": "2026-11-10T07:59:00", "snapshot": "2026-11-10T08:00:36"}
    assert s["negative_available"] == {"records": 0, "share_of_records": 0.0, "carpark_lot_types": 0,
                                       "carparks": 0, "examples": []}


def test_duplicates():
    df = concat(series("D1", [5, 6]), series("D1", [5]), series("D2", [1]))
    assert list(quality.duplicate_mask(df)) == [True, False, True, False]


# ------------------------------------------------------------------ flat-lines

def test_flatline_run_boundaries(rules):
    # 49 half-hour readings = exactly 24 h from first to last -> a run; 48 readings = 23.5 h -> not
    exact = series("E49", [7] * 49)
    short = series("E48", [7] * 48)
    runs = quality.flatline_runs(concat(exact, short), rules)
    assert list(runs["carpark"]) == ["E49"]
    r = runs.iloc[0]
    assert r["n_obs"] == 49 and r["hours"] == 24.0 and r["value"] == 7 and bool(r["update_advanced"])


def test_flatline_split_by_change_gap_and_heartbeat(rules):
    # 30 h of 37, then one change, then 26 h of 40 with a frozen update time
    a = series("X", [37] * 61)
    b = series("X", [40] * 53, start=a["slot"].max() + pd.Timedelta(minutes=30), update="frozen")
    runs = quality.flatline_runs(concat(a, b), rules).sort_values("start")
    assert list(runs["value"]) == [37, 40]
    assert list(runs["hours"]) == [30.0, 26.0]
    assert list(runs["update_advanced"]) == [True, False]
    # a gap longer than the tolerance (3 h) splits 30 h into two 13.5 h runs, none long enough
    gappy = series("G", [37] * 28 + [None] * 5 + [37] * 28)
    assert quality.flatline_runs(gappy, rules).empty
    # a 2 h gap is tolerated
    ok_gap = series("G2", [37] * 28 + [None] * 3 + [37] * 30)
    assert len(quality.flatline_runs(ok_gap, rules)) == 1


def test_flatline_mask_and_longest_run(rules):
    df = concat(series("F", [1, 2] + [9] * 49 + [3]), series("H", [1, 2, 3, 4]))
    m = quality.flatline_mask(df, rules)
    f = df["carpark"] == "F"
    assert m[f].tolist() == [False, False] + [True] * 49 + [False]
    assert not m[~f].any()
    lr = quality.longest_run_hours(df, rules)
    assert lr[("F", "C")] == 24.0 and lr[("H", "C")] == 0.0


def test_flatline_ignores_tiny_car_parks(rules):
    # a 9-lot loading bay full for 30 h is not flagged; a 10-lot car park is
    assert rules["flatline_min_total_lots"] == 10
    df = concat(series("LB9", [0] * 61, total=9), series("CP10", [0] * 61, total=10))
    assert list(quality.flatline_runs(df, rules)["carpark"]) == ["CP10"]
    m = quality.flatline_mask(df, rules)
    assert not m[df["carpark"] == "LB9"].any() and m[df["carpark"] == "CP10"].all()


def test_capacity_outliers(rules):
    # median total 400; 199 is below 50% of it, 601 above 150%; 200 and 600 sit exactly on the limits
    totals = [400, 400, 400, 400, 199, 200, 600, 601, 400]
    rows = [(T0, T0, "K", "C", float(t), 10.0, T0) for t in totals]
    df = feed.frame(rows)
    assert quality.capacity_outliers(df, rules).tolist() == [False] * 4 + [True, False, False, True, False]
    # medians are per car park and lot type
    other = feed.frame([(T0, T0, "K", "Y", 20.0, 1.0, T0)] * 3)
    assert not quality.capacity_outliers(concat(df, other), rules).iloc[-3:].any()


def test_lot_types_are_separate_series(rules):
    df = concat(series("L", [5] * 30, lot_type="C"), series("L", [5] * 30, start=series("L", [5] * 30)["slot"].max()
                                                                  + pd.Timedelta(minutes=30), lot_type="Y"))
    # each lot type is only 14.5 h flat, so together they must not make a 24 h run
    assert quality.flatline_runs(df, rules).empty


def test_full_or_frozen_keeps_apart_car_parks_stuck_only_at_zero(rules):
    n = 50                                                                    # 24.5 h of half-hour readings
    df = concat(series("FULL", [0] * n + [3, 5]),                             # stuck at zero, then moves
                series("MID", [7] * n + [3, 5]),                              # stuck at another value
                series("DEAD", [0] * n + [3, 5], update="frozen"),            # update time stuck as well
                series("BOTH", [0] * n + [3] + [7] * n),                      # one run at zero, one elsewhere
                series("ALWAYS", [0] * (2 * n + 1)))                          # never moves in the window
    runs = quality.flatline_runs(df, rules)
    assert set(runs["carpark"]) == {"FULL", "MID", "DEAD", "BOTH", "ALWAYS"}
    assert quality.full_or_frozen(runs, 2 * n * 0.5) == ["FULL"]


# ------------------------------------------------------------------ coverage and health

def test_presence_and_intermittent():
    df = concat(series("A1", [1, 2, 3, 4]), series("B2", [1, None, None, 4]), series("X9", [5, 6, 7, 8]),
                series("Y1", [1, 2, 3, 4], lot_type="Y"))
    p = quality.presence(df, 4, ["A1", "B2", "C3"])
    assert p["master_not_in_feed"] == ["C3"] and p["feed_not_in_master"] == ["X9"]
    assert p["in_both"] == ["A1", "B2"]
    assert p["share_present"]["B2"] == 0.5 and "Y1" not in p["share_present"]
    assert quality.intermittent(p["share_present"], 0.95) == ["B2"]


def test_capacity_changes():
    df = concat(series("K", [1, 2], total=100), series("K", [1], total=120, start=datetime(2026, 11, 11)),
                series("S", [1, 2, 3], total=50))
    c = quality.capacity_changes(df)
    assert list(c.index) == ["K"] and c.loc["K"].tolist() == [2, 100, 120]


def test_health_classes_and_precedence(rules):
    hours = 61                                  # 30 h of half-hour readings
    df = concat(
        series("OK", [i % 7 for i in range(hours)]),
        series("FZ", [37] * hours),
        series("FD", [37] * hours, update="frozen"),
        series("DE", [i % 5 for i in range(hours)], update=2000),          # 33 h old every time
        series("IC", [i % 5 for i in range(hours)], total=0),              # invalid and changing
        series("ST", [i % 5 for i in range(hours)], update=90),            # always stale
        series("BOTH", [37] * hours, total=0),                             # invalid capacity beats frozen
    )
    df = quality.add_lag(df)
    flags = quality.record_flags(df, rules)
    runs = quality.flatline_runs(df, rules)
    h = quality.carpark_health(df, flags, runs, rules)["health"]
    assert h.to_dict() == {"BOTH": "invalid_capacity", "DE": "dead", "FD": "flat_dead", "FZ": "frozen_count",
                           "IC": "invalid_capacity", "OK": "healthy", "ST": "often_stale"}


def test_stale_flag_is_strict_at_exactly_the_limit(rules):
    # added in review 2026-11-18: a record exactly at the contract limit is not yet stale
    df = quality.add_lag(concat(series("A", [10]), series("B", [10]), series("C", [10])))
    limit = rules["stale_after_min"]
    df["lag_min"] = [limit - 0.1, float(limit), limit + 0.1]
    assert quality.record_flags(df, rules)["stale"].tolist() == [False, False, True]

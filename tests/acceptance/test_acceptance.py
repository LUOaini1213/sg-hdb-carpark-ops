"""Executable acceptance criteria: features/executable/*.feature against the reference code in hdbcp/.

Each step builds a tiny in-memory feed, runs the same functions the pipeline uses, and checks the
outcome the scenario states. Thresholds are read from the contract and settings files, and the
Background steps assert their values, so a changed threshold shows up as a failing scenario.
"""
import copy
import json
from datetime import datetime, timedelta
from pathlib import Path

import jsonschema
import numpy as np
import pandas as pd
import pytest
from pytest_bdd import given, parsers, scenarios, then, when

from hdbcp import config, feed, quality, utilisation

ROOT = Path(__file__).resolve().parents[2]
scenarios(str(ROOT / "features" / "executable"))

SNAP_AT = datetime(2026, 11, 10, 8, 0, 36)
FIXTURE = json.loads((ROOT / "tests" / "fixtures" / "snapshot_clean.json").read_text(encoding="utf-8"))


@pytest.fixture
def ctx():
    return {"frames": [], "rules": config.rules(), "ucfg": config.analysis()["utilisation"]}


# ------------------------------------------------------------------ contract values

@given(parsers.parse("the data contract sets stale_after_min to {stale:d}, dead_after_hours to {dead:d} and "
                     "clock_skew_tolerance_min to {skew:d}"))
def contract_record_values(ctx, stale, dead, skew):
    r = ctx["rules"]
    assert (r["stale_after_min"], r["dead_after_hours"], r["clock_skew_tolerance_min"]) == (stale, dead, skew)


@given(parsers.parse("the data contract sets flatline_min_hours to {hours:d} and flatline_max_gap_min to {gap:d}"))
def contract_flat_values(ctx, hours, gap):
    assert (ctx["rules"]["flatline_min_hours"], ctx["rules"]["flatline_max_gap_min"]) == (hours, gap)


# ------------------------------------------------------------------ S-01, S-02 record rules

@given(parsers.parse('a car-lot record with total_lots "{total}" and lots_available "{available}" updated {age:d} '
                     "minutes before the snapshot"))
def one_record(ctx, total, available, age):
    row = (SNAP_AT.replace(second=0), SNAP_AT, "T1", "C", feed.to_int(total), feed.to_int(available),
           SNAP_AT - timedelta(minutes=age))
    ctx["df"] = quality.add_lag(feed.frame([row]))


@when("the record rules run")
def run_record_rules(ctx):
    ctx["flags"] = quality.record_flags(ctx["df"], ctx["rules"]).iloc[0]


@then(parsers.parse('the record is flagged "{flag}"'))
def record_flagged(ctx, flag):
    assert bool(ctx["flags"][flag])


@then("the record has no flags")
def record_clean(ctx):
    assert not ctx["flags"].any()


@then("the record is current")
def record_current(ctx):
    f = ctx["flags"]
    assert not (f["stale"] or f["dead"] or f["future_timestamp"])


# ------------------------------------------------------------------ S-03 frozen counters

def _series(carpark, values, update):
    start = datetime(2026, 11, 10, 0, 0)
    rows = []
    for i, v in enumerate(values):
        slot = start + timedelta(minutes=30 * i)
        upd = slot + timedelta(seconds=20) if update == "advancing" else start
        rows.append((slot, slot + timedelta(seconds=36), carpark, "C", 100.0, float(v), upd))
    return feed.frame(rows)


@given(parsers.parse('car park "{cp}" reports {value:d} lots available every half hour for {hours:d} hours with its '
                     "update time {mode}"))
def stuck_series(ctx, cp, value, hours, mode):
    ctx["frames"].append(_series(cp, [value] * (2 * hours + 1), "advancing" if mode == "advancing" else "frozen"))


@given(parsers.parse('car park "{cp}" reports a count that changes every hour for {hours:d} hours'))
def changing_series(ctx, cp, hours):
    ctx["frames"].append(_series(cp, [20 + (i // 2) % 2 for i in range(2 * hours + 1)], "advancing"))


@given(parsers.parse('car park "{cp}" is missing from the feed for {minutes:d} minutes in the middle'))
def gap_in_series(ctx, cp, minutes):
    df = pd.concat(ctx["frames"], ignore_index=True)
    s = df.loc[df["carpark"] == cp, "slot"].sort_values()
    mid = s.iloc[len(s) // 2]
    drop = (df["carpark"] == cp) & (df["slot"] >= mid) & (df["slot"] < mid + timedelta(minutes=minutes))
    ctx["frames"] = [df[~drop]]


@when("the flat-line check runs")
def run_flatline(ctx):
    df = quality.add_lag(pd.concat(ctx["frames"], ignore_index=True))
    flags = quality.record_flags(df, ctx["rules"])
    runs = quality.flatline_runs(df, ctx["rules"])
    ctx["health"] = quality.carpark_health(df, flags, runs, ctx["rules"])["health"]


# ------------------------------------------------------------------ S-04 reconciliation

@given(parsers.parse('the master list holds car parks "{ids}"'))
def master_list(ctx, ids):
    ctx["master"] = [x.strip() for x in ids.split(",")]


@given(parsers.parse('the feed reports car parks "{ids}"'))
def feed_list(ctx, ids):
    ctx["frames"] = [_series(x.strip(), [10, 11], "advancing") for x in ids.split(",")]


@when("the feed is reconciled with the master list")
def reconcile(ctx):
    ctx["presence"] = quality.presence(pd.concat(ctx["frames"], ignore_index=True), 2, ctx["master"])


@then(parsers.parse('"{cp}" is listed as missing from the feed'))
def missing_from_feed(ctx, cp):
    assert ctx["presence"]["master_not_in_feed"] == [cp]


@then(parsers.parse('"{cp}" is listed as missing from the master list'))
def missing_from_master(ctx, cp):
    assert ctx["presence"]["feed_not_in_master"] == [cp]


# ------------------------------------------------------------------ S-06 payload schema

@given("a payload in the published format")
def payload(ctx):
    ctx["payload"] = copy.deepcopy(FIXTURE)


@given(parsers.parse("the payload's {field} is changed to {value}"))
def change_payload(ctx, field, value):
    item = ctx["payload"]["items"][0]
    entry = item["carpark_data"][0]
    info = entry["carpark_info"][0]
    target = item if field == "timestamp" else entry if field in ("update_datetime", "carpark_number") else info
    if value == "missing":
        del target[field]
    elif value.startswith("number "):
        target[field] = int(value.split()[1])
    else:
        target[field] = value.split('"')[1]


@when("it is validated against the contract schema")
def validate_payload(ctx):
    schema = json.loads((ROOT / "contracts" / "carpark_availability.schema.json").read_text(encoding="utf-8"))
    ctx["errors"] = list(jsonschema.Draft202012Validator(schema).iter_errors(ctx["payload"]))


@then("it passes")
def passes(ctx):
    assert ctx["errors"] == []


@then(parsers.parse('it fails on "{field}"'))
def fails_on(ctx, field):
    assert ctx["errors"], "expected a schema error"
    assert any(field in (list(e.absolute_path) + [e.message]) or field in e.message for e in ctx["errors"])


# ------------------------------------------------------------------ S-12 classification

@given(parsers.parse("the analysis calls a car park saturated when at least {share:d}% of its readings are "
                     "{occ:d}% full or more"))
def saturation_settings(ctx, share, occ):
    assert ctx["ucfg"]["saturated_share_min"] == share / 100 and ctx["ucfg"]["saturation_occupancy"] == occ / 100


@given(parsers.parse("under-used when its 95th-percentile occupancy is below {p:d}%"))
def underuse_settings(ctx, p):
    assert ctx["ucfg"]["underused_p95_max"] == p / 100


@given(parsers.parse("it needs valid readings in at least {p:d}% of snapshots"))
def min_valid_settings(ctx, p):
    assert ctx["ucfg"]["min_valid_share"] == p / 100


@given(parsers.parse("it leaves out car parks with fewer than {n:d} lots"))
def min_capacity_settings(ctx, n):
    assert ctx["ucfg"]["min_capacity"] == n


def _readings(cp, lots, free):
    slots = pd.date_range("2026-11-10 00:00", periods=len(free), freq="30min")
    d = pd.DataFrame({"slot": slots, "carpark": cp, "total": float(lots), "avail": [float(f) for f in free]})
    d["occ"] = utilisation.occupancy(d["total"], d["avail"])
    d["daytype"] = utilisation.daytype(d["slot"], set()).to_numpy()
    return d


@given(parsers.parse('car park "{cp}" has {lots:d} lots and {k:d} of its {n:d} readings have at most {free:d} lots free'))
def mostly_full(ctx, cp, lots, k, n, free):
    ctx["frames"].append(_readings(cp, lots, [free] * k + [lots // 2] * (n - k)))
    ctx["n_snapshots"] = n


@given(parsers.parse('car park "{cp}" has {lots:d} lots and all of its {n:d} readings have at least {free:d} lots free'))
def mostly_empty(ctx, cp, lots, n, free):
    ctx["frames"].append(_readings(cp, lots, [free + (i % 3) for i in range(n)]))
    ctx["n_snapshots"] = n


@given(parsers.parse('car park "{cp}" has {lots:d} lots and all of its {n:d} readings have {free:d} lots free'))
def steady(ctx, cp, lots, n, free):
    ctx["frames"].append(_readings(cp, lots, [free] * n))
    ctx["n_snapshots"] = n


@given(parsers.parse("only {k:d} of its readings are valid"))
def only_some_valid(ctx, k):
    d = ctx["frames"][-1]
    ctx["frames"][-1] = d.iloc[np.linspace(0, len(d) - 1, k).round().astype(int)]


@when("car parks are classified")
def classify(ctx):
    u = pd.concat(ctx["frames"], ignore_index=True)
    m = utilisation.carpark_metrics(u, ctx["ucfg"], ctx["n_snapshots"])
    ctx["health"] = utilisation.classify(m, ctx["ucfg"])["status"]


@then(parsers.parse('car park "{cp}" is classed "{cls}"'))
def classed(ctx, cp, cls):
    assert ctx["health"][cp] == cls

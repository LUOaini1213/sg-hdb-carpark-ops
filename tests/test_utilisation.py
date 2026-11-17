"""Occupancy arithmetic, profiles and classification on hand-made data."""
from datetime import date, datetime

import numpy as np
import pandas as pd
import pytest

from hdbcp import utilisation

CFG = {"night_start_h": 0, "night_end_h": 6, "day_start_h": 9, "day_end_h": 17, "saturation_occupancy": 0.95,
       "saturated_share_min": 0.5, "underused_p95_max": 0.5, "min_valid_share": 0.8, "min_capacity": 10}


def test_occupancy_by_hand():
    occ = utilisation.occupancy([100, 100, 40, 0, 50, 50], [25, 0, 40, 0, 51, -1])
    assert occ[:3].tolist() == [0.75, 1.0, 0.0]
    assert np.isnan(occ[3:]).all()          # zero total, more available than total, negative


def test_slot_of_day_daytype_and_hours():
    s = pd.Series(pd.to_datetime(["2026-11-06 00:00", "2026-11-06 00:30", "2026-11-07 13:30",
                                  "2026-11-09 23:30", "2026-11-10 05:59"]))
    assert utilisation.slot_of_day(s).tolist() == [0, 1, 27, 47, 11]
    # Fri, Fri, Sat, Mon that is a public holiday, ordinary Tue
    assert utilisation.daytype(s, {date(2026, 11, 9)}).tolist() == ["weekday", "weekday", "weekend_ph", "weekend_ph", "weekday"]
    assert utilisation.in_hours(s, 0, 6).tolist() == [True, True, False, False, True]
    assert utilisation.in_hours(s, 22, 6).tolist() == [True, True, False, True, True]   # wraps past midnight
    assert utilisation.in_hours(s, 13.5, 14).tolist() == [False, False, True, False, False]


def test_lot_weighted_profile_by_hand():
    df = pd.DataFrame({"carpark": ["A", "B", "A", "B"], "grp": ["g", "g", "g", "g"],
                       "daytype": ["weekday"] * 4, "sod": [0, 0, 1, 1],
                       "total": [100.0, 300.0, 100.0, 300.0], "avail": [50.0, 30.0, 0.0, 300.0]})
    p = utilisation.lot_weighted_profile(df, ["grp"]).set_index("sod")
    # slot 0: (50 + 270) / 400 = 0.8 ; slot 1: (100 + 0) / 400 = 0.25 (not the mean of 1.0 and 0.0)
    assert p.loc[0, "occupancy"] == pytest.approx(0.8)
    assert p.loc[1, "occupancy"] == pytest.approx(0.25)
    assert p.loc[0, "carparks"] == 2 and p.loc[0, "obs"] == 2


def frame(carpark, occs, total=100.0, start="2026-11-10 00:00", step=30):
    slots = pd.date_range(start, periods=len(occs), freq=f"{step}min")
    avail = [total * (1 - o) for o in occs]
    d = pd.DataFrame({"slot": slots, "carpark": carpark, "total": total, "avail": avail})
    d["occ"] = utilisation.occupancy(d["total"], d["avail"])
    d["daytype"] = utilisation.daytype(d["slot"], set()).to_numpy()
    return d


def test_carpark_metrics_by_hand():
    # 48 slots on Tue 2026-11-10: night (00:00-05:30) = 12 slots at 1.0, rest 0.5 except 09:00-16:30 at 0.25
    occ = [1.0] * 12 + [0.5] * 6 + [0.25] * 16 + [0.5] * 14
    m = utilisation.carpark_metrics(frame("A", occ), CFG, n_snapshots=96).loc["A"]
    assert m["n_valid"] == 48 and m["share_valid"] == 0.5
    assert m["capacity"] == 100 and m["night_occ"] == 1.0 and m["weekday_day_occ"] == 0.25
    assert m["share_ge_saturation"] == pytest.approx(12 / 48)
    assert m["share_full"] == pytest.approx(12 / 48)
    assert m["occ_mean"] == pytest.approx((12 * 1.0 + 20 * 0.5 + 16 * 0.25) / 48)
    assert m["occ_p95"] == 1.0


def test_classify_thresholds():
    m = pd.DataFrame({"share_valid": [0.9, 0.9, 0.9, 0.7, 0.8, 0.9, 0.9],
                      "share_ge_saturation": [0.5, 0.49, 0.0, 0.9, 0.0, 0.9, 0.9],
                      "occ_p95": [0.99, 0.9, 0.49, 0.99, 0.5, 0.99, 0.99],
                      "capacity": [100, 100, 100, 100, 100, 9, 10]}, index=list("ABCDEFG"))
    c = utilisation.classify(m, CFG)
    assert c["status"].tolist() == ["saturated", "normal", "underused", "insufficient", "normal", "small", "saturated"]
    assert utilisation.classify(m, CFG, underuse_p95=0.51)["underused"].tolist() == [False, False, True, False, True, False, False]
    assert utilisation.classify(m, CFG, saturation_share=0.4)["saturated"].tolist() == [True, True, False, False, False, False, True]


def test_share_full_counts_only_zero_available_lots():
    # added in review 2026-11-18: one free lot is not full
    d = frame("A", [1.0, 0.5, 0.5, 1.0])
    d.loc[1, "avail"] = 1.0
    d["occ"] = utilisation.occupancy(d["total"], d["avail"])
    m = utilisation.carpark_metrics(d, CFG, n_snapshots=4).loc["A"]
    assert m["share_full"] == pytest.approx(2 / 4)


def test_profile_divides_each_slot_by_its_own_lots():
    # added in review 2026-11-18: slots with different lot totals
    df = pd.DataFrame({"carpark": ["A", "A", "B"], "grp": ["g"] * 3, "daytype": ["weekday"] * 3,
                       "sod": [0, 1, 1], "total": [100.0, 100.0, 300.0], "avail": [20.0, 100.0, 0.0]})
    p = utilisation.lot_weighted_profile(df, ["grp"]).set_index("sod")
    assert p.loc[0, "lots"] == 100 and p.loc[1, "lots"] == 400
    assert p.loc[0, "occupancy"] == pytest.approx(0.8)      # 80 / 100
    assert p.loc[1, "occupancy"] == pytest.approx(0.75)     # (0 + 300) / 400

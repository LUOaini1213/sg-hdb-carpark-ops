"""Small helpers used by the pipeline, the reference builder and the dashboard, by hand."""
import numpy as np
import pandas as pd
import pytest

from hdbcp import pipeline, reference


def test_sods_between_and_labels():
    assert pipeline.sods_between(0, 6, 30) == list(range(12))            # 00:00 ... 05:30
    assert pipeline.sods_between(12, 14, 30) == [24, 25, 26, 27]
    assert pipeline.sods_between(9, 17, 60) == list(range(9, 17))
    assert pipeline.sod_label(0, 30) == "00:00" and pipeline.sod_label(27, 30) == "13:30"
    assert pipeline.sod_label(47, 30) == "23:30"


def test_frozen_by_area():
    health = pd.DataFrame({"health": ["frozen_count"] * 3 + ["healthy"] * 2 + ["frozen_count"] + ["healthy"] * 3 + ["dead"]},
                          index=[f"A{i}" for i in range(5)] + [f"B{i}" for i in range(5)])
    master = pd.DataFrame({"carpark": list(health.index) + ["C0"], "planning_area": ["NORTH"] * 5 + ["SOUTH"] * 5 + ["EAST"]})
    out = pipeline.frozen_by_area(health, master, min_carparks=5, top=2)
    # NORTH 3 of 5 frozen, SOUTH 1 of 5 (a dead feed is not a frozen counter), EAST has too few car parks
    assert out == [{"planning_area": "NORTH", "carparks": 5, "frozen": 3, "frozen_share": 0.6},
                   {"planning_area": "SOUTH", "carparks": 5, "frozen": 1, "frozen_share": 0.2}]
    assert pipeline.frozen_by_area(health, master, min_carparks=6) == []


def test_rounding_for_json():
    out = pipeline._r({"a": [1.23456789, np.float64(2.0), float("nan")], "b": np.int64(3), "c": pd.Timestamp("2026-11-09")})
    assert out == {"a": [1.234568, 2.0, None], "b": 3, "c": "2026-11-09T00:00:00"}


def test_douglas_peucker_simplify():
    # a square traced with an extra point 0.001 off the bottom edge and one exactly on it
    pts = [(0, 0), (0.5, 0.001), (1, 0), (1, 1), (0.5, 1.0), (0, 1), (0, 0)]
    assert reference.simplify(pts, 0.01) == [(0, 0), (1, 0), (1, 1), (0, 1), (0, 0)]
    assert reference.simplify(pts, 0.0001) == [(0, 0), (0.5, 0.001), (1, 0), (1, 1), (0, 1), (0, 0)]
    assert reference.simplify([(0, 0), (1, 1)], 1.0) == [(0, 0), (1, 1)]


def test_outlines_keep_every_part_and_round():
    gj = {"features": [
        {"properties": {"PLN_AREA_N": "SQ"}, "geometry": {"type": "Polygon", "coordinates": [
            [[103.800001234, 1.3], [103.9, 1.3], [103.9, 1.4], [103.8, 1.4], [103.800001234, 1.3]]]}},
        {"properties": {"PLN_AREA_N": "TWO"}, "geometry": {"type": "MultiPolygon", "coordinates": [
            [[[0, 0], [1, 0], [1, 1], [0, 0]]], [[[5, 5], [6, 5], [6, 6], [5, 5]]]]}}]}
    out = reference.outlines(gj, 0.001)
    assert out["SQ"] == [[[103.8, 1.3], [103.9, 1.3], [103.9, 1.4], [103.8, 1.4], [103.8, 1.3]]]
    assert len(out["TWO"]) == 2

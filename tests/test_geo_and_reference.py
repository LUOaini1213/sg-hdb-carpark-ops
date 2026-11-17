"""Coordinates, point-in-polygon, distances and the reference-table helpers, by hand.

SVY21 hand checks: at the projection origin the grid and geographic coordinates are the
defining constants. Near latitude 1.367 deg one degree of latitude is 110,575 m (meridian
radius M = a(1-e^2)/(1-e^2 sin^2 phi)^1.5 = 6,335,476 m, times pi/180) and one degree of
longitude is 111,289 m (N cos phi = 6,376,335 m, times pi/180). So 1 km north adds 0.0090436 deg
of latitude and 1 km east adds 0.0089856 deg of longitude. For ACB (Albert Centre) the grid
offsets from the origin are -7,254.08 m north and +2,313.15 m east, i.e. about -0.065603 deg and
+0.020785 deg (using the local degree lengths at latitude 1.30 deg).
"""
import json

import numpy as np
import pandas as pd
import pytest

from conftest import FIXTURES
from hdbcp import geo, reference, svy21


def test_svy21_origin_and_local_scale():
    lat, lon = svy21.to_latlon(38744.572, 28001.642)
    assert lat == pytest.approx(1.366666, abs=1e-9) and lon == pytest.approx(103.833333, abs=1e-9)
    lat_n, lon_n = svy21.to_latlon(38744.572 + 1000, 28001.642)
    assert lat_n - 1.366666 == pytest.approx(0.0090436, abs=2e-7) and lon_n == pytest.approx(103.833333, abs=1e-9)
    lat_e, lon_e = svy21.to_latlon(38744.572, 28001.642 + 1000)
    assert lon_e - 103.833333 == pytest.approx(0.0089856, abs=2e-7)
    assert lat_e == pytest.approx(1.366666, abs=1e-6)       # convergence at 1 km is negligible


def test_svy21_albert_centre():
    lat, lon = svy21.to_latlon(31490.4942, 30314.7936)
    assert lat == pytest.approx(1.366666 - 0.065603, abs=2e-5)
    assert lon == pytest.approx(103.833333 + 0.020785, abs=2e-5)


def test_svy21_meridian_arc_at_equator_and_one_degree():
    assert svy21.meridian_arc(0.0) == 0.0
    # meridian arc from 0 to 1 deg on WGS84 is 110,574.4 m (textbook value)
    assert svy21.meridian_arc(1.0) == pytest.approx(110574.4, abs=0.5)


def test_point_in_polygon_with_hole_and_multipolygon():
    gj = json.loads((FIXTURES / "areas.geojson").read_text(encoding="utf-8"))
    pts_lon = [103.81, 103.825, 103.92, 103.62, 103.70, 103.85 + 1e-9]
    pts_lat = [1.31, 1.325, 1.31, 1.41, 1.31, 1.31]
    got = geo.assign_areas(pts_lon, pts_lat, gj["features"], "PLN_AREA_N")
    # inside A; inside A's hole; inside B part 1; inside B part 2; outside both; just east of A
    assert got == ["AREA A", None, "AREA B", "AREA B", None, None]
    ring = [[0, 0], [2, 0], [2, 2], [0, 2], [0, 0]]
    assert geo.point_in_ring(1, 1, ring) and not geo.point_in_ring(3, 1, ring) and not geo.point_in_ring(1, -1, ring)
    with pytest.raises(ValueError):
        geo.point_in_geometry(0, 0, {"type": "LineString", "coordinates": []})


def test_haversine_and_counts():
    # one degree along the equator on a sphere of radius 6,371,008.8 m = 111,195.08 m
    assert float(geo.haversine_m(0.0, 0.0, 0.0, 1.0)) == pytest.approx(111195.08, abs=0.05)
    # sites at the origin and 1 deg north; points 50 m, 150 m and 1 km east of the first site
    m_per_deg = 111195.08
    pt_lon = np.array([50, 150, 1000]) / m_per_deg
    pt_lat = np.zeros(3)
    c = geo.count_within([0.0, 1.0], [0.0, 0.0], pt_lat, pt_lon, 100)
    assert c.tolist() == [1, 0]
    assert geo.count_within([0.0], [0.0], pt_lat, pt_lon, 200).tolist() == [2]
    assert geo.count_within([0.0], [0.0], pt_lat, pt_lon, 200, weights=[2, 3, 4]).tolist() == [5]
    assert geo.nearest_m([0.0], [0.0], pt_lat, pt_lon)[0] == pytest.approx(50, abs=0.01)


def test_master_helpers(tmp_path):
    m = reference.read_master(FIXTURES / "master_small.csv")
    assert list(m["carpark"]) == ["ACB", "ORIG", "CPN1"]
    m = reference.add_coordinates(m)
    assert m.loc[1, "lat"] == pytest.approx(1.366666, abs=1e-6) and m.loc[1, "lon"] == pytest.approx(103.833333, abs=1e-6)
    # CPN1 is 1 km east of the origin
    assert m.loc[2, "lon"] - m.loc[1, "lon"] == pytest.approx(0.0089856, abs=2e-6)
    gj = {"type": "FeatureCollection", "features": [{"type": "Feature",
          "properties": {"PLN_AREA_N": "BOX", "REGION_N": "R"},
          "geometry": {"type": "Polygon", "coordinates": [[[103.8, 1.36], [103.84, 1.36], [103.84, 1.37], [103.8, 1.37], [103.8, 1.36]]]}}]}
    m = reference.add_planning_area(m, gj)
    assert m["planning_area"].isna().tolist() == [True, False, True]
    assert m.loc[1, "planning_area"] == "BOX" and m.loc[1, "region"] == "R"
    bad = tmp_path / "master_missing_column.csv"
    pd.read_csv(FIXTURES / "master_small.csv").drop(columns=["gantry_height"]).to_csv(bad, index=False)
    with pytest.raises(ValueError, match="gantry_height"):
        reference.read_master(bad)


def test_ev_near_and_address_check():
    master = pd.DataFrame({"carpark": ["M1", "M2"], "address": ["BLK 1A TEST ROAD", "BLK 9 OTHER ST"],
                           "lat": [1.30, 1.40], "lon": [103.80, 103.80]})
    d = 1 / 111195.08                          # one metre in degrees of latitude (spherical)
    ev = pd.DataFrame({"lat": [1.30 + 10 * d, 1.30 + 120 * d, 1.40 + 30 * d], "lon": [103.80, 103.80, 103.80],
                       "block": ["1A", "1A", "77"], "street": ["TEST ROAD", "TEST ROAD", "OTHER ST"],
                       "building": ["MULTI STOREY CAR PARK", "MULTI STOREY CAR PARK", ""]})
    out = reference.ev_near(master, ev, [50, 200])
    assert out["ev_points_50m"].tolist() == [1, 1] and out["ev_points_200m"].tolist() == [2, 1]
    assert out["ev_nearest_m"].tolist() == pytest.approx([10.0, 30.0], abs=0.1)
    chk = reference.ev_address_check(master, ev, 100)
    assert chk["mscp_points"] == 2 and chk["address_matched"] == 2 and chk["matched_carparks"] == 1
    assert chk["share_within_radius"] == 0.5
    assert chk["distance_p50_m"] == pytest.approx(65.0, abs=0.2)
    assert reference.address_key(" 1a ", "test road") == "BLK 1A TEST ROAD"

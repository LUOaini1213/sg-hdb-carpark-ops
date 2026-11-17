"""Small geometry helpers: point in polygon, great-circle distance, nearby counts."""
from __future__ import annotations

import math

import numpy as np

EARTH_RADIUS_M = 6371008.8  # IUGG mean Earth radius


def point_in_ring(x: float, y: float, ring) -> bool:
    """Even-odd ray casting: is (x, y) inside the closed ring [(x0, y0), (x1, y1), ...]?"""
    inside = False
    n = len(ring)
    j = n - 1
    for i in range(n):
        xi, yi = ring[i][0], ring[i][1]
        xj, yj = ring[j][0], ring[j][1]
        if (yi > y) != (yj > y) and x < (xj - xi) * (y - yi) / (yj - yi) + xi:
            inside = not inside
        j = i
    return inside


def point_in_polygon(x: float, y: float, rings) -> bool:
    """GeoJSON polygon: inside the outer ring and not inside any hole."""
    return point_in_ring(x, y, rings[0]) and not any(point_in_ring(x, y, h) for h in rings[1:])


def point_in_geometry(x: float, y: float, geom: dict) -> bool:
    if geom["type"] == "Polygon":
        return point_in_polygon(x, y, geom["coordinates"])
    if geom["type"] == "MultiPolygon":
        return any(point_in_polygon(x, y, p) for p in geom["coordinates"])
    raise ValueError(f"unsupported geometry {geom['type']}")


def _bbox(geom: dict) -> tuple[float, float, float, float]:
    polys = [geom["coordinates"]] if geom["type"] == "Polygon" else geom["coordinates"]
    xs = [p[0] for poly in polys for p in poly[0]]
    ys = [p[1] for poly in polys for p in poly[0]]
    return min(xs), min(ys), max(xs), max(ys)


def assign_areas(lons, lats, features: list[dict], name_key: str) -> list[str | None]:
    """Name of the first feature containing each point (None if outside all of them)."""
    boxes = [(_bbox(f["geometry"]), f) for f in features]
    out = []
    for x, y in zip(lons, lats):
        hit = None
        for (x0, y0, x1, y1), f in boxes:
            if x0 <= x <= x1 and y0 <= y <= y1 and point_in_geometry(x, y, f["geometry"]):
                hit = f["properties"][name_key]
                break
        out.append(hit)
    return out


def haversine_m(lat1, lon1, lat2, lon2):
    """Great-circle distance in metres (numpy-broadcasting)."""
    p1, p2 = np.radians(lat1), np.radians(lat2)
    dp = p2 - p1
    dl = np.radians(lon2) - np.radians(lon1)
    h = np.sin(dp / 2) ** 2 + np.cos(p1) * np.cos(p2) * np.sin(dl / 2) ** 2
    return 2 * EARTH_RADIUS_M * np.arcsin(np.sqrt(h))


def count_within(lat, lon, pt_lat, pt_lon, radius_m: float, weights=None) -> np.ndarray:
    """For each (lat, lon) site, the number (or weighted sum) of points within ``radius_m``."""
    lat, lon = np.asarray(lat, float), np.asarray(lon, float)
    pt_lat, pt_lon = np.asarray(pt_lat, float), np.asarray(pt_lon, float)
    w = np.ones(len(pt_lat)) if weights is None else np.asarray(weights, float)
    out = np.zeros(len(lat))
    for i in range(len(lat)):
        # pre-filter on a box about 1.5x the radius (1 deg latitude ~ 111 km)
        dlat = radius_m * 1.5 / 111000.0
        dlon = dlat / max(math.cos(math.radians(lat[i])), 0.1)
        m = (np.abs(pt_lat - lat[i]) <= dlat) & (np.abs(pt_lon - lon[i]) <= dlon)
        if m.any():
            d = haversine_m(lat[i], lon[i], pt_lat[m], pt_lon[m])
            out[i] = w[m][d <= radius_m].sum()
    return out


def nearest_m(lat, lon, pt_lat, pt_lon) -> np.ndarray:
    """Distance from each site to the nearest point (metres)."""
    lat, lon = np.asarray(lat, float), np.asarray(lon, float)
    pt_lat, pt_lon = np.asarray(pt_lat, float), np.asarray(pt_lon, float)
    return np.array([haversine_m(a, b, pt_lat, pt_lon).min() for a, b in zip(lat, lon)])

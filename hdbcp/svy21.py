"""SVY21 (Singapore's projected grid) to WGS84 latitude/longitude.

Transverse Mercator inverse on the WGS84 ellipsoid with the SVY21 projection constants:
origin 1 deg 22' N, 103 deg 50' E, false northing 38,744.572 m, false easting 28,001.642 m,
scale factor 1. The series expansion is the one SLA publishes for SVY21 (as used by the
widely copied open-source SVY21 converters); accuracy is far below a metre inside Singapore.
"""
from __future__ import annotations

import math

A = 6378137.0
F = 1.0 / 298.257223563
ORIGIN_LAT = 1.366666
ORIGIN_LON = 103.833333
FALSE_N = 38744.572
FALSE_E = 28001.642
K = 1.0

_B = A * (1.0 - F)
_E2 = 2.0 * F - F * F
_E4 = _E2 * _E2
_E6 = _E4 * _E2
_A0 = 1.0 - _E2 / 4.0 - 3.0 * _E4 / 64.0 - 5.0 * _E6 / 256.0
_A2 = 3.0 / 8.0 * (_E2 + _E4 / 4.0 + 15.0 * _E6 / 128.0)
_A4 = 15.0 / 256.0 * (_E4 + 3.0 * _E6 / 4.0)
_A6 = 35.0 * _E6 / 3072.0


def meridian_arc(lat_deg: float) -> float:
    """Length of the meridian from the equator to latitude ``lat_deg`` (metres)."""
    r = math.radians(lat_deg)
    return A * (_A0 * r - _A2 * math.sin(2 * r) + _A4 * math.sin(4 * r) - _A6 * math.sin(6 * r))


def _rho(sin2: float) -> float:
    return A * (1.0 - _E2) / (1.0 - _E2 * sin2) ** 1.5


def _nu(sin2: float) -> float:
    return A / math.sqrt(1.0 - _E2 * sin2)


def to_latlon(northing: float, easting: float) -> tuple[float, float]:
    """Convert SVY21 (northing, easting) in metres to (latitude, longitude) in degrees."""
    n_prime = northing - FALSE_N
    m_prime = meridian_arc(ORIGIN_LAT) + n_prime / K
    n = (A - _B) / (A + _B)
    n2, n3, n4 = n * n, n ** 3, n ** 4
    g = A * (1 - n) * (1 - n2) * (1 + 9 * n2 / 4 + 225 * n4 / 64) * (math.pi / 180)
    sigma = m_prime * math.pi / (180.0 * g)
    lat_p = (sigma + (3 * n / 2 - 27 * n3 / 32) * math.sin(2 * sigma)
             + (21 * n2 / 16 - 55 * n4 / 32) * math.sin(4 * sigma)
             + (151 * n3 / 96) * math.sin(6 * sigma)
             + (1097 * n4 / 512) * math.sin(8 * sigma))
    s2 = math.sin(lat_p) ** 2
    rho_p, nu_p = _rho(s2), _nu(s2)
    psi = nu_p / rho_p
    psi2, psi3, psi4 = psi * psi, psi ** 3, psi ** 4
    sec = 1.0 / math.cos(lat_p)
    t = math.tan(lat_p)
    t2, t4, t6 = t * t, t ** 4, t ** 6
    e_prime = easting - FALSE_E
    x = e_prime / (K * nu_p)
    x3, x5, x7 = x ** 3, x ** 5, x ** 7

    lf = t / (K * rho_p)
    lat = (lat_p
           - lf * (e_prime * x / 2)
           + lf * (e_prime * x3 / 24) * (-4 * psi2 + 9 * psi * (1 - t2) + 12 * t2)
           - lf * (e_prime * x5 / 720) * (8 * psi4 * (11 - 24 * t2) - 12 * psi3 * (21 - 71 * t2)
                                          + 15 * psi2 * (15 - 98 * t2 + 15 * t4) + 180 * psi * (5 * t2 - 3 * t4) + 360 * t4)
           + lf * (e_prime * x7 / 40320) * (1385 - 3633 * t2 + 4095 * t4 + 1575 * t6))
    lon = (math.radians(ORIGIN_LON)
           + x * sec
           - (x3 * sec / 6) * (psi + 2 * t2)
           + (x5 * sec / 120) * (-4 * psi3 * (1 - 6 * t2) + psi2 * (9 - 68 * t2) + 72 * psi * t2 + 24 * t4)
           - (x7 * sec / 5040) * (61 + 662 * t2 + 1320 * t4 + 720 * t6))
    return math.degrees(lat), math.degrees(lon)

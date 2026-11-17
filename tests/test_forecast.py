"""Forecast arithmetic on a three-'day' toy grid (4 slots a day, horizon 1, seasonal lag 4).

Y:  day 1 = 10 20 30 20   day 2 = 12 22 32 22   day 3 (test) = 14 24 34 24
Training slots are days 1-2. Worked by hand:
  profile P by slot of day = 11, 21, 31, 21
  profile change D(t) = P(next slot) - P(this slot) = +10, +10, -10, -10 (repeating)
  training pairs t = 0..6: dy = 10 10 -10 -8 10 10 -10, dp = 10 10 -10 -10 10 10 -10
  alpha = sum(dy*dp) / sum(dp^2) = 680 / 700
  test origins t = 8, 9, 10 -> targets 24, 34, 24
    persistence 14, 24, 34            MAE 10
    seasonal (Y[t-3]) 22, 32, 22      MAE 2
    profile Y + alpha*D: 14 + 10a, 24 + 10a, 34 - 10a   MAE 10 - 10a = 0.2857...
"""
import numpy as np
import pandas as pd
import pytest

from hdbcp import forecast

Y = np.array([10, 20, 30, 20, 12, 22, 32, 22, 14, 24, 34, 24], dtype=float).reshape(-1, 1)
DAY = np.zeros(12, dtype=int)
SOD = np.tile(np.arange(4), 3)
TRAIN = np.arange(12) < 8
H, WEEK = 1, 4
CAP = np.array([100.0])
ALPHA = 680 / 700


def fitted(Yin=Y):
    P = forecast.fit_profile(Yin, DAY, SOD, TRAIN, 1, 4)
    D = forecast.profile_delta(P, DAY, SOD, H)
    a = forecast.fit_alpha(Yin, D, forecast.origins_within(TRAIN, H), H)
    return P, D, a


def test_profile_delta_and_alpha():
    P, D, a = fitted()
    assert P[0, :, 0].tolist() == [11, 21, 31, 21]
    assert D[:11, 0].tolist() == [10, 10, -10, -10] * 2 + [10, 10, -10]
    assert np.isnan(D[11, 0])
    assert a == pytest.approx(ALPHA)


def test_origin_masks():
    assert np.flatnonzero(forecast.origins_within(TRAIN, H)).tolist() == [0, 1, 2, 3, 4, 5, 6]
    assert np.flatnonzero(forecast.origins_after(TRAIN, H)).tolist() == [8, 9, 10]
    assert np.flatnonzero(forecast.origins_within(TRAIN, 2)).tolist() == [0, 1, 2, 3, 4, 5]


def test_no_leakage_from_the_test_period():
    P1, D1, a1 = fitted()
    leaky = Y.copy()
    leaky[8:] = 999.0                         # rewrite every test value
    P2, D2, a2 = fitted(leaky)
    assert np.array_equal(P1, P2) and a1 == a2


def test_predictions_and_metrics_by_hand():
    P, D, a = fitted()
    preds = forecast.predictions(Y, D, a, H, WEEK, CAP)
    rows = [8, 9, 10]
    assert preds["persistence"][rows, 0].tolist() == [14, 24, 34]
    assert preds["seasonal_naive"][rows, 0].tolist() == [22, 32, 22]
    assert preds["profile_delta"][rows, 0] == pytest.approx([14 + 10 * ALPHA, 24 + 10 * ALPHA, 34 - 10 * ALPHA])
    y = forecast.targets(Y, H)
    assert y[rows, 0].tolist() == [24, 34, 24] and np.isnan(y[11, 0])
    m, mask = forecast.evaluate(y, preds, forecast.origins_after(TRAIN, H), CAP)
    assert m["n_pairs"] == 3 and np.flatnonzero(mask[:, 0]).tolist() == rows
    assert m["persistence"]["mae"] == pytest.approx(10)
    assert m["seasonal_naive"]["mae"] == pytest.approx(2)
    assert m["profile_delta"]["mae"] == pytest.approx(10 - 10 * ALPHA)
    assert m["persistence"]["rmse"] == pytest.approx(10)
    assert m["persistence"]["bias"] == pytest.approx((-10 - 10 + 10) / 3)
    assert m["persistence"]["mae_share_of_capacity"] == pytest.approx(0.10)
    assert m["seasonal_naive"]["within_5_lots"] == 1.0 and m["persistence"]["within_5_lots"] == 0.0
    assert forecast.skill(m["profile_delta"]["mae"], m["persistence"]["mae"]) == pytest.approx(ALPHA)


def test_missing_values_are_dropped_for_every_model_alike():
    Yg = Y.copy()
    Yg[5, 0] = np.nan                         # seasonal source for origin 8 disappears
    P, D, a = fitted(Yg)
    preds = forecast.predictions(Yg, D, a, H, WEEK, CAP)
    m, mask = forecast.evaluate(forecast.targets(Yg, H), preds, forecast.origins_after(TRAIN, H), CAP)
    assert m["n_pairs"] == 2 and np.flatnonzero(mask[:, 0]).tolist() == [9, 10]


def test_clipping_and_missing_profile():
    D = np.full((3, 2), np.nan)
    D[0] = [50.0, -50.0]
    Yc = np.array([[90.0, 10.0], [0.0, 0.0], [0.0, 0.0]])
    p = forecast.predictions(Yc, D, 1.0, 1, 2, np.array([100.0, 60.0]))["profile_delta"]
    assert p[0].tolist() == [100.0, 0.0]          # clipped to [0, capacity]
    D2 = np.full((3, 1), np.nan)
    p2 = forecast.predictions(Yc[:, :1], D2, 1.0, 1, 2, np.array([100.0]))["profile_delta"]
    assert p2[0, 0] == 90.0                       # no profile -> persistence


def test_fit_profile_min_obs_and_build_matrix():
    Yn = np.array([[1.0], [np.nan], [3.0], [5.0]])
    P = forecast.fit_profile(Yn, np.zeros(4, int), np.array([0, 1, 0, 1]), np.ones(4, bool), 1, 2, min_obs=2)
    assert P[0, 0, 0] == 2.0 and np.isnan(P[0, 1, 0])     # slot 1 has one valid value only
    df = pd.DataFrame({"slot": pd.to_datetime(["2026-01-01 00:00", "2026-01-01 00:30"]), "carpark": ["A", "B"],
                       "avail": [5.0, 7.0]})
    M = forecast.build_matrix(df, pd.DatetimeIndex(pd.to_datetime(["2026-01-01 00:00", "2026-01-01 00:30"])), ["B", "A", "Z"])
    assert np.isnan(M[0, 0]) and M[0, 1] == 5.0 and M[1, 0] == 7.0 and np.isnan(M[:, 2]).all()


def test_mae_by_group():
    P, D, a = fitted()
    preds = forecast.predictions(Y, D, a, H, WEEK, CAP)
    y = forecast.targets(Y, H)
    _, mask = forecast.evaluate(y, preds, forecast.origins_after(TRAIN, H), CAP)
    g = forecast.mae_by_group(y, preds, mask, np.array(["x"] * 9 + ["y"] * 3))
    assert g.loc["x", "persistence"] == 10 and g.loc["x", "n_pairs"] == 1     # origin 8
    assert g.loc["y", "seasonal_naive"] == 2 and g.loc["y", "n_pairs"] == 2   # origins 9, 10


def test_evaluate_uses_the_mean_of_absolute_errors():
    # added in review 2026-11-18: unequal errors, so the mean (4.0) and the median (2.5) differ
    y = np.array([[0.0], [0.0], [0.0], [0.0], [np.nan]])
    preds = {"m": np.array([[1.0], [-3.0], [2.0], [10.0], [np.nan]])}
    origins = np.array([True, True, True, True, False])
    m, _ = forecast.evaluate(y, preds, origins, np.array([100.0]))
    assert m["n_pairs"] == 4
    assert m["m"]["mae"] == pytest.approx(4.0)
    assert m["m"]["rmse"] == pytest.approx(np.sqrt(114 / 4))
    assert m["m"]["bias"] == pytest.approx(2.5)
    assert m["m"]["within_5_lots"] == pytest.approx(0.75)


def test_seasonal_naive_starts_exactly_one_week_back():
    # added in review 2026-11-18: origin t = WEEK - H is the first with a value one week earlier
    P, D, a = fitted()
    s = forecast.predictions(Y, D, a, H, WEEK, CAP)["seasonal_naive"][:, 0]
    assert np.isnan(s[WEEK - H - 1]) and s[WEEK - H] == Y[0, 0]

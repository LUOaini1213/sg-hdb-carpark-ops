"""Alert episodes, the back-test and ticket load, by hand."""
import pandas as pd
import pytest

from hdbcp import runbook


def test_episodes_need_enough_consecutive_breaches():
    b = [0, 1, 1, 0, 1, 1, 1, 0, 1, 1, 1, 1]
    assert runbook.episodes(b, 3) == [(4, 6), (8, 11)]       # the run at the very end counts too
    assert runbook.episodes(b, 2) == [(1, 2), (4, 6), (8, 11)]
    assert runbook.episodes(b, 5) == []
    assert runbook.episodes([], 1) == []


def snap():
    return pd.DataFrame({
        "slot": pd.date_range("2026-11-01 00:00", periods=6, freq="30min"),
        "carparks_reporting": [100, 100, 0, None, 100, 100],
        "eps_master_present": [95, 89, 0, None, 89, 89],
        "stale_share": [0.01, 0.06, 0.07, 0.08, 0.06, 0.01],
        "flatline_share": [0.1] * 6,
        "lag_p95_min": [10, 61, 59, 70, 80, 90],
    })


def test_conditions():
    s = snap()
    assert runbook.condition(s, {"metric": "missing_snapshot"}, 100).tolist() == [False, False, True, True, False, False]
    # completeness 0.95, 0.89, 0, NaN, 0.89, 0.89 against 0.9
    assert runbook.condition(s, {"metric": "completeness", "below": 0.9}, 100).fillna(False).tolist() == \
        [False, True, True, False, True, True]
    assert runbook.condition(s, {"metric": "stale_share", "above": 0.05}, 100).tolist() == [False, True, True, True, True, False]
    assert runbook.condition(s, {"metric": "lag_p95_min", "above": 60}, 100).tolist() == [False, True, False, True, True, True]
    with pytest.raises(ValueError):
        runbook.condition(s, {"metric": "nope"}, 100)


def test_backtest():
    alerts = {"stale": {"severity": "P2", "metric": "stale_share", "above": 0.05, "consecutive": 3},
              "lag": {"severity": "P3", "metric": "lag_p95_min", "above": 60, "consecutive": 3}}
    out = runbook.backtest(snap(), alerts, 100, 30)
    assert out["stale"]["breaching_snapshots"] == 4 and out["stale"]["episodes"] == 1
    assert out["stale"]["longest_episode_hours"] == 2.0                  # four half-hour polls
    assert out["stale"]["first_episodes"] == [{"start": "2026-11-01T00:30:00", "end": "2026-11-01T02:00:00"}]
    assert out["lag"]["breaching_snapshots"] == 4 and out["lag"]["episodes"] == 1       # slots 3-5; slot 1 alone is too short
    assert out["lag"]["longest_episode_hours"] == 1.5


def test_ticket_load():
    health = pd.DataFrame({"carpark": list("ABCDE"),
                           "health": ["healthy", "frozen_count", "frozen_count", "dead", "healthy"]})
    w0 = "2026-10-19T00:00:00"
    ep = pd.DataFrame({"carpark": ["B", "B", "C", "E", "E", "F"],
                       "start": ["2026-10-19 00:00", "2026-10-25 00:00", "2026-10-27 10:00", "2026-11-03 00:00",
                                 "2026-11-10 00:00", "2026-10-19 00:00"]})
    t = runbook.ticket_load(health, ep, w0, 28)
    assert t["flagged_in_window"] == 3 and t["flagged_by_class"] == {"frozen_count": 2, "dead": 1}
    assert t["episodes"] == 6 and t["episodes_running_at_start"] == 2 and t["episodes_started_in_window"] == 4
    assert t["carparks_flat_at_start"] == 2                              # B and F
    assert t["recurrences"] == 1                                         # B again
    # first-time faults: C in week 2 (day 8), E in week 3 (day 15; its second episode is not counted again)
    assert t["first_time_faulty_carparks"] == 2 and t["first_time_faulty_by_week"] == [0, 1, 1, 0]
    assert t["first_time_faulty_per_week_after_first"] == pytest.approx(2 / 3)

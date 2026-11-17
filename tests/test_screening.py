"""Screening arithmetic: percentile ranks, weighting, ranking, sensitivity, by hand."""
import numpy as np
import pandas as pd
import pytest

from hdbcp import screening


def test_percentile_rank_with_ties_and_direction():
    # ranks 1, 2.5, 2.5, 4 -> (r - 1) / 3
    assert screening.percentile_rank([10, 20, 20, 40]).tolist() == [0.0, 0.5, 0.5, 1.0]
    assert screening.percentile_rank([10, 20, 20, 40], higher_is_better=False).tolist() == [1.0, 0.5, 0.5, 0.0]
    assert screening.percentile_rank([5]).tolist() == [1.0]


def test_criteria_matrix_and_weighted_score():
    df = pd.DataFrame({"a": [1, 2, 3], "b": [30, 20, 10]})
    crit = {"A": {"column": "a", "higher_is_better": True}, "B": {"column": "b", "higher_is_better": False}}
    M = screening.criteria_matrix(df, crit)
    assert M.tolist() == [[0.0, 0.0], [0.5, 0.5], [1.0, 1.0]]
    # weights are normalised: (3, 1) behaves like (0.75, 0.25)
    s = screening.weighted_score(np.array([[1.0, 0.0], [0.0, 1.0]]), [3, 1])
    assert s.tolist() == [0.75, 0.25]


def test_ranks_break_ties_by_id():
    assert screening.ranks([0.2, 0.9, 0.2, 0.5], ["B", "A", "A2", "C"]).tolist() == [4, 1, 3, 2]


def test_random_weights_dominance_and_reproducibility():
    # site X is best on every criterion, Z worst on every criterion
    M = np.array([[1.0, 1.0, 1.0], [0.5, 0.0, 1.0], [0.0, 0.0, 0.0], [0.5, 1.0, 0.0]])
    ids = ["X", "Y", "Z", "W"]
    r1 = screening.random_weight_ranks(M, ids, n_draws=500, seed=1, top_n=1)
    r2 = screening.random_weight_ranks(M, ids, n_draws=500, seed=1, top_n=1)
    assert r1["top_share"].tolist() == [1.0, 0.0, 0.0, 0.0]
    assert r1["rank_p5"][0] == 1 and r1["rank_p95"][2] == 4 and r1["rank_p5"][2] == 4
    assert np.array_equal(r1["rank_p50"], r2["rank_p50"])
    # Y and W trade places depending on the weights, so each spends time at rank 2 and 3
    r3 = screening.random_weight_ranks(M, ids, n_draws=2000, seed=3, top_n=2)
    assert 0.2 < r3["top_share"][1] < 0.8 and 0.2 < r3["top_share"][3] < 0.8
    assert r3["top_share"][1] + r3["top_share"][3] == pytest.approx(1.0)


def test_random_weight_ties_follow_ids():
    M = np.array([[0.5, 0.5], [0.5, 0.5]])
    r = screening.random_weight_ranks(M, ["B", "A"], n_draws=50, seed=0, top_n=1)
    assert r["top_share"].tolist() == [0.0, 1.0]


def test_one_at_a_time():
    M = np.array([[1.0, 0.0], [0.0, 1.0], [0.4, 0.4]])
    ids = ["P", "Q", "R"]
    out = screening.one_at_a_time(M, ids, {"c1": 0.6, "c2": 0.4}, factor=0.6, top_n=1)
    # base: P 0.6, Q 0.4, R 0.4 -> P on top.
    # c1 x1.6: P 0.96/1.36 = 0.71 stays.  c1 x0.4: weights .24/.4 -> Q 0.625 beats P 0.375.
    # c2 x1.6: weights .6/.64 -> Q 0.516 beats P 0.484.  c2 x0.4: P 0.6/0.76 = 0.79 stays.  R is 0.4 throughout.
    by = {(o["criterion"], o["direction"]): o["kept_in_top"] for o in out}
    assert by == {("c1", "up"): 1, ("c1", "down"): 0, ("c2", "up"): 0, ("c2", "down"): 1}


def test_jaccard():
    assert screening.jaccard(["a", "b"], ["b", "c"]) == pytest.approx(1 / 3)
    assert screening.jaccard([], []) == 1.0

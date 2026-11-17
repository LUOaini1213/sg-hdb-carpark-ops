"""Multi-criteria screening of car parks (e.g. for EV-charger siting), with weight sensitivity.

Each criterion is turned into a percentile rank in [0, 1] (ties share the average rank; a
'lower is better' criterion is reversed), the ranks are combined with normalised weights, and
car parks are ranked 1 = best. Robustness is shown three ways: alternative weight presets,
random weights drawn uniformly from the simplex, and one-at-a-time weight changes.
"""
from __future__ import annotations

import numpy as np
import pandas as pd


def percentile_rank(values, higher_is_better: bool = True) -> np.ndarray:
    """(average rank - 1) / (n - 1): 0 for the worst value, 1 for the best."""
    v = np.asarray(values, dtype=float)
    n = len(v)
    if n == 1:
        return np.array([1.0])
    s = pd.Series(v if higher_is_better else -v)
    return ((s.rank(method="average") - 1.0) / (n - 1.0)).to_numpy()


def criteria_matrix(df: pd.DataFrame, criteria: dict) -> np.ndarray:
    """Columns in the order of ``criteria`` ({name: {"column": ..., "higher_is_better": bool}})."""
    cols = [percentile_rank(df[c["column"]], c["higher_is_better"]) for c in criteria.values()]
    return np.column_stack(cols)


def weighted_score(matrix: np.ndarray, weights) -> np.ndarray:
    w = np.asarray(weights, dtype=float)
    return matrix @ (w / w.sum())


def ranks(scores, ids) -> np.ndarray:
    """1 = highest score; ties broken by id so the order is reproducible."""
    order = sorted(range(len(scores)), key=lambda i: (-scores[i], str(ids[i])))
    r = np.empty(len(scores), dtype=int)
    for pos, i in enumerate(order, 1):
        r[i] = pos
    return r


def random_weight_ranks(matrix: np.ndarray, ids, n_draws: int, seed: int, top_n: int) -> dict:
    """Rank distribution when weights are drawn uniformly from the simplex (Dirichlet(1,...,1))."""
    rng = np.random.default_rng(seed)
    k = matrix.shape[1]
    w = rng.dirichlet(np.ones(k), size=n_draws)
    scores = matrix @ w.T                       # (n_sites, n_draws)
    # rank 1 = best; ties by id via a tiny id-order offset that cannot change a real ordering
    tie = np.argsort(np.argsort(np.asarray([str(i) for i in ids]))) * 1e-12
    order = np.argsort(-(scores - tie[:, None]), axis=0, kind="stable")
    rk = np.empty_like(order)
    rk[order, np.arange(n_draws)] = np.arange(1, len(ids) + 1)[:, None]
    return {"top_share": (rk <= top_n).mean(axis=1),
            "rank_p5": np.percentile(rk, 5, axis=1), "rank_p50": np.percentile(rk, 50, axis=1),
            "rank_p95": np.percentile(rk, 95, axis=1)}


def one_at_a_time(matrix: np.ndarray, ids, weights: dict, factor: float, top_n: int) -> list[dict]:
    """Scale each weight up and down by ``factor`` and report how many of the base top-N stay."""
    names = list(weights)
    base_w = np.array([weights[n] for n in names], dtype=float)
    base_top = set(np.asarray(ids)[ranks(weighted_score(matrix, base_w), ids) <= top_n])
    out = []
    for j, name in enumerate(names):
        for direction, mult in (("up", 1.0 + factor), ("down", 1.0 - factor)):
            w = base_w.copy()
            w[j] = w[j] * mult
            top = set(np.asarray(ids)[ranks(weighted_score(matrix, w), ids) <= top_n])
            out.append({"criterion": name, "direction": direction, "kept_in_top": len(top & base_top)})
    return out


def jaccard(a, b) -> float:
    a, b = set(a), set(b)
    return len(a & b) / len(a | b) if a | b else 1.0

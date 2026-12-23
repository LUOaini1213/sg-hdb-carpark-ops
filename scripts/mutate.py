"""Plant bugs in the core logic one at a time and check that the test suite notices each one.

Usage: python scripts/mutate.py --record first|final|ci [--require-all]
The golden test (committed results against a fresh run) is excluded, so a kill has to come from a
behavioural test with hand-worked expectations. Every file is restored after its mutant has run
(and restored again on exit). Results go to results/mutation.json under the given key. Mutants
judged equivalent (no input can tell them apart) are listed in EQUIVALENT with a reason.
"""
from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "results" / "mutation.json"
PYTEST = [sys.executable, "-m", "pytest", "-q", "-x", "-p", "no:cacheprovider", "-m", "not golden",
          "--deselect", "tests/test_repo.py::test_mutation_record_is_complete"]
FEED, QUAL, UTIL, FC, SCR = "hdbcp/feed.py", "hdbcp/quality.py", "hdbcp/utilisation.py", "hdbcp/forecast.py", "hdbcp/screening.py"
GEO, SVY, RB, REF, PIPE = "hdbcp/geo.py", "hdbcp/svy21.py", "hdbcp/runbook.py", "hdbcp/reference.py", "hdbcp/pipeline.py"
DOCS, BPMN, BACK = "scripts/build_docs.py", "scripts/validate_bpmn.py", "scripts/lint_backlog.py"

MUTANTS = [
    # feed parsing
    (FEED, 'if s.lstrip("-").isdigit():', 'if s.isdigit():'),
    (FEED, 't = t.astimezone(SGT).replace(tzinfo=None)', 't = t.replace(tzinfo=None)'),
    (FEED, 'meta["n_entries"] = len(entries)', 'meta["n_entries"] = len(entries) - 1'),
    # record rules
    (QUAL, 'f["nonpositive_total"] = df["total"] <= 0', 'f["nonpositive_total"] = df["total"] < 0'),
    (QUAL, 'f["available_exceeds_total"] = df["avail"] > df["total"]', 'f["available_exceeds_total"] = df["avail"] >= df["total"]'),
    (QUAL, 'f["stale"] = lag > rules["stale_after_min"]', 'f["stale"] = lag > rules["stale_after_min"] * 2'),
    (QUAL, 'f["dead"] = lag > rules["dead_after_hours"] * 60.0', 'f["dead"] = lag > rules["dead_after_hours"] * 6.0'),
    (QUAL, 'f["future_timestamp"] = lag < -rules["clock_skew_tolerance_min"]', 'f["future_timestamp"] = lag < rules["clock_skew_tolerance_min"]'),
    (QUAL, 'f["unparseable"] = df["total"].isna() | df["avail"].isna() | df["update_ts"].isna()',
     'f["unparseable"] = df["total"].isna() | df["update_ts"].isna()'),
    # flat-lines
    (QUAL, 'key_change = (d["carpark"] != d["carpark"].shift()) | (d["lot_type"] != d["lot_type"].shift())',
     'key_change = (d["carpark"] != d["carpark"].shift())'),
    (QUAL, '/ 60.0 > rules["flatline_max_gap_min"]', '/ 60.0 >= rules["flatline_max_gap_min"]'),
    (QUAL, 'runs = runs[(runs["hours"] >= rules["flatline_min_hours"]) &', 'runs = runs[(runs["hours"] > rules["flatline_min_hours"]) &'),
    (QUAL, '(runs["total"] >= rules["flatline_min_total_lots"])]', '(runs["total"] > rules["flatline_min_total_lots"])]'),
    (QUAL, '"update_advanced": g["update_ts"].nunique() > 1,', '"update_advanced": g["update_ts"].nunique() >= 1,'),
    (QUAL, 'mask.loc[d.index] = ((hours >= rules["flatline_min_hours"])', 'mask.loc[d.index] = ((hours > rules["flatline_min_hours"])'),
    (QUAL, 'return (df["total"] < (1.0 - r) * med)', 'return (df["total"] <= (1.0 - r) * med)'),
    # coverage and health
    (QUAL, 'cls[(h["dead"] > 0.5).to_numpy()] = "dead"', 'cls[(h["dead"] > 0.05).to_numpy()] = "dead"'),
    (QUAL, 'cls[(h["bad_capacity"] > 0.5).to_numpy()] = "invalid_capacity"', 'cls[(h["bad_capacity"] > 1.5).to_numpy()] = "invalid_capacity"'),
    (QUAL, 'often = h["stale"] > rules["often_stale_share"]', 'often = h["dead"] > rules["often_stale_share"]'),
    (QUAL, 'share = d.groupby("carpark")["slot"].nunique() / float(n_snapshots)', 'share = d.groupby("carpark")["slot"].nunique() / float(n_snapshots + 1)'),
    (QUAL, '(share_present < threshold) & (share_present > 0)', '(share_present > threshold) & (share_present > 0)'),
    (QUAL, 'return out[out["n_distinct"] > 1]', 'return out[out["n_distinct"] >= 1]'),
    # utilisation
    (UTIL, 'ok = (total > 0) & (avail >= 0) & (avail <= total)', 'ok = (total > 0) & (avail >= 0)'),
    (UTIL, 'out[ok] = (total[ok] - avail[ok]) / total[ok]', 'out[ok] = avail[ok] / total[ok]'),
    (UTIL, 'weekend = slots.dt.day_of_week >= 5', 'weekend = slots.dt.day_of_week > 5'),
    (UTIL, 'np.where(weekend | ph, "weekend_ph", "weekday")', 'np.where(weekend, "weekend_ph", "weekday")'),
    (UTIL, 'return (h >= start_h) | (h < end_h)', 'return (h >= start_h) & (h < end_h)'),
    (UTIL, 'out["occupancy"] = out["occupied"] / out["lots"]', 'out["occupancy"] = out["occupied"] / out["obs"]'),
    (UTIL, 'night = in_hours(df["slot"], cfg["night_start_h"], cfg["night_end_h"])', 'night = in_hours(df["slot"], cfg["day_start_h"], cfg["day_end_h"])'),
    (UTIL, 'enough = (m["share_valid"] >= cfg["min_valid_share"]) & big', 'enough = (m["share_valid"] > cfg["min_valid_share"]) & big'),
    (UTIL, 'out["underused"] = enough & (m["occ_p95"] < u_p95)', 'out["underused"] = enough & (m["occ_p95"] <= u_p95)'),
    (UTIL, 'big = m["capacity"] >= cfg["min_capacity"]', 'big = m["capacity"] > cfg["min_capacity"]'),
    # forecast
    (FC, 'rows = train & (day_idx == d) & (sod_idx == s)', 'rows = (day_idx == d) & (sod_idx == s)'),
    (FC, 'D[t] = P[day_idx[t + h], sod_idx[t + h]] - P[day_idx[t], sod_idx[t]]', 'D[t] = P[day_idx[t], sod_idx[t]] - P[day_idx[t + h], sod_idx[t + h]]'),
    (FC, 'return float(np.sum(dy[ok] * dp[ok]) / den) if den > 0 else 0.0', 'return 1.0'),
    (FC, 'out[: len(m) - h] = m[: len(m) - h] & m[h:]', 'out[: len(m) - h] = m[: len(m) - h]'),
    (FC, 'seas[tw] = Y[tw + h - week]', 'seas[tw] = Y[tw - week]'),
    (FC, 'prof[t] = np.clip(Y[t] + alpha * delta, 0.0, cap)', 'prof[t] = Y[t] + alpha * delta'),
    (FC, '        ok &= ~np.isnan(p[rows])', '        ok &= True'),
    (FC, 'return 1.0 - model_mae / baseline_mae', 'return model_mae / baseline_mae'),
    # screening
    (SCR, 's.rank(method="average")', 's.rank(method="min")'),
    (SCR, 'pd.Series(v if higher_is_better else -v)', 'pd.Series(v)'),
    (SCR, 'return matrix @ (w / w.sum())', 'return matrix @ w'),
    (SCR, 'key=lambda i: (-scores[i], str(ids[i]))', 'key=lambda i: (scores[i], str(ids[i]))'),
    (SCR, '"top_share": (rk <= top_n).mean(axis=1)', '"top_share": (rk < top_n).mean(axis=1)'),
    (SCR, 'w[j] = w[j] * mult', 'w[j] = mult'),
    (SCR, 'return len(a & b) / len(a | b) if a | b else 1.0', 'return len(a & b) / len(a) if a else 1.0'),
    # geometry and projection
    (GEO, 'if (yi > y) != (yj > y) and x <', 'if (yi > y) == (yj > y) and x <'),
    (GEO, 'return point_in_ring(x, y, rings[0]) and not any(', 'return point_in_ring(x, y, rings[0]) or not any('),
    (GEO, 'return 2 * EARTH_RADIUS_M * np.arcsin(np.sqrt(h))', 'return EARTH_RADIUS_M * np.arcsin(np.sqrt(h))'),
    (GEO, 'out[i] = w[m][d <= radius_m].sum()', 'out[i] = w[m][d <= 0.5 * radius_m].sum()'),
    (SVY, 'n_prime = northing - FALSE_N', 'n_prime = northing - FALSE_E'),
    # runbook
    (RB, 'if i - start >= consecutive:', 'if i - start > consecutive:'),
    (RB, 'return (snap["eps_master_present"] / n_master_eps) < alert["below"]', 'return (snap["eps_master_present"] / n_master_eps) > alert["below"]'),
    (RB, 'recurring = later["carpark"].isin(set(at_start["carpark"]))', 'recurring = later["carpark"].isin(set())'),
    # reference and pipeline helpers
    (REF, 'if idx is not None and best > tol:', 'if idx is not None and best >= 0:'),
    (REF, 'return f"BLK {block.strip().upper()} {street.strip().upper()}"', 'return f"{block.strip().upper()} {street.strip().upper()}"'),
    (PIPE, 'return [s for s in range(24 * 60 // step) if start_h <= s * step / 60.0 < end_h]',
     'return [s for s in range(24 * 60 // step) if start_h <= s * step / 60.0 <= end_h]'),
    (PIPE, 't["frozen_share"] = t["frozen"] / t["carparks"]', 't["frozen_share"] = t["frozen"] / len(t)'),
    # document builder and validators
    (DOCS, 'return f"{v * 100:.{int(fmt[3:])}f}%"', 'return f"{v * 10:.{int(fmt[3:])}f}%"'),
    (DOCS, 'if not target.exists() or target.read_text(encoding="utf-8") != out:', 'if False:'),
    (BPMN, 'if tag == "exclusiveGateway" and len(out_f[nid]) > 1:', 'if tag == "exclusiveGateway" and len(out_f[nid]) > 5:'),
    (BPMN, 'if pool_of.get(s) is not None and pool_of.get(s) == pool_of.get(t):', 'if False:'),
    (BACK, 'if s["estimate"]["points"] >= 13 and inv["small"]["ok"]:', 'if s["estimate"]["points"] > 13 and inv["small"]["ok"]:'),
    (BACK, 'if same_release_dep and inv["independent"]["ok"]:', 'if False:'),
    # added in review (2026-11-18): independent mutants the suite first missed, each now caught by a new test
    (QUAL, 'f["stale"] = lag > rules["stale_after_min"]', 'f["stale"] = lag >= rules["stale_after_min"]'),
    (UTIL, '"share_full": g["avail"].apply(lambda s: float((s == 0).mean())),',
     '"share_full": g["avail"].apply(lambda s: float((s <= 1).mean())),'),
    (UTIL, 'out["occupancy"] = out["occupied"] / out["lots"]', 'out["occupancy"] = out["occupied"] / out["lots"].mean()'),
    (FC, '"mae": float(np.mean(np.abs(e)))', '"mae": float(np.median(np.abs(e)))'),
    (FC, 'tw = t[t + h - week >= 0]', 'tw = t[t + h - week > 0]'),
    # added in review (2026-12-23) with the car parks that may be full rather than frozen
    (QUAL, '(runs["hours"] < window_hours)', '(runs["hours"] <= window_hours)'),
    (QUAL, 'by_cp = ok.groupby(runs["carpark"]).all()', 'by_cp = ok.groupby(runs["carpark"]).any()'),
]

# (mutant id, reason) for mutants no test can kill because they do not change behaviour
EQUIVALENT: list[tuple[int, str]] = []


def run_tests() -> bool:
    return subprocess.run(PYTEST, cwd=ROOT, capture_output=True).returncode == 0


def count_tests() -> int:
    out = subprocess.run([sys.executable, "-m", "pytest", "--collect-only", "-q", "-p", "no:cacheprovider"],
                         cwd=ROOT, capture_output=True, text=True).stdout
    m = re.search(r"(\d+) tests? collected", out)
    return int(m.group(1)) if m else 0


def main(argv: list[str]) -> int:
    key = argv[argv.index("--record") + 1] if "--record" in argv else "final"
    originals = {}
    for rel, old, _ in MUTANTS:
        text = (ROOT / rel).read_bytes().decode("utf-8")
        if text.count(old) != 1:
            print(f"pattern not unique in {rel}: {old[:70]}")
            return 2
        originals[rel] = (ROOT / rel).read_bytes()
    if not run_tests():
        print("suite fails on unmutated code; aborting")
        return 2
    survivors = []
    try:
        for i, (rel, old, new) in enumerate(MUTANTS, 1):
            path = ROOT / rel
            src = originals[rel]
            try:
                path.write_bytes(src.decode("utf-8").replace(old, new).encode("utf-8"))
                killed = not run_tests()
            finally:
                path.write_bytes(src)
            print(f"mutant {i:2d} {'killed ' if killed else 'SURVIVED'} {rel}: {new.strip()[:70]}", flush=True)
            if not killed:
                survivors.append({"id": i, "file": rel, "original": old.strip(), "mutation": new.strip()})
    finally:
        for rel, src in originals.items():
            (ROOT / rel).write_bytes(src)
    if not run_tests():
        print("suite fails after restoring files; check the working tree")
        return 2
    data = json.loads(OUT.read_text(encoding="utf-8")) if OUT.exists() else {}
    data["n_mutants"] = len(MUTANTS)
    data["tests_collected"] = count_tests()
    data["equivalent"] = [{"id": i, "reason": r} for i, r in EQUIVALENT]
    data["files"] = sorted({rel for rel, _, _ in MUTANTS})
    data[key] = {"total": len(MUTANTS), "killed": len(MUTANTS) - len(survivors), "survivors": survivors}
    if key != "ci":
        OUT.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8", newline="\n")
    print(f"{key}: killed {len(MUTANTS) - len(survivors)} / {len(MUTANTS)}")
    equivalent_ids = {i for i, _ in EQUIVALENT}
    real = [s for s in survivors if s["id"] not in equivalent_ids]
    return 1 if "--require-all" in argv and real else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

"""Stage 2 (offline): everything that can be rebuilt from the committed derived tables.

  results/screening.json   EV-charger siting screen and its sensitivity (data/derived/screening_scores.csv)
  results/runbook.json     alert back-test and ticket load
  results/process.json     BPMN validation and backlog counts
  results/meta.json        echo of the inputs, provenance counts, sources, KPIs and constants
Runs in CI without the raw cache. Usage: python -m hdbcp.report
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import yaml

from . import config, runbook, screening
from .pipeline import write_csv, write_json


def screening_inputs(cfg: dict, radius_m: int | None = None) -> pd.DataFrame:
    """Eligible car parks with the four criteria columns."""
    sc = cfg["screening"]
    r = radius_m or sc["ev_radius_m"]
    cm = pd.read_csv(config.DERIVED / "carpark_metrics.csv", dtype={"carpark": str}).set_index("carpark")
    ref = pd.read_csv(config.REFERENCE / "carparks.csv", dtype={"carpark": str}).set_index("carpark")
    df = cm.join(ref[[f"ev_points_{x}m" for x in sorted({sc['ev_radius_m'], *sc['ev_radius_sensitivity_m']})] + ["ev_nearest_m"]])
    ok = ((df["type_of_parking_system"] == "ELECTRONIC PARKING") & (df["health"] == "healthy")
          & df["status"].isin(["normal", "saturated", "underused"]) & df["night_occ"].notna() & df["night_occ_p90"].notna())
    df = df[ok].copy()
    df["overnight_cars"] = df["capacity"] * df["night_occ"]
    df = df[df["overnight_cars"] > 0]
    df["night_headroom_lots"] = df["capacity"] * (1.0 - df["night_occ_p90"])
    df["ev_points"] = df[f"ev_points_{r}m"]
    df["ev_points_per_100_overnight"] = df["ev_points"] / df["overnight_cars"] * 100.0
    df["type_suitability"] = df["car_park_type"].map(sc["type_suitability"]).fillna(0.0)
    return df.sort_index()


def run() -> dict:
    cfg = config.analysis()
    sc = cfg["screening"]
    crit = sc["criteria"]
    names = list(crit)
    df = screening_inputs(cfg)
    ids = list(df.index)
    M = screening.criteria_matrix(df, crit)
    w = [sc["weights"][n] for n in names]
    df["score"] = screening.weighted_score(M, w)
    df["rank"] = screening.ranks(df["score"].to_numpy(), ids)
    for pname, pw in sc["presets"].items():
        df[f"rank_{pname}"] = screening.ranks(screening.weighted_score(M, [pw[n] for n in names]), ids)
    rnd = screening.random_weight_ranks(M, ids, sc["random_draws"], sc["seed"], sc["top_n"])
    df["top_share_random"] = rnd["top_share"]
    df["rank_p5"], df["rank_p50"], df["rank_p95"] = rnd["rank_p5"], rnd["rank_p50"], rnd["rank_p95"]
    top = df[df["rank"] <= sc["top_n"]].sort_values("rank")
    robust = df[df["top_share_random"] >= 0.5].sort_values("top_share_random", ascending=False)

    radius_overlap = {}
    for r in sc["ev_radius_sensitivity_m"]:
        d2 = screening_inputs(cfg, r)
        M2 = screening.criteria_matrix(d2, crit)
        rk2 = screening.ranks(screening.weighted_score(M2, w), list(d2.index))
        top2 = list(np.asarray(d2.index)[rk2 <= sc["top_n"]])
        radius_overlap[str(r)] = {"jaccard_with_base": screening.jaccard(top.index, top2),
                                  "shared_with_base": len(set(top.index) & set(top2))}
    preset_overlap = {p: len(set(top.index) & set(df.index[df[f"rank_{p}"] <= sc["top_n"]])) for p in sc["presets"]}
    oat = screening.one_at_a_time(M, ids, sc["weights"], sc["oat_factor"], sc["top_n"])

    cols = ["address", "planning_area", "car_park_type", "capacity", "night_occ", "overnight_cars", "ev_points",
            "ev_points_per_100_overnight", "night_headroom_lots", "type_suitability", "score", "rank",
            "top_share_random", "rank_p5", "rank_p95"] + [f"rank_{p}" for p in sc["presets"]]
    write_csv(df[cols].sort_values("rank"), "screening_scores.csv", float_format="%.4f")
    res = {
        "name": sc["name"], "eligible": int(len(df)), "top_n": sc["top_n"], "ev_radius_m": sc["ev_radius_m"],
        "weights": sc["weights"], "random_draws": sc["random_draws"], "oat_factor": sc["oat_factor"],
        "eligible_without_points_in_radius": int((df["ev_points"] == 0).sum()),
        "eligible_median_points_per_100_overnight": float(df["ev_points_per_100_overnight"].median()),
        "top": [{"carpark": i, **{k: (None if pd.isna(r[k]) else r[k]) for k in cols}} for i, r in top.iterrows()],
        "top_without_points": int((top["ev_points"] == 0).sum()),
        # how much of the shortlist is simply size: the worst capacity rank in it (1 = most lots)
        "top_capacity_rank_max": int(df["capacity"].rank(ascending=False, method="min")[top.index].max()),
        "top_overnight_cars": float(top["overnight_cars"].sum()),
        "top_planning_areas": top["planning_area"].value_counts().head(5).to_dict(),
        "robust": {"count": int(len(robust)), "carparks": list(robust.index),
                   "in_base_top": int(len(set(robust.index) & set(top.index)))},
        "preset_overlap_with_base_top": preset_overlap,
        "radius_overlap": radius_overlap,
        "one_at_a_time": oat,
        "one_at_a_time_min_kept": int(min(o["kept_in_top"] for o in oat)),
    }
    write_json("screening.json", res)
    return res


def run_runbook() -> dict:
    cfg = config.load_yaml(config.INPUTS / "runbook.yaml")
    dq = json.loads((config.RESULTS / "data_quality.json").read_text(encoding="utf-8"))
    snap = pd.read_csv(config.DERIVED / "snapshot_quality.csv")
    health = pd.read_csv(config.DERIVED / "carpark_feed_health.csv", dtype={"carpark": str})
    ep = pd.read_csv(config.DERIVED / "flatline_episodes.csv", dtype={"carpark": str})
    step = dq["window"]["step_min"]
    alerts = runbook.backtest(snap, cfg["alerts"], dq["coverage"]["master_eps"], step)
    days = dq["window"]["snapshots_expected"] * step / (24 * 60)
    res = {"alerts": alerts, "window_days": days,
           "tickets": runbook.ticket_load(health, ep, dq["window"]["start"], days)}
    write_json("runbook.json", res)
    return res


def run_process() -> dict:
    from scripts import lint_backlog, validate_bpmn
    files = sorted((config.ROOT / "process").glob("*.bpmn"))
    errs = validate_bpmn.validate(files)
    from lxml import etree
    ns = {"bpmn": "http://www.omg.org/spec/BPMN/20100524/MODEL"}
    models = {}
    for f in files:
        root = etree.parse(str(f)).getroot()
        tasks = sum(len(root.findall(f".//bpmn:{t}", ns)) for t in validate_bpmn.NODE_TAGS if t.endswith("Task") or t == "task")
        models[f.stem] = {"tasks": tasks, "gateways": len(root.findall(".//bpmn:exclusiveGateway", ns)),
                          "pools": len(root.findall(".//bpmn:participant", ns)),
                          "annotations": len(root.findall(".//bpmn:textAnnotation", ns))}
    features = lint_backlog.load_features()
    backlog = yaml.safe_load((config.ROOT / "backlog" / "stories.yaml").read_text(encoding="utf-8"))
    lint_errs = lint_backlog.lint(backlog, features)
    scen = lint_backlog.scenario_tags(features)
    runs = 0
    for path, doc in features.items():
        if not path.startswith("features/executable/"):
            continue
        for child in doc["feature"].get("children", []):
            sc = child.get("scenario")
            if sc:
                rows = sum(len(e.get("tableBody", [])) for e in sc.get("examples", []))
                runs += rows if rows else 1
    stories = backlog["stories"]
    res = {
        "bpmn": {"files": len(files), "errors": len(errs), "models": models},
        "backlog": {"stories": len(stories), "epics": len(backlog["epics"]), "lint_errors": len(lint_errs),
                    "points": sum(s["estimate"]["points"] for s in stories),
                    "by_moscow": {m: sum(s["moscow"] == m for s in stories) for m in ("Must", "Should", "Could")},
                    "by_release": {r: sum(s["release"] == r for s in stories) for r in sorted(backlog["meta"]["releases"])},
                    "executable_stories": sum(s["executable"] for s in stories)},
        "scenarios": {"total": len(scen), "executable": sum(p.startswith("features/executable/") for p, _, _ in scen),
                      "spec": sum(p.startswith("features/spec/") for p, _, _ in scen), "executable_runs": runs,
                      "feature_files": len(features)},
    }
    write_json("process.json", res)
    return res


def _resolve(spec: str, results: dict, contract: dict) -> str:
    """'file.json:dotted.path|fmt' or 'contract:dotted.path|fmt' -> formatted text; anything else verbatim."""
    m = re.fullmatch(r"([a-z_]+\.json|contract):([A-Za-z0-9_.]+)\|(pct\d|str)", spec)
    if not m:
        return spec
    src, path, fmt = m.groups()
    data = contract if src == "contract" else results[src]
    for part in path.split("."):
        data = data[part]
    return f"{data * 100:.{int(fmt[3:])}f}%" if fmt.startswith("pct") else str(data)


def run_meta() -> dict:
    results = {p.name: json.loads(p.read_text(encoding="utf-8")) for p in sorted(config.RESULTS.glob("*.json"))}
    contract = config.contract()
    cfg = config.analysis()
    prov = config.load_yaml(config.INPUTS / "provenance.yaml")["items"]
    labels = ["REAL", "DERIVED", "ASSUMPTION", "ILLUSTRATIVE", "SYNTHETIC"]
    srcs = config.load_yaml(config.INPUTS / "sources.yaml")["sources"]
    accessed = results["reference.json"]["accessed"]
    for s in srcs:
        s["accessed"] = accessed.get(s["accessed"], s["accessed"])
    kpis = config.load_yaml(config.INPUTS / "kpis.yaml")["kpis"]
    for k in kpis:
        k["baseline"] = _resolve(k["baseline"], results, contract)
        k["target"] = _resolve(k["target"], results, contract)
    import plotly.offline as po
    from scripts import fetch_availability
    meta = {
        "constants": {"bpmn_version": "2.0", "licence_version": "1.0", "python": "3.11",
                      "plotly_js": po.get_plotlyjs_version()},
        "collector": {"query_offset_s": fetch_availability.QUERY_OFFSET_S,
                      "min_gap_s": fetch_availability.DEFAULT_MIN_GAP_S, "endpoint": fetch_availability.API},
        "contract": contract,
        "contract_rules": contract["quality_rules"],
        "contract_change_requests": contract["change_requests"],
        "utilisation": cfg["utilisation"], "forecast": cfg["forecast"], "window": cfg["window"],
        "screening": {k: v for k, v in cfg["screening"].items() if k != "why"},
        "runbook": config.load_yaml(config.INPUTS / "runbook.yaml"),
        "provenance": {"items": prov, "counts": {lab: sum(p["label"] == lab for p in prov) for lab in labels},
                       "total": len(prov)},
        "sources": srcs,
        "attribution": config.load_yaml(config.INPUTS / "sources.yaml")["attribution"],
        "kpis": kpis,
    }
    write_json("meta.json", meta)
    return meta


def main(argv: list[str]) -> int:
    out = run()
    print({k: v for k, v in out.items() if k not in ("top", "one_at_a_time", "robust")})
    rb = run_runbook()
    print({k: (v["episodes"], v["breaching_snapshots"]) for k, v in rb["alerts"].items()}, rb["tickets"])
    pr = run_process()
    print(pr["bpmn"]["errors"], pr["backlog"], pr["scenarios"])
    run_meta()
    return 0 if pr["bpmn"]["errors"] == 0 and pr["backlog"]["lint_errors"] == 0 else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

"""Repository-level checks: every published number traces to results, documents are fresh, the
validators catch planted defects, provenance and disclaimers are in place, CI and hygiene."""
import copy
import json
import math
import re
import subprocess
import sys
from pathlib import Path

import pandas as pd
import pytest
import yaml
from lxml import etree

from hdbcp import config, quality
from scripts import build_bpmn, build_docs, lint_backlog, validate_bpmn

ROOT = build_docs.ROOT
NUM = re.compile(r"(?<![A-Za-z0-9_.,])(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?%?")
CHECKED = [ROOT / "README.md", ROOT / "DATA_SOURCES.md", ROOT / "docs" / "process" / "kpis.md",
           ROOT / "docs" / "process" / "runbook.md", ROOT / "docs" / "process" / "data-contract.md"]
TEMPLATES = sorted((ROOT / "docs" / "templates").glob("*.md"))
DISCLAIMED = {
    "README.md": "not affiliated with",
    "DATA_SOURCES.md": "not affiliated with",
    "docs/process/feed-fault.md": "not affiliated with HDB",
    "docs/process/season-parking.md": "not affiliated with HDB",
    "docs/process/implementation-plan.md": "not affiliated with HDB",
    "docs/process/kpis.md": "not affiliated with HDB",
    "docs/process/runbook.md": "not affiliated with HDB",
    "docs/process/data-contract.md": "not affiliated with HDB",
}


def _walk(x):
    if isinstance(x, dict):
        for k, v in x.items():
            yield k
            yield from _walk(v)
    elif isinstance(x, list):
        for v in x:
            yield from _walk(v)
    else:
        yield x


def allowed_numbers(results: dict) -> set[str]:
    ok = set()
    for data in results.values():
        for v in _walk(data):
            if isinstance(v, str):
                ok.update(NUM.findall(v))
            elif isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v):
                a = abs(v)
                for d in range(0, 3):
                    ok.add(f"{a:.{d}f}")
                    ok.add(f"{a:,.{d}f}")
                    ok.add(f"{a * 100:.{d}f}%")
                ok.add(f"{a:g}")
    return ok


def prose_numbers(text: str) -> list[str]:
    body = re.sub(r"```.*?```", "", text, flags=re.S)
    body = re.sub(r"<!--.*?-->", "", body, flags=re.S)
    body = re.sub(r"`[^`\n]*`", "", body)
    body = re.sub(r"\]\([^)]*\)", "]", body)
    body = re.sub(r"<https?://[^>]+>", "", body)
    return NUM.findall(body)


@pytest.mark.parametrize("path", CHECKED, ids=lambda p: p.name)
def test_every_number_comes_from_results(path):
    ok = allowed_numbers(build_docs.load_results())
    bad = [n for n in prose_numbers(path.read_text(encoding="utf-8")) if n not in ok]
    assert not bad, f"{path.name}: numbers not in results/*.json: {bad}"


def test_number_check_catches_planted_numbers():
    ok = allowed_numbers(build_docs.load_results())
    text = "Frozen counters were 123456.7 hours long, cost $98,765 and hit 87.65% of car parks; see `v9.9` and S1."
    assert [n for n in prose_numbers(text) if n not in ok] == ["123456.7", "98,765", "87.65%"]


@pytest.mark.parametrize("path", TEMPLATES, ids=lambda p: p.name)
def test_templates_have_no_literal_numbers(path):
    stripped = re.sub(r"\{\{[^}]+\}\}", "", path.read_text(encoding="utf-8"))
    assert prose_numbers(stripped) == []


def test_generated_documents_are_fresh():
    res = build_docs.load_results()
    for target, template in build_docs.TARGETS.items():
        assert target.read_text(encoding="utf-8") == build_docs.render(template, res), f"{target.name} is stale"


def test_build_docs_check_flags_a_stale_file(tmp_path, monkeypatch):
    fake = tmp_path / "README.md"
    fake.write_text("old", encoding="utf-8")
    monkeypatch.setattr(build_docs, "TARGETS", {fake: ROOT / "docs" / "templates" / "README.md"})
    monkeypatch.setattr(build_docs, "ROOT", tmp_path)
    assert build_docs.main(["--check"]) == 1
    assert build_docs.main([]) == 0
    assert build_docs.main(["--check"]) == 0


def test_format_helpers():
    assert build_docs.fmt_value(0.4861, "pct0") == "49%"
    assert build_docs.fmt_value(0.4861, "pct1") == "48.6%"
    assert build_docs.fmt_value(2268636, "int") == "2,268,636"
    assert build_docs.fmt_value(-0.4737, "+.2f") == "-0.47"
    assert build_docs.fmt_value("2026-10-19T00:00:00", "date") == "2026-10-19"
    assert build_docs.fmt_value("BUKIT MERAH", "title") == "Bukit Merah"
    assert build_docs.fmt_value(["A", "B"], "list") == "A, B"
    assert build_docs.lookup({"a": [{"b": 7}]}, "a.0.b") == 7
    with pytest.raises(ValueError):
        build_docs.fmt_value(1, "weird")
    with pytest.raises(KeyError):
        build_docs.table("nope", build_docs.load_results())


@pytest.mark.parametrize("rel, phrase", DISCLAIMED.items())
def test_disclaimers_present(rel, phrase):
    head = (ROOT / rel).read_text(encoding="utf-8")[:900]
    assert phrase in head, rel


def test_readme_read_this_first_and_sections():
    text = (ROOT / "README.md").read_text(encoding="utf-8")
    assert "**Read this first.**" in text[:300] and "built with AI assistance" in text[:600]
    for heading in ("## Provenance", "## Limitations", "## Headline results", "## Licence and attribution"):
        assert heading in text
    for label in ("REAL", "DERIVED", "ASSUMPTION", "ILLUSTRATIVE", "SYNTHETIC"):
        assert f"**{label}**" in text


def test_no_agency_job_posting_references():
    pattern = re.compile(r"job (posting|advert|description)|vacanc|applica(nt|tion) for (the|a) (role|job|position)|"
                         r"careers@gov|\bjd\b|hiring", re.I)
    for p in ROOT.rglob("*"):
        if p.is_file() and p.suffix in (".md", ".py", ".yaml", ".yml", ".feature", ".json", ".html") \
                and ".venv" not in p.parts and ".git" not in p.parts and p.name != "test_repo.py":
            assert not pattern.search(p.read_text(encoding="utf-8", errors="ignore")), p


# ------------------------------------------------------------------ provenance and sources

def test_provenance_labels_and_counts():
    items = yaml.safe_load((ROOT / "inputs" / "provenance.yaml").read_text(encoding="utf-8"))["items"]
    labels = {"REAL", "DERIVED", "ASSUMPTION", "ILLUSTRATIVE", "SYNTHETIC"}
    assert {i["label"] for i in items} == labels
    for i in items:
        assert set(i) == {"input", "label", "source", "used_for"} and all(isinstance(v, str) and v for v in i.values()), i
    meta = json.loads((ROOT / "results" / "meta.json").read_text(encoding="utf-8"))
    assert meta["provenance"]["counts"] == {lab: sum(i["label"] == lab for i in items) for lab in
                                            ["REAL", "DERIVED", "ASSUMPTION", "ILLUSTRATIVE", "SYNTHETIC"]}


def test_sources_have_url_access_date_and_licence():
    srcs = yaml.safe_load((ROOT / "inputs" / "sources.yaml").read_text(encoding="utf-8"))["sources"]
    meta = json.loads((ROOT / "results" / "meta.json").read_text(encoding="utf-8"))
    assert len(meta["sources"]) == len(srcs) >= 10
    for s in meta["sources"]:
        assert s["url"].startswith("https://") and re.fullmatch(r"\d{4}-\d{2}-\d{2}", s["accessed"]) and s["licence"], s["id"]
    data_sources = (ROOT / "DATA_SOURCES.md").read_text(encoding="utf-8")
    assert "Singapore Open Data Licence" in data_sources
    for s in srcs:
        assert s["url"] in data_sources


def test_contract_thresholds_drive_the_code():
    """The contract file is the single source of thresholds: the code reads every key it defines."""
    rules = yaml.safe_load((ROOT / "contracts" / "carpark_availability.yaml").read_text(encoding="utf-8"))["quality_rules"]
    code = (ROOT / "hdbcp" / "quality.py").read_text(encoding="utf-8") + (ROOT / "hdbcp" / "pipeline.py").read_text(encoding="utf-8")
    for key in rules:
        assert f'"{key}"' in code, f"{key} is in the contract but no code reads it"
    assert not re.search(r"lag\s*[<>]=?\s*\d", (ROOT / "hdbcp" / "quality.py").read_text(encoding="utf-8"))


# ------------------------------------------------------------------ BPMN and backlog validators

def test_bpmn_files_valid_and_generated():
    files = sorted((ROOT / "process").glob("*.bpmn"))
    assert len(files) == 4
    assert validate_bpmn.validate(files) == []
    for path, text in build_bpmn.outputs().items():
        assert path.read_text(encoding="utf-8") == text, f"{path.name} differs from scripts/build_bpmn.py output"


def _planted(tree, mutate):
    t = copy.deepcopy(tree)
    mutate(t.getroot())
    return validate_bpmn.lint(t)


@pytest.mark.parametrize("defect, expected", [
    ("drop_shape", "o_triage (userTask): not drawn"),
    ("unlabel_branch", "branch o4 has no condition label"),
    ("orphan_task", "o_triage (userTask): no outgoing sequence flow"),
    ("same_pool_message", "mf3: message flow must cross pools"),
    ("start_incoming", "o_start (startEvent): start event has incoming flow"),
    ("two_lanes", "v_diag: in 2 lanes, expected 1"),
    ("message_start_without_flow", "o_start (startEvent): message start event is not the target of any message flow"),
])
def test_bpmn_lint_catches_planted_defects(defect, expected):
    ns = validate_bpmn.NS
    tree = etree.parse(str(ROOT / "process" / "feed-fault-to-be.bpmn"))
    assert validate_bpmn.lint(tree) == []

    def drop_shape(r):
        s = r.find(".//bpmndi:BPMNShape[@bpmnElement='o_triage']", ns)
        s.getparent().remove(s)

    def unlabel_branch(r):
        r.find(".//bpmn:sequenceFlow[@id='o4']", ns).attrib.pop("name")

    def orphan_task(r):
        f = r.find(".//bpmn:sequenceFlow[@id='o2']", ns)
        f.set("sourceRef", "o_start")

    def same_pool_message(r):
        r.find(".//bpmn:messageFlow[@id='mf3']", ns).set("targetRef", "o_wait")

    def start_incoming(r):
        r.find(".//bpmn:sequenceFlow[@id='o12']", ns).set("targetRef", "o_start")

    def two_lanes(r):
        lane = r.find(".//bpmn:lane[@id='lane_vendor']", ns)
        ref = etree.SubElement(lane, f"{{{ns['bpmn']}}}flowNodeRef")
        ref.text = "v_diag"

    def message_start_without_flow(r):
        mf = r.find(".//bpmn:messageFlow[@id='mf2']", ns)
        mf.getparent().remove(mf)

    errs = _planted(tree, locals()[defect])
    assert any(expected in e for e in errs), f"lint missed planted defect {defect}: {errs}"


def test_bpmn_xsd_catches_unknown_element(tmp_path):
    text = (ROOT / "process" / "feed-fault-as-is.bpmn").read_text(encoding="utf-8")
    bad = tmp_path / "bad.bpmn"
    marker = '    <bpmn:sequenceFlow id="f1"'
    assert marker in text
    bad.write_text(text.replace(marker, '    <bpmn:humanTask id="zz"/>\n' + marker, 1), encoding="utf-8")
    errs = validate_bpmn.validate([bad])
    assert any("XSD" in e for e in errs)
    assert validate_bpmn.validate([ROOT / "process" / "feed-fault-as-is.bpmn"]) == []


def test_xsd_hashes_checked(tmp_path, monkeypatch):
    assert validate_bpmn.check_xsd_hashes() == []
    for f in (ROOT / "schemas" / "bpmn").iterdir():
        (tmp_path / f.name).write_bytes(f.read_bytes())
    (tmp_path / "DC.xsd").write_bytes((tmp_path / "DC.xsd").read_bytes() + b"\n")
    monkeypatch.setattr(validate_bpmn, "XSD_DIR", tmp_path)
    assert any("DC.xsd" in e for e in validate_bpmn.check_xsd_hashes())


def _backlog():
    return yaml.safe_load((ROOT / "backlog" / "stories.yaml").read_text(encoding="utf-8"))


def test_backlog_lint_clean_and_counts():
    features = lint_backlog.load_features()
    assert lint_backlog.lint(_backlog(), features) == []
    proc = json.loads((ROOT / "results" / "process.json").read_text(encoding="utf-8"))
    assert proc["backlog"]["stories"] == len(_backlog()["stories"])
    assert proc["scenarios"]["total"] == len(lint_backlog.scenario_tags(features))


@pytest.mark.parametrize("defect, expected", [
    ("small_13", "S-16: ticked Small on a 13-point story"),
    ("independent_with_same_release_dep", "S-03: ticked Independent but depends on a story in the same release"),
    ("later_release_dep", "S-01: depends on S-13, which is in a later release"),
    ("cycle", "dependency cycle: S-02 -> S-03 -> S-02"),
    ("no_scenarios", "S-99: no acceptance scenario tagged @S-99"),
    ("executable_flag", "S-05: marked executable but has no scenario under features/executable"),
    ("bad_source", "S-01: source F9 resolves to nothing"),
    ("unknown_dep", "S-04: depends on unknown S-77"),
    ("schema", "schema: 'Maybe' is not one of"),
])
def test_backlog_lint_catches_planted_defects(defect, expected):
    b = _backlog()
    features = lint_backlog.load_features()
    s = {x["id"]: x for x in b["stories"]}
    if defect == "small_13":
        s["S-16"]["estimate"]["points"] = 13
    elif defect == "independent_with_same_release_dep":
        s["S-03"]["invest"]["independent"]["ok"] = True
    elif defect == "later_release_dep":
        s["S-01"]["depends_on"] = ["S-13"]
        s["S-01"]["invest"]["independent"]["ok"] = False
    elif defect == "cycle":
        s["S-02"]["depends_on"] = ["S-03"]
        s["S-02"]["invest"]["independent"]["ok"] = False
    elif defect == "no_scenarios":
        b["stories"].append(dict(copy.deepcopy(s["S-15"]), id="S-99"))
    elif defect == "executable_flag":
        s["S-05"]["executable"] = True
    elif defect == "bad_source":
        s["S-01"]["source"] = ["F9"]
    elif defect == "unknown_dep":
        s["S-04"]["depends_on"] = ["S-77"]
        s["S-04"]["invest"]["independent"]["ok"] = False
    elif defect == "schema":
        s["S-01"]["moscow"] = "Maybe"
    errs = lint_backlog.lint(b, features)
    assert any(expected in e for e in errs), f"lint missed planted defect {defect}: {errs}"


# ------------------------------------------------------------------ results, CI, hygiene

def _close(a, b, path=""):
    if isinstance(a, dict):
        assert isinstance(b, dict) and a.keys() == b.keys(), path
        for k in a:
            _close(a[k], b[k], f"{path}.{k}")
    elif isinstance(a, list):
        assert isinstance(b, list) and len(a) == len(b), path
        for i, (x, y) in enumerate(zip(a, b)):
            _close(x, y, f"{path}[{i}]")
    elif isinstance(a, float) or isinstance(b, float):
        assert a == pytest.approx(b, rel=1e-6, abs=1e-6), path
    else:
        assert a == b, path


@pytest.mark.golden
def test_committed_screening_and_runbook_match_a_fresh_run(tmp_path, monkeypatch):
    """Stage 2 rebuilt from the committed derived tables reproduces the committed results."""
    from hdbcp import config, report
    monkeypatch.setattr(config, "RESULTS", tmp_path)
    monkeypatch.setattr(config, "DERIVED", tmp_path)
    for name in ("carpark_metrics.csv", "carpark_feed_health.csv", "snapshot_quality.csv", "flatline_episodes.csv"):
        (tmp_path / name).write_bytes((ROOT / "data" / "derived" / name).read_bytes())
    (tmp_path / "data_quality.json").write_bytes((ROOT / "results" / "data_quality.json").read_bytes())
    report.run()
    report.run_runbook()
    for name in ("screening.json", "runbook.json"):
        _close(json.loads((ROOT / "results" / name).read_text(encoding="utf-8")),
               json.loads((tmp_path / name).read_text(encoding="utf-8")), name)
    assert (tmp_path / "screening_scores.csv").read_text(encoding="utf-8") == \
        (ROOT / "data" / "derived" / "screening_scores.csv").read_text(encoding="utf-8")


@pytest.mark.golden
def test_headline_numbers_agree_with_the_committed_tables():
    """The raw cache is not in the repository, so CI cannot rerun the pipeline; it can still recount the
    headline numbers from the committed per-car-park and per-slot tables."""
    read = lambda n: pd.read_csv(ROOT / "data" / "derived" / n, dtype={"carpark": str})  # noqa: E731
    dq, ut, fc = (json.loads((ROOT / "results" / f"{n}.json").read_text(encoding="utf-8"))
                  for n in ("data_quality", "utilisation", "forecast"))
    health, ep = read("carpark_feed_health.csv"), read("flatline_episodes.csv")
    flat = dq["flatline"]
    assert dq["health"]["counts"] == health["health"].value_counts().to_dict()
    assert dq["health"]["carparks"] == len(health) == dq["coverage"]["feed_carparks_car_lots"]
    assert dq["health"]["unhealthy"] == int((health["health"] != "healthy").sum())
    frozen = ep[ep["kind"] == "frozen_count"]
    whole = (dq["window"]["snapshots_expected"] - 1) * dq["window"]["step_min"] / 60
    assert flat["carparks_frozen_count"] == frozen["carpark"].nunique()
    assert flat["carparks_frozen_whole_window"] == frozen.loc[frozen["hours"] >= whole, "carpark"].nunique()
    maybe_full = quality.full_or_frozen(ep, whole)
    assert flat["maybe_full_not_frozen"] == len(maybe_full)
    longest = ep[ep["carpark"].isin(maybe_full)].groupby("carpark")["hours"].max()
    assert flat["maybe_full_stuck_over_7d"] == int((longest >= 168).sum())
    for hours, n in flat["carparks_by_min_hours"].items():
        assert n == ep.loc[ep["hours"] >= int(hours), "carpark"].nunique()

    m = read("carpark_metrics.csv")
    for status in ("saturated", "underused", "normal", "small", "insufficient"):
        assert ut["classification"][status] == int((m["status"] == status).sum()), status
    peak = m[m["carpark"].isin(config.published()["short_term"]["peak_hour_charge_carparks"])]
    assert ut["peak_hour_charge_carparks"]["in_analysis"] == len(peak)
    assert ut["peak_hour_charge_carparks"]["median_weekday_day_occ"] == pytest.approx(peak["weekday_day_occ"].median(), abs=1e-4)
    p = read("profile_all.csv")
    p = p[p["daytype"] == "weekday"]
    for key, first, last in (("weekday_night", 0, 11), ("weekday_midday", 24, 27)):
        part = p[p["sod"].between(first, last)]
        assert ut["overall"][key] == pytest.approx(part["occupied"].sum() / part["lots"].sum(), abs=1e-6), key

    for name in ("forecast_mae_by_slot.csv", "forecast_mae_by_day.csv"):
        t = read(name)
        assert fc["metrics"]["n_pairs"] == t["n_pairs"].sum()
        for model in ("persistence", "seasonal_naive", "profile_delta"):
            assert fc["metrics"][model]["mae"] == pytest.approx((t[model] * t["n_pairs"]).sum() / t["n_pairs"].sum(), abs=1e-5)
    assert fc["test_days_model_beats_persistence"] == int((t["profile_delta"] < t["persistence"]).sum())


def test_mutation_record_is_complete():
    m = json.loads((ROOT / "results" / "mutation.json").read_text(encoding="utf-8"))
    assert m["n_mutants"] >= 25
    assert m["final"]["total"] == m["n_mutants"] and m["final"]["killed"] == m["n_mutants"] - len(m.get("equivalent", []))
    assert [s for s in m["final"]["survivors"] if s["id"] not in {e["id"] for e in m.get("equivalent", [])}] == []
    assert "first" in m and m["tests_collected"] > 0


def test_ci_workflow_runs_checks():
    wf = yaml.safe_load((ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8"))
    steps = " ".join(s.get("run", "") for job in wf["jobs"].values() for s in job["steps"])
    for needle in ("pytest", "build_docs.py --check", "validate_bpmn.py", "build_bpmn.py --check", "lint_backlog.py",
                   "requirements.txt", "hdbcp.report", "mutate.py"):
        assert needle in steps, needle


def test_repo_hygiene():
    attrs = (ROOT / ".gitattributes").read_text(encoding="utf-8")
    assert "* text=auto eol=lf" in attrs and "schemas/bpmn/*.xsd -text" in attrs
    lic = (ROOT / "LICENSE").read_text(encoding="utf-8")
    assert lic.startswith("MIT License") and "Wenjie Luo (LUOaini1213)" in lic
    ignore = (ROOT / ".gitignore").read_text(encoding="utf-8")
    assert ".venv/" in ignore


def test_no_raw_downloads_or_secrets_tracked():
    files = subprocess.run(["git", "ls-files"], cwd=ROOT, capture_output=True, text=True).stdout.split()
    if not files:
        pytest.skip("not a git checkout")
    assert not [f for f in files if f.endswith((".geojson", ".zip", ".gz", ".pkl", ".env"))
                and not f.startswith("tests/fixtures/")]
    assert not [f for f in files if f.startswith(".venv/")]
    big = [f for f in files if (ROOT / f).stat().st_size > 2_000_000]
    assert not big, big
    pattern = re.compile(r"(api[_-]?key|AccountKey|secret|token)\s*[:=]\s*['\"]?[A-Za-z0-9+/]{16,}", re.I)
    for f in files:
        if f.endswith((".py", ".yaml", ".yml", ".json", ".md", ".csv", ".txt")):
            assert not pattern.search((ROOT / f).read_text(encoding="utf-8")), f


def test_package_runs_offline_stage_as_a_module():
    out = subprocess.run([sys.executable, "-c", "from hdbcp import report, dashboard; print('ok')"],
                         cwd=ROOT, capture_output=True, text=True)
    assert out.returncode == 0 and "ok" in out.stdout, out.stderr

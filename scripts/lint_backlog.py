"""Lint the requirements backlog and its Gherkin acceptance criteria.

Fails on: JSON Schema violations; duplicate ids or unknown epics; a dependency that does not exist,
points to a later release or forms a cycle; an INVEST claim the data contradicts (Independent
ticked while a same-release dependency exists, or unticked with no dependency at all; Small ticked
on a 13-point story); a story without scenarios; an "executable" story without a scenario under
features/executable, or a non-executable one with such a scenario; a scenario tagged with an unknown
story; a source reference that resolves to nothing; a Gherkin syntax error.

Usage: python scripts/lint_backlog.py   (exit 1 on any problem)
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

import jsonschema
import yaml
from gherkin.parser import Parser

ROOT = Path(__file__).resolve().parents[1]


def load_features(root: Path = ROOT) -> dict[str, dict]:
    """{relative path: parsed Gherkin document} for every feature file."""
    out = {}
    for p in sorted((root / "features").rglob("*.feature")):
        out[p.relative_to(root).as_posix()] = Parser().parse(p.read_text(encoding="utf-8"))
    return out


def scenario_tags(features: dict[str, dict]) -> list[tuple[str, str, set[str]]]:
    """(feature path, scenario name, tags including the feature's own) for every scenario."""
    out = []
    for path, doc in features.items():
        feat = doc["feature"]
        ftags = {t["name"].lstrip("@") for t in feat.get("tags", [])}
        for child in feat.get("children", []):
            sc = child.get("scenario")
            if sc:
                out.append((path, sc["name"], ftags | {t["name"].lstrip("@") for t in sc.get("tags", [])}))
    return out


def pain_point_ids(root: Path = ROOT) -> set[str]:
    ids = set()
    for p in (root / "docs" / "process").glob("*.md"):
        ids |= set(re.findall(r"^\|\s*\*\*([FS][0-9])\*\*\s*\|", p.read_text(encoding="utf-8"), flags=re.M))
    return ids


def resolve_source(ref: str, root: Path = ROOT) -> bool:
    if re.fullmatch(r"[FS][0-9]", ref):
        return ref in pain_point_ids(root)
    prefix, _, key = ref.partition(".")
    if prefix == "dq":
        dq = json.loads((root / "results" / "data_quality.json").read_text(encoding="utf-8"))
        return key in dq or key in dq.get("record_rules", {})
    if prefix == "util":
        return key in json.loads((root / "results" / "utilisation.json").read_text(encoding="utf-8"))
    if prefix == "contract":
        return key in yaml.safe_load((root / "contracts" / "carpark_availability.yaml").read_text(encoding="utf-8"))
    return False


def lint(backlog: dict, features: dict[str, dict], root: Path = ROOT) -> list[str]:
    errs: list[str] = []
    schema = json.loads((root / "schemas" / "stories.schema.json").read_text(encoding="utf-8"))
    errs += [f"schema: {e.message} at {list(e.absolute_path)}" for e in jsonschema.Draft202012Validator(schema).iter_errors(backlog)]
    if errs:
        return errs
    stories = {s["id"]: s for s in backlog["stories"]}
    if len(stories) != len(backlog["stories"]):
        errs.append("duplicate story ids")
    epics = {e["id"] for e in backlog["epics"]}
    releases = sorted(backlog["meta"]["releases"])
    tagged = scenario_tags(features)
    for sid, s in stories.items():
        if s["epic"] not in epics:
            errs.append(f"{sid}: unknown epic {s['epic']}")
        if s["release"] not in releases:
            errs.append(f"{sid}: unknown release {s['release']}")
        same_release_dep = False
        for d in s["depends_on"]:
            if d not in stories:
                errs.append(f"{sid}: depends on unknown {d}")
                continue
            if releases.index(stories[d]["release"]) > releases.index(s["release"]):
                errs.append(f"{sid}: depends on {d}, which is in a later release")
            same_release_dep |= stories[d]["release"] == s["release"]
        inv = s["invest"]
        if same_release_dep and inv["independent"]["ok"]:
            errs.append(f"{sid}: ticked Independent but depends on a story in the same release")
        if not s["depends_on"] and not inv["independent"]["ok"]:
            errs.append(f"{sid}: unticked Independent although it has no dependency")
        if s["estimate"]["points"] >= 13 and inv["small"]["ok"]:
            errs.append(f"{sid}: ticked Small on a {s['estimate']['points']}-point story")
        mine = [(p, n) for p, n, tags in tagged if sid in tags]
        if not mine:
            errs.append(f"{sid}: no acceptance scenario tagged @{sid}")
        executable = [p for p, _ in mine if p.startswith("features/executable/")]
        if s["executable"] and not executable:
            errs.append(f"{sid}: marked executable but has no scenario under features/executable")
        if not s["executable"] and executable:
            errs.append(f"{sid}: not marked executable but has executable scenarios")
        if not inv["testable"]["ok"] and mine:
            errs.append(f"{sid}: unticked Testable although it has scenarios")
        for ref in s["source"]:
            if not resolve_source(ref, root):
                errs.append(f"{sid}: source {ref} resolves to nothing")
    # dependency cycles
    state: dict[str, int] = {}

    def visit(n: str, path: list[str]) -> None:
        if state.get(n) == 1:
            errs.append("dependency cycle: " + " -> ".join(path + [n]))
            return
        if state.get(n) == 2 or n not in stories:
            return
        state[n] = 1
        for d in stories[n]["depends_on"]:
            visit(d, path + [n])
        state[n] = 2

    for sid in stories:
        visit(sid, [])
    for p, name, tags in tagged:
        errs += [f"{p}: scenario '{name}' tagged with unknown story {t}" for t in tags if re.fullmatch(r"S-[0-9]{2}", t) and t not in stories]
    return errs


def main() -> int:
    try:
        features = load_features()
    except Exception as e:  # gherkin syntax errors
        print(f"FAIL Gherkin: {e}")
        return 1
    backlog = yaml.safe_load((ROOT / "backlog" / "stories.yaml").read_text(encoding="utf-8"))
    errs = lint(backlog, features)
    if errs:
        print(f"FAIL backlog: {len(errs)} problem(s)")
        for e in errs:
            print("  -", e)
        return 1
    n_sc = len(scenario_tags(features))
    print(f"ok backlog: {len(backlog['stories'])} stories, {n_sc} scenarios in {len(features)} feature files")
    return 0


if __name__ == "__main__":
    sys.exit(main())

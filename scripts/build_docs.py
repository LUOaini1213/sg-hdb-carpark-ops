"""Render the generated documents from their templates and results/*.json.

Placeholders:
  {{file.json:dotted.path|fmt}}   fmt: .Nf  ,.Nf  +.Nf  pctN  int  str  date  list  upper  title
  {{table:name}}                  tables built from results files
Usage: python scripts/build_docs.py [--check]
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RESULTS = ROOT / "results"
TARGETS = {
    ROOT / "README.md": ROOT / "docs" / "templates" / "README.md",
    ROOT / "DATA_SOURCES.md": ROOT / "docs" / "templates" / "DATA_SOURCES.md",
    ROOT / "docs" / "process" / "kpis.md": ROOT / "docs" / "templates" / "kpis.md",
    ROOT / "docs" / "process" / "runbook.md": ROOT / "docs" / "templates" / "runbook.md",
    ROOT / "docs" / "process" / "data-contract.md": ROOT / "docs" / "templates" / "data-contract.md",
}
PLACEHOLDER = re.compile(r"\{\{([^}]+)\}\}")


def load_results() -> dict:
    return {p.name: json.loads(p.read_text(encoding="utf-8")) for p in sorted(RESULTS.glob("*.json"))}


def lookup(data, path: str):
    for part in path.split("."):
        data = data[int(part)] if isinstance(data, list) else data[part]
    return data


def fmt_value(v, fmt: str) -> str:
    if fmt == "list":
        return ", ".join(str(x) for x in v)
    if fmt == "str":
        return str(v)
    if fmt == "upper":
        return str(v).upper()
    if fmt == "title":
        return str(v).title()
    if fmt == "date":
        return str(v)[:10]
    if fmt == "int":
        return f"{int(round(v)):,}"
    if fmt.startswith("pct"):
        return f"{v * 100:.{int(fmt[3:])}f}%"
    if fmt[:1] in ".,+":
        return format(v, fmt)
    raise ValueError(f"unknown format {fmt}")


def _pct(v, nd=1):
    return "n/a" if v is None else f"{v * 100:.{nd}f}%"


def table(name: str, res: dict) -> str:
    dq, ut, fc, sc = (res.get("data_quality.json"), res.get("utilisation.json"), res.get("forecast.json"),
                      res.get("screening.json"))
    meta, rb, ref = res.get("meta.json"), res.get("runbook.json"), res.get("reference.json")
    if name == "record_rules":
        labels = {"unparseable": "Value that is not a whole number", "nonpositive_total": "total_lots of zero or less",
                  "negative_available": "Negative lots_available", "available_exceeds_total": "More lots available than exist",
                  "stale": "Update older than the stale threshold", "dead": "Update older than a day",
                  "future_timestamp": "Update stamped after the snapshot"}
        rows = ["| Rule | Records | Share of records | Car parks | Worst example |", "|---|---|---|---|---|"]
        for k, lbl in labels.items():
            r = dq["record_rules"][k]
            ex = r["examples"][0] if r["examples"] else None
            exs = "-" if ex is None else f"`{ex['carpark']}` {ex['lot_type']}: {ex['lots_available']} of {ex['total_lots']}, updated {ex['update_datetime'][:16].replace('T', ' ')}"
            rows.append(f"| {lbl} | {r['records']:,} | {_pct(r['share_of_records'], 2)} | {r['carparks']:,} | {exs} |")
        return "\n".join(rows)
    if name == "health":
        labels = {"healthy": "Healthy", "often_stale": "Often stale", "frozen_count": "Frozen count (feed alive, count stuck)",
                  "flat_dead": "Count and update time both stuck", "dead": "Not updated for over a day",
                  "invalid_capacity": "Invalid capacity"}
        c, sh = dq["health"]["counts"], dq["health"]["shares"]
        rows = ["| Feed health class | Car parks | Share |", "|---|---|---|"]
        for k, lbl in labels.items():
            rows.append(f"| {lbl} | {c.get(k, 0):,} | {_pct(sh.get(k, 0.0))} |")
        return "\n".join(rows)
    if name == "flatline_examples":
        rows = ["| Car park | From | To | Hours unchanged | Value | Total lots | Update time advancing |", "|---|---|---|---|---|---|---|"]
        for e in dq["flatline"]["examples"]:
            rows.append(f"| `{e['carpark']}` | {e['start'][:16].replace('T', ' ')} | {e['end'][:16].replace('T', ' ')} | "
                        f"{e['hours']:.1f} | {e['value']:.0f} | {e['total']:.0f} | {'yes' if e['update_advanced'] else 'no'} |")
        return "\n".join(rows)
    if name == "service_levels":
        rows = ["| Measure | Observed | Proposed target | Met |", "|---|---|---|---|"]
        for k, v in dq["service_levels"].items():
            rows.append(f"| {k.title()} | {_pct(v['observed'], 2)} | {_pct(v['proposed_target'], 1)} | {'yes' if v['meets_target'] else 'no'} |")
        return "\n".join(rows)
    if name == "by_type":
        rows = ["| Car park type | Car parks | Weekday night | Weekday midday | Weekend midday |", "|---|---|---|---|---|"]
        for r in ut["by_type"]:
            if r["carparks"] == 0:
                continue
            rows.append(f"| {r['car_park_type'].title()} | {r['carparks']:,} | {_pct(r['night_weekday'])} | "
                        f"{_pct(r['midday_weekday'])} | {_pct(r['midday_weekend'])} |")
        return "\n".join(rows)
    if name.startswith("towns_"):
        towns = ut["by_planning_area"]
        sel = towns[:5] if name == "towns_top" else towns[-5:][::-1]
        rows = ["| Planning area | Car parks analysed | Weekday night | Weekday midday | Saturated | Under-used |", "|---|---|---|---|---|---|"]
        for r in sel:
            rows.append(f"| {r['planning_area'].title()} | {r['carparks']:,} | {_pct(r['night_weekday'])} | "
                        f"{_pct(r['midday_weekday'])} | {r['saturated']} | {r['underused']} |")
        return "\n".join(rows)
    if name == "forecast":
        m = fc["metrics"]
        labels = {"persistence": "Persistence (no change)", "seasonal_naive": "Same time last week",
                  "profile_delta": "Profile-adjusted persistence"}
        rows = ["| Model | MAE (lots) | RMSE (lots) | MAE / capacity | Within 5 lots |", "|---|---|---|---|---|"]
        for k, lbl in labels.items():
            rows.append(f"| {lbl} | {m[k]['mae']:.2f} | {m[k]['rmse']:.2f} | {_pct(m[k]['mae_share_of_capacity'], 2)} | {_pct(m[k]['within_5_lots'])} |")
        return "\n".join(rows)
    if name == "screen_top":
        rows = ["| Rank | Car park | Planning area | Type | Lots | Cars overnight | Charging points within radius | "
                "Night headroom (lots) | Top-N share, random weights |", "|---|---|---|---|---|---|---|---|---|"]
        for r in sc["top"][:10]:
            rows.append(f"| {r['rank']} | `{r['carpark']}` {r['address'].title()} | {str(r['planning_area']).title()} | "
                        f"{r['car_park_type'].title()} | {r['capacity']:,.0f} | {r['overnight_cars']:.0f} | {r['ev_points']:.0f} | "
                        f"{r['night_headroom_lots']:.0f} | {_pct(r['top_share_random'], 0)} |")
        return "\n".join(rows)
    if name == "weights":
        crit = meta["screening"]["criteria"]
        rows = ["| Criterion | Weight | Direction | Meaning |", "|---|---|---|---|"]
        for k, c in crit.items():
            rows.append(f"| {k.replace('_', ' ').capitalize()} | {sc['weights'][k]:.2f} | "
                        f"{'higher is better' if c['higher_is_better'] else 'lower is better'} | {c['means']} |")
        return "\n".join(rows)
    if name == "alerts":
        rows = ["| Alert | Severity | Condition | Back-test: breaching snapshots | Episodes | Longest (h) |", "|---|---|---|---|---|---|"]
        for k, a in rb["alerts"].items():
            cfg = meta["runbook"]["alerts"][k]
            cond = cfg["text"]
            rows.append(f"| {k} | {a['severity']} | {cond} | {a['breaching_snapshots']:,} | {a['episodes']} | {a['longest_episode_hours']:.1f} |")
        return "\n".join(rows)
    if name == "severity":
        rows = ["| Severity | Meaning | Acknowledge within | Restore within | Who |", "|---|---|---|---|---|"]
        for k, s in meta["runbook"]["severity"].items():
            rows.append(f"| {k} | {s['meaning']} | {s['acknowledge']} | {s['restore']} | {s['who']} |")
        return "\n".join(rows)
    if name == "provenance":
        rows = ["| Input | Label | Source or basis | Used for |", "|---|---|---|---|"]
        for p in meta["provenance"]["items"]:
            rows.append(f"| {p['input']} | **{p['label']}** | {p['source']} | {p['used_for']} |")
        return "\n".join(rows)
    if name == "sources":
        rows = ["| ID | Dataset or page | Publisher | URL | Accessed | Licence |", "|---|---|---|---|---|---|"]
        for s in meta["sources"]:
            rows.append(f"| {s['id']} | {s['title']} | {s['publisher']} | <{s['url']}> | {s['accessed']} | {s['licence']} |")
        return "\n".join(rows)
    if name == "kpis":
        rows = ["| KPI | Definition | Baseline in this study | Proposed target | Data source |", "|---|---|---|---|---|"]
        for k in meta["kpis"]:
            rows.append(f"| {k['name']} | {k['definition']} | {k['baseline']} | {k['target']} | {k['source']} |")
        return "\n".join(rows)
    if name == "holidays":
        return ", ".join(f"{h['date']} {h['holiday']}" for h in ref["holidays_in_window"])
    if name == "contract_fields":
        rows = ["| Field | Type | Rule | Meaning |", "|---|---|---|---|"]
        for f in meta["contract"]["fields"]:
            rule = f.get("rule") or (", ".join(f["allowed"]) if "allowed" in f else "-")
            extra = f" Requested change: {f['change_requested']}." if f.get("change_requested") else ""
            rows.append(f"| `{f['name']}` | {f['type']} | {rule} | {f['meaning']}.{extra} |")
        return "\n".join(rows)
    if name == "contract_rules":
        meaning = {
            "stale_after_min": ("minutes", "A record whose update is older than this at snapshot time is stale"),
            "dead_after_hours": ("hours", "Older than this, the car park's feed is treated as dead"),
            "clock_skew_tolerance_min": ("minutes", "An update stamped later than the snapshot by more than this is a future timestamp"),
            "flatline_min_hours": ("hours", "A count unchanged for at least this long is a flat-line"),
            "flatline_max_gap_min": ("minutes", "A flat-line survives gaps between observations up to this long"),
            "flatline_min_total_lots": ("lots", "Smaller car parks, such as loading bays, are not judged by the flat-line rule"),
            "capacity_outlier_ratio": ("share", "A total further than this from the car park's median total is a capacity outlier"),
            "often_stale_share": ("share", "A car park stale in more than this share of its records is often stale"),
            "intermittent_presence_below": ("share", "A car park seen in fewer than this share of snapshots is intermittent"),
        }
        rows = ["| Rule | Value | Meaning |", "|---|---|---|"]
        for k, v in meta["contract"]["quality_rules"].items():
            unit, text = meaning[k]
            val = _pct(v, 0) if unit == "share" else f"{v} {unit}"
            rows.append(f"| `{k}` | {val} | {text} |")
        return "\n".join(rows)
    if name == "change_requests":
        return "\n".join(f"- {x}" for x in meta["contract"]["change_requests"])
    if name == "change_management":
        return "\n".join(f"- {x}" for x in meta["contract"]["change_management"])
    raise KeyError(name)


def render(template: Path, res: dict | None = None) -> str:
    res = res or load_results()

    def sub(m):
        spec = m.group(1).strip()
        if spec.startswith("table:"):
            return table(spec[6:], res)
        ref, _, fmt = spec.partition("|")
        fname, _, path = ref.partition(":")
        return fmt_value(lookup(res[fname], path), fmt or "str")

    return PLACEHOLDER.sub(sub, template.read_text(encoding="utf-8"))


def main(argv: list[str]) -> int:
    res = load_results()
    stale = []
    for target, template in TARGETS.items():
        out = render(template, res)
        if "--check" in argv:
            if not target.exists() or target.read_text(encoding="utf-8") != out:
                stale.append(target.relative_to(ROOT).as_posix())
        else:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(out, encoding="utf-8", newline="\n")
            print("wrote", target.relative_to(ROOT).as_posix())
    if stale:
        print("stale (run python scripts/build_docs.py):", ", ".join(stale))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

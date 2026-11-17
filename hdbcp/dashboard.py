"""Static dashboard (dashboard/index.html) built from the committed derived tables.

Plotly figures with a theme switch: colours are set by role (series-1..3, status, sequential) and
swapped for the dark-surface steps when the viewer's system is in dark mode. Every chart has a
table view underneath. Maps are drawn as SVG on longitude/latitude axes over URA planning-area
outlines, so they need no tile server or WebGL; only plotly.js comes from its CDN.
Usage: python -m hdbcp.dashboard
"""
from __future__ import annotations

import html
import json

import pandas as pd
import plotly.graph_objects as go
import plotly.offline as po

from . import config
from .pipeline import sod_label

LIGHT = {"series-1": "#2a78d6", "series-2": "#eb6834", "series-3": "#1baf7a", "muted": "#898781",
         "ink": "#0b0b0b", "ink2": "#52514e", "grid": "#e1e0d9", "axis": "#c3c2b7", "surface": "#fcfcfb",
         "seq": [[0, "#cde2fb"], [0.5, "#5598e7"], [1, "#0d366b"]]}
DARK = {"series-1": "#3987e5", "series-2": "#d95926", "series-3": "#199e70", "muted": "#898781",
        "ink": "#f0efec", "ink2": "#c3c2b7", "grid": "#2c2c2a", "axis": "#383835", "surface": "#1a1a19",
        "seq": [[0, "#104281"], [0.5, "#3987e5"], [1, "#cde2fb"]]}
STATUS = {"good": "#0ca30c", "warning": "#fab219", "serious": "#ec835a", "critical": "#d03b3b"}
HEALTH = [("healthy", "Healthy", "good"), ("often_stale", "Often stale", "warning"),
          ("frozen_count", "Frozen count", "serious"), ("flat_dead", "Flat and not updating", "critical"),
          ("dead", "Not updated for a day", "critical"), ("invalid_capacity", "Invalid capacity", "critical")]
CENTER = {"lat": 1.355, "lon": 103.83}


def _layout(fig: go.Figure, title: str, height: int = 380, ytitle: str | None = None, xtitle: str | None = None,
            percent: bool = False) -> go.Figure:
    c = LIGHT
    fig.update_layout(
        title={"text": title, "x": 0, "xanchor": "left", "font": {"size": 15, "color": c["ink"]}},
        height=height, margin={"l": 56, "r": 16, "t": 48, "b": 44},
        paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)",
        font={"family": "system-ui, -apple-system, Segoe UI, sans-serif", "size": 12, "color": c["ink2"]},
        legend={"orientation": "h", "y": 1.02, "yanchor": "bottom", "x": 1, "xanchor": "right", "title": None},
        hoverlabel={"font": {"family": "system-ui, -apple-system, Segoe UI, sans-serif"}},
        hovermode="x unified" if fig.data and fig.data[0].type == "scatter" else "closest",
    )
    if fig.data and fig.data[0].type in ("scatter", "bar"):
        fig.update_xaxes(showgrid=False, linecolor=c["axis"], ticks="outside", tickcolor=c["axis"], title=xtitle)
        fig.update_yaxes(gridcolor=c["grid"], zeroline=False, linecolor=c["axis"], title=ytitle,
                         tickformat=".0%" if percent else None)
    return fig


def _line(x, y, name, role, hover_fmt=".1%"):
    return go.Scatter(x=x, y=y, name=name, mode="lines", meta=role, line={"width": 2, "color": LIGHT[role]},
                      hovertemplate=f"%{{y:{hover_fmt}}}<extra>{html.escape(name)}</extra>")


def _table(df: pd.DataFrame, caption: str) -> str:
    head = "".join(f"<th>{html.escape(str(c))}</th>" for c in df.columns)
    rows = "".join("<tr>" + "".join(f"<td>{html.escape(str(v))}</td>" for v in r) + "</tr>" for r in df.itertuples(index=False))
    return (f'<details><summary>Table view: {html.escape(caption)}</summary><div class="tw"><table>'
            f"<thead><tr>{head}</tr></thead><tbody>{rows}</tbody></table></div></details>")


def _fig_html(fig: go.Figure, div_id: str) -> str:
    return fig.to_html(full_html=False, include_plotlyjs=False, div_id=div_id,
                       config={"displaylogo": False, "responsive": True, "scrollZoom": False})


def _base_map(outlines: dict, title: str) -> go.Figure:
    """Planning-area outlines on equal-scale longitude/latitude axes (SVG, no tiles)."""
    xs, ys = [], []
    for rings in outlines.values():
        for ring in rings:
            xs += [p[0] for p in ring] + [None]
            ys += [p[1] for p in ring] + [None]
    fig = go.Figure(go.Scatter(x=xs, y=ys, mode="lines", meta="outline", hoverinfo="skip", showlegend=False,
                               line={"color": LIGHT["axis"], "width": 0.8}))
    fig = _layout(fig, title, height=560)
    fig.update_layout(hovermode="closest", legend={"orientation": "h", "y": -0.02, "yanchor": "top", "x": 0, "xanchor": "left"},
                      margin={"l": 8, "r": 8, "t": 48, "b": 40})
    fig.update_xaxes(visible=False, range=[103.6, 104.05])
    fig.update_yaxes(visible=False, range=[1.22, 1.48], scaleanchor="x", scaleratio=1)
    return fig


def health_map(h: pd.DataFrame, outlines: dict) -> go.Figure:
    fig = _base_map(outlines, "Feed health by car park (car lots)")
    for key, label, status in HEALTH:
        total = int((h["health"] == key).sum())
        d = h[h["health"] == key].dropna(subset=["lat", "lon"])
        if d.empty:
            continue
        fig.add_trace(go.Scatter(
            x=d["lon"], y=d["lat"], mode="markers", name=f"{label} ({total})", meta=f"status-{status}",
            marker={"size": 6 if key == "healthy" else 9, "color": STATUS[status], "line": {"width": 1, "color": LIGHT["surface"]}},
            customdata=d[["carpark", "address", "longest_flat_hours"]].fillna("").to_numpy(),
            hovertemplate="<b>%{customdata[0]}</b> " + label + "<br>%{customdata[1]}<br>"
                          "Longest unchanged run: %{customdata[2]:.0f} h<extra></extra>"))
    return fig


def value_map(m: pd.DataFrame, col: str, title: str, label: str, outlines: dict) -> go.Figure:
    d = m.dropna(subset=[col, "lat", "lon"])
    fig = _base_map(outlines, title)
    fig.add_trace(go.Scatter(
        x=d["lon"], y=d["lat"], mode="markers", meta="seq", name=label, showlegend=False,
        marker={"size": 7, "color": d[col], "colorscale": LIGHT["seq"], "cmin": 0, "cmax": 1,
                "colorbar": {"title": {"text": label}, "tickformat": ".0%", "thickness": 12}},
        customdata=d[["carpark", "address", col, "status"]].fillna("").to_numpy(),
        hovertemplate="<b>%{customdata[0]}</b><br>%{customdata[1]}<br>" + label + ": %{customdata[2]:.0%}<br>"
                      "Class: %{customdata[3]}<extra></extra>"))
    return fig


def screening_map(s: pd.DataFrame, top_n: int, outlines: dict) -> go.Figure:
    rest, top = s[s["rank"] > top_n], s[s["rank"] <= top_n]
    fig = _base_map(outlines, f"EV-charger siting screen: top {top_n} candidates")
    fig.add_trace(go.Scatter(x=rest["lon"], y=rest["lat"], mode="markers", name="Other eligible car parks",
                             meta="muted", marker={"size": 5, "color": LIGHT["muted"], "opacity": 0.45},
                             customdata=rest[["carpark", "rank"]].to_numpy(),
                             hovertemplate="%{customdata[0]}: rank %{customdata[1]}<extra></extra>"))
    fig.add_trace(go.Scatter(x=top["lon"], y=top["lat"], mode="markers+text", name=f"Top {top_n}",
                             meta="series-1", marker={"size": 11, "color": LIGHT["series-1"], "line": {"width": 2, "color": LIGHT["surface"]}},
                             text=top["rank"].astype(str), textposition="top right", textfont={"size": 10},
                             customdata=top[["carpark", "address", "rank", "overnight_cars", "ev_points"]].to_numpy(),
                             hovertemplate="<b>#%{customdata[2]} %{customdata[0]}</b><br>%{customdata[1]}<br>"
                                           "Cars parked overnight: %{customdata[3]:.0f}<br>"
                                           "Charging points within radius: %{customdata[4]}<extra></extra>"))
    return fig


def build() -> str:
    R = {n: json.loads((config.RESULTS / f"{n}.json").read_text(encoding="utf-8"))
         for n in ("data_quality", "utilisation", "forecast", "screening", "reference")}
    D = config.DERIVED
    health = pd.read_csv(D / "carpark_feed_health.csv", dtype={"carpark": str})
    snaps = pd.read_csv(D / "snapshot_quality.csv", parse_dates=["slot"])
    prof = pd.read_csv(D / "profile_all.csv")
    ptype = pd.read_csv(D / "profile_by_type.csv")
    ptown = pd.read_csv(D / "profile_by_planning_area.csv")
    metrics = pd.read_csv(D / "carpark_metrics.csv", dtype={"carpark": str})
    fmae = pd.read_csv(D / "forecast_mae_by_slot.csv")
    scr = pd.read_csv(D / "screening_scores.csv", dtype={"carpark": str}).merge(
        metrics[["carpark", "lat", "lon"]], on="carpark", how="left")
    outlines = json.loads((config.REFERENCE / "planning_area_outlines.json").read_text(encoding="utf-8"))
    step = R["data_quality"]["window"]["step_min"]
    times = [sod_label(s, step) for s in range(24 * 60 // step)]
    figs, tables = [], []

    def clock_axis(f: go.Figure) -> go.Figure:
        f.update_xaxes(tickmode="array", tickvals=times[:: 120 // step], ticktext=times[:: 120 // step])
        f.update_yaxes(rangemode="tozero")
        return f

    figs.append(("health", health_map(health, outlines)))
    counts = health["health"].value_counts()
    unmapped = health[health["lat"].isna()]["health"].value_counts()
    tables.append(_table(pd.DataFrame([(lbl, int(counts.get(k, 0)), int(unmapped.get(k, 0))) for k, lbl, _ in HEALTH],
                                      columns=["Feed health", "Car parks", "Not on the map (not in the master list)"]),
                         "car parks by feed health"))

    f = go.Figure([_line(snaps["slot"], snaps["stale_share"], "Stale (update older than the contract allows)", "series-1"),
                   _line(snaps["slot"], snaps["flatline_share"], "Inside a flat-line run", "series-2")])
    figs.append(("dq_time", _layout(f, "Share of reporting car parks failing a rule, per snapshot", percent=True)))
    t = snaps[["slot", "carparks_reporting", "stale_share", "flatline_share"]].copy()
    t["slot"] = t["slot"].dt.strftime("%Y-%m-%d %H:%M")
    t[["stale_share", "flatline_share"]] = t[["stale_share", "flatline_share"]].map(lambda v: f"{v:.1%}")
    tables.append(_table(t, "every snapshot"))

    wk = prof[prof["daytype"] == "weekday"].sort_values("sod")
    we = prof[prof["daytype"] == "weekend_ph"].sort_values("sod")
    f = go.Figure([_line([times[i] for i in wk["sod"]], wk["occupancy"], "Weekday", "series-1"),
                   _line([times[i] for i in we["sod"]], we["occupancy"], "Weekend and public holiday", "series-2")])
    figs.append(("profile", clock_axis(_layout(f, "Share of car lots occupied by time of day (valid feeds only)", percent=True,
                                               xtitle="Time of day"))))
    tables.append(_table(pd.DataFrame({"Time": [times[i] for i in wk["sod"]], "Weekday": wk["occupancy"].map("{:.1%}".format).to_numpy(),
                                       "Weekend/PH": we.set_index("sod").reindex(wk["sod"])["occupancy"].map("{:.1%}".format).to_numpy()}),
                         "occupancy by time of day"))

    top_types = [r["car_park_type"] for r in R["utilisation"]["by_type"][:3]]
    f = go.Figure()
    for i, tname in enumerate(top_types):
        d = ptype[(ptype["car_park_type"] == tname) & (ptype["daytype"] == "weekday")].sort_values("sod")
        f.add_trace(_line([times[s] for s in d["sod"]], d["occupancy"], tname.title(), f"series-{i + 1}"))
    figs.append(("types", clock_axis(_layout(f, "Weekday occupancy by car park type", percent=True, xtitle="Time of day"))))
    tables.append(_table(pd.DataFrame(R["utilisation"]["by_type"]).assign(
        night_weekday=lambda x: x["night_weekday"].map(lambda v: "" if pd.isna(v) else f"{v:.1%}"),
        midday_weekday=lambda x: x["midday_weekday"].map(lambda v: "" if pd.isna(v) else f"{v:.1%}"),
        midday_weekend=lambda x: x["midday_weekend"].map(lambda v: "" if pd.isna(v) else f"{v:.1%}")),
        "occupancy by car park type"))

    towns = pd.DataFrame(R["utilisation"]["by_planning_area"]).sort_values("night_weekday")
    f = go.Figure(go.Bar(y=towns["planning_area"].str.title(), x=towns["night_weekday"], orientation="h", meta="series-1",
                         marker={"color": LIGHT["series-1"], "cornerradius": 4}, name="Weekday night occupancy",
                         hovertemplate="%{y}: %{x:.1%}<extra></extra>"))
    f = _layout(f, "Weekday night (00:00-05:59) occupancy by planning area", height=640)
    f.update_xaxes(tickformat=".0%", gridcolor=LIGHT["grid"], showgrid=True)
    f.update_yaxes(showgrid=False)
    figs.append(("towns", f))
    tables.append(_table(towns.sort_values("night_weekday", ascending=False).assign(
        night_weekday=lambda x: x["night_weekday"].map("{:.1%}".format),
        midday_weekday=lambda x: x["midday_weekday"].map("{:.1%}".format)), "planning areas"))

    figs.append(("night_map", value_map(metrics, "night_occ", "Median night occupancy (00:00-05:59) by car park",
                                        "Night occupancy", outlines)))
    cls = metrics["status"].value_counts()
    tables.append(_table(pd.DataFrame({"Class": cls.index, "Car parks": cls.to_numpy()}), "car parks by utilisation class"))

    fm = fmae.sort_values("sod")
    f = go.Figure([_line([times[s] for s in fm["sod"]], fm["persistence"], "Persistence (no change)", "series-1", ".2f"),
                   _line([times[s] for s in fm["sod"]], fm["seasonal_naive"], "Same time last week", "series-2", ".2f"),
                   _line([times[s] for s in fm["sod"]], fm["profile_delta"], "Profile-adjusted persistence", "series-3", ".2f")])
    figs.append(("forecast", clock_axis(_layout(f, "Next-hour forecast error by time of origin (test week, lots)",
                                                ytitle="Mean absolute error (lots)", xtitle="Forecast issued at"))))
    tables.append(_table(fm.assign(time=[times[s] for s in fm["sod"]])[["time", "persistence", "seasonal_naive", "profile_delta", "n_pairs"]]
                         .round(2), "forecast error by time"))

    top_n = R["screening"]["top_n"]
    figs.append(("screen", screening_map(scr, top_n, outlines)))
    tt = scr[scr["rank"] <= top_n][["rank", "carpark", "address", "planning_area", "capacity", "overnight_cars",
                                    "ev_points", "top_share_random"]].copy()
    tt["overnight_cars"] = tt["overnight_cars"].round(0).astype(int)
    tt["capacity"] = tt["capacity"].round(0).astype(int)
    tt["top_share_random"] = tt["top_share_random"].map("{:.0%}".format)
    tables.append(_table(tt.rename(columns={"top_share_random": f"in top {top_n} under random weights"}),
                         f"top {top_n} candidates"))

    dq, ut, fc = R["data_quality"], R["utilisation"], R["forecast"]
    tiles = [
        ("Snapshots analysed", f"{dq['window']['snapshots_received']:,}", f"every {step} min, {dq['window']['start'][:10]} to {dq['window']['end'][:10]}"),
        ("Car parks reporting car lots", f"{dq['coverage']['feed_carparks_car_lots']:,}", f"of {dq['coverage']['master_eps']:,} electronic-parking car parks in the master list"),
        ("Feeds failing a health rule", f"{dq['health']['unhealthy_share']:.0%}", f"{dq['health']['unhealthy']:,} car parks"),
        ("Frozen counters", f"{dq['flatline']['carparks_frozen_count']:,}", f"count unchanged for {dq['flatline']['rule_hours']} h or more while still updating"),
        ("Weekday night occupancy", f"{ut['overall']['weekday_night']:.0%}", "share of car lots occupied, 00:00-05:59"),
        ("Forecast skill vs persistence", f"{fc['skill_vs_persistence']:.0%}", f"next-hour MAE {fc['metrics']['profile_delta']['mae']:.2f} vs {fc['metrics']['persistence']['mae']:.2f} lots"),
    ]
    tiles_html = "".join(f'<div class="tile"><div class="tl">{html.escape(a)}</div><div class="tv">{html.escape(b)}</div>'
                         f'<div class="ts">{html.escape(c)}</div></div>' for a, b, c in tiles)
    body = "".join(f'<section class="card">{_fig_html(fig, fid)}{tbl}</section>' for (fid, fig), tbl in zip(figs, tables))
    ver = po.get_plotlyjs_version()
    return TEMPLATE.format(ver=ver, tiles=tiles_html, body=body, light=json.dumps(LIGHT), dark=json.dumps(DARK),
                           window=f"{dq['window']['start'][:10]} to {dq['window']['end'][:10]}")


TEMPLATE = """<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>HDB Car Park Operations</title>
<script src="https://cdn.plot.ly/plotly-{ver}.min.js" charset="utf-8"></script>
<style>
:root {{ color-scheme: light; --page:#f9f9f7; --surface:#fcfcfb; --ink:#0b0b0b; --ink2:#52514e; --muted:#898781; --border:rgba(11,11,11,0.10); }}
@media (prefers-color-scheme: dark) {{ :root:not([data-theme="light"]) {{ color-scheme: dark; --page:#0d0d0d; --surface:#1a1a19; --ink:#f0efec; --ink2:#c3c2b7; --muted:#898781; --border:rgba(255,255,255,0.10); }} }}
:root[data-theme="dark"] {{ color-scheme: dark; --page:#0d0d0d; --surface:#1a1a19; --ink:#f0efec; --ink2:#c3c2b7; --muted:#898781; --border:rgba(255,255,255,0.10); }}
body {{ margin:0; background:var(--page); color:var(--ink); font-family:system-ui,-apple-system,"Segoe UI",sans-serif; }}
main {{ max-width:1180px; margin:0 auto; padding:24px 16px 48px; }}
h1 {{ font-size:22px; margin:0 0 6px; }} p.lede {{ color:var(--ink2); margin:0 0 18px; max-width:860px; line-height:1.45; }}
.note {{ font-size:13px; color:var(--ink2); border-left:3px solid var(--muted); padding:6px 10px; margin:0 0 18px; }}
.tiles {{ display:grid; grid-template-columns:repeat(auto-fit,minmax(170px,1fr)); gap:10px; margin-bottom:18px; }}
.tile {{ background:var(--surface); border:1px solid var(--border); border-radius:10px; padding:12px 14px; }}
.tl {{ font-size:12px; color:var(--ink2); }} .tv {{ font-size:26px; font-weight:600; margin:4px 0; }} .ts {{ font-size:12px; color:var(--muted); }}
.card {{ background:var(--surface); border:1px solid var(--border); border-radius:10px; padding:10px 12px; margin-bottom:16px; }}
details {{ margin:6px 4px 4px; font-size:13px; color:var(--ink2); }} summary {{ cursor:pointer; }}
.tw {{ max-height:320px; overflow:auto; }} table {{ border-collapse:collapse; font-variant-numeric:tabular-nums; margin-top:6px; }}
th, td {{ text-align:left; padding:3px 10px 3px 0; border-bottom:1px solid var(--border); white-space:nowrap; }}
</style></head>
<body><main>
<h1>HDB car park operations: feed health and utilisation</h1>
<p class="lede">Four weeks of the public car park availability feed ({window}), sampled every half hour, checked against a draft data contract,
then used for occupancy profiles, a next-hour forecast and an EV-charger siting screen.</p>
<p class="note">Personal portfolio desk study on public data.gov.sg and LTA DataMall data, built with AI assistance. Not affiliated with or endorsed by HDB or any agency.
Contains information from HDB Carpark Information, Carpark Availability, Master Plan 2019 Planning Area Boundary and Public Holidays for 2026 (data.gov.sg), made available under the terms of the Singapore Open Data Licence version 1.0.</p>
<div class="tiles">{tiles}</div>
{body}
</main>
<script>
const THEMES = {{ light: {light}, dark: {dark} }};
const STATUS = {{"status-good":"#0ca30c","status-warning":"#fab219","status-serious":"#ec835a","status-critical":"#d03b3b"}};
function mode() {{
  const t = document.documentElement.getAttribute("data-theme");
  if (t === "light" || t === "dark") return t;
  return window.matchMedia && window.matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light";
}}
function apply() {{
  const c = THEMES[mode()];
  document.querySelectorAll(".js-plotly-plot").forEach(gd => {{
    const lay = {{"font.color": c.ink2, "title.font.color": c.ink, "xaxis.gridcolor": c.grid, "yaxis.gridcolor": c.grid,
                  "xaxis.linecolor": c.axis, "yaxis.linecolor": c.axis}};
    Plotly.relayout(gd, lay);
    gd.data.forEach((tr, i) => {{
      const role = tr.meta;
      if (role === "seq") Plotly.restyle(gd, {{"marker.colorscale": [c.seq]}}, [i]);
      else if (role === "outline") Plotly.restyle(gd, {{"line.color": c.axis}}, [i]);
      else if (role && c[role]) Plotly.restyle(gd, tr.type === "bar" ? {{"marker.color": c[role]}} : {{"line.color": c[role], "marker.color": c[role], "marker.line.color": c.surface}}, [i]);
      else if (role && STATUS[role]) Plotly.restyle(gd, {{"marker.color": STATUS[role], "marker.line.color": c.surface}}, [i]);
    }});
  }});
}}
window.addEventListener("load", apply);
if (window.matchMedia) window.matchMedia("(prefers-color-scheme: dark)").addEventListener("change", apply);
</script>
</body></html>
"""


def main() -> None:
    config.DASHBOARD.mkdir(parents=True, exist_ok=True)
    (config.DASHBOARD / "index.html").write_text(build(), encoding="utf-8", newline="\n")
    print("wrote dashboard/index.html")


if __name__ == "__main__":
    main()

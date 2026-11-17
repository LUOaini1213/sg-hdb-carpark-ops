"""Parse data.gov.sg car park availability snapshots into a long table.

One row per (snapshot slot, car park entry, lot type) exactly as reported: values that do not
parse become NaN/NaT so the data-quality checks can count them instead of the parser hiding them.
All times are naive Singapore time (UTC+8).
"""
from __future__ import annotations

import gzip
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pandas as pd

SGT = timezone(timedelta(hours=8))
COLUMNS = ["slot", "api_ts", "carpark", "lot_type", "total", "avail", "update_ts"]


def to_int(value) -> float:
    """'105' -> 105.0; anything that is not a whole number -> NaN."""
    try:
        s = str(value).strip()
        if s.lstrip("-").isdigit():
            return float(int(s))
    except (TypeError, ValueError):
        pass
    return float("nan")


def parse_sgt(value) -> datetime | None:
    """ISO 8601 string to naive SGT; strings without an offset are taken to be SGT already."""
    if not value:
        return None
    try:
        t = datetime.fromisoformat(str(value).strip())
    except ValueError:
        return None
    if t.tzinfo is not None:
        t = t.astimezone(SGT).replace(tzinfo=None)
    return t


def parse_snapshot(obj: dict, slot: datetime) -> tuple[list[tuple], dict]:
    """Rows for one API response, plus snapshot-level metadata."""
    items = obj.get("items") or []
    rows: list[tuple] = []
    meta = {"slot": slot, "api_ts": None, "n_entries": 0}
    if not items:
        return rows, meta
    item = items[0]
    api_ts = parse_sgt(item.get("timestamp"))
    meta["api_ts"] = api_ts
    entries = item.get("carpark_data") or []
    meta["n_entries"] = len(entries)
    for e in entries:
        cp = str(e.get("carpark_number", "")).strip()
        upd = parse_sgt(e.get("update_datetime"))
        for info in e.get("carpark_info") or []:
            rows.append((slot, api_ts, cp, str(info.get("lot_type", "")).strip(),
                         to_int(info.get("total_lots")), to_int(info.get("lots_available")), upd))
    return rows, meta


def frame(rows: list[tuple]) -> pd.DataFrame:
    df = pd.DataFrame(rows, columns=COLUMNS)
    for c in ("slot", "api_ts", "update_ts"):
        df[c] = pd.to_datetime(df[c])
    df["total"] = df["total"].astype(float)
    df["avail"] = df["avail"].astype(float)
    return df


def slots(start: datetime, end: datetime, step_min: int) -> list[datetime]:
    out, t = [], start
    while t <= end:
        out.append(t)
        t += timedelta(minutes=step_min)
    return out


def load_window(raw_dir: Path, start: datetime, end: datetime, step_min: int) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Read every cached snapshot in the window. Missing files become rows in the meta table."""
    rows: list[tuple] = []
    metas = []
    for t in slots(start, end, step_min):
        p = Path(raw_dir) / "availability" / t.strftime("%Y%m%d") / f"{t.strftime('%H%M')}.json.gz"
        if not p.exists():
            metas.append({"slot": t, "api_ts": None, "n_entries": 0, "missing_file": True})
            continue
        with gzip.open(p, "rb") as fh:
            r, m = parse_snapshot(json.loads(fh.read()), t)
        rows.extend(r)
        m["missing_file"] = False
        metas.append(m)
    meta = pd.DataFrame(metas)
    meta["slot"] = pd.to_datetime(meta["slot"])
    meta["api_ts"] = pd.to_datetime(meta["api_ts"])
    return frame(rows), meta

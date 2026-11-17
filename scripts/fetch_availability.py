"""Back-fill historical HDB car park availability snapshots from data.gov.sg.

The v1 endpoint accepts a ``date_time`` parameter and returns the latest snapshot at or
before that time, but only from the same calendar day (asking for 00:00:00 returns an empty
list). Snapshots are taken once a minute at about 36 s past, so the script asks for
``slot + 59 s`` and gets the snapshot of the slot's own minute. It asks for one snapshot every
``--interval-min`` minutes over a fixed window, sequentially, at most one request every
``--min-gap-s`` seconds, and backs off on HTTP 429/5xx. Raw responses are cached gzipped
OUTSIDE the repository (default ``~/.cache/sg-hdb-carpark-ops/availability``); only derived
aggregates are committed.

The run is resumable (existing files are skipped) and ends on its own: every snapshot gets a
bounded number of attempts, then the script writes a summary line and exits.

Usage:
  python scripts/fetch_availability.py --start 2026-10-19T00:00:00 --end 2026-11-15T23:30:00
"""
from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import os
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta
from pathlib import Path

API = "https://api.data.gov.sg/v1/transport/carpark-availability"
USER_AGENT = "sg-hdb-carpark-ops/0.1 (portfolio desk study; polite back-fill)"
QUERY_OFFSET_S = 59          # ask for 59 s past the slot to get the snapshot taken during the slot's minute
DEFAULT_MIN_GAP_S = 2.0      # at most one request every two seconds


def default_raw_dir() -> Path:
    return Path(os.environ.get("HDBCP_RAW_DIR", Path.home() / ".cache" / "sg-hdb-carpark-ops"))


def targets(start: datetime, end: datetime, step: timedelta) -> list[datetime]:
    out, t = [], start
    while t <= end:
        out.append(t)
        t += step
    return out


def snapshot_path(raw_dir: Path, t: datetime) -> Path:
    return raw_dir / "availability" / t.strftime("%Y%m%d") / f"{t.strftime('%H%M')}.json.gz"


def query_time(t: datetime) -> datetime:
    """The time sent to the API for slot ``t``: 59 s into the slot's minute."""
    return t.replace(second=0, microsecond=0) + timedelta(seconds=QUERY_OFFSET_S)


def fetch_one(t: datetime, timeout: float) -> tuple[int, bytes, dict]:
    url = f"{API}?date_time={query_time(t).strftime('%Y-%m-%dT%H:%M:%S')}"
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, r.read(), dict(r.headers)
    except urllib.error.HTTPError as e:
        return e.code, e.read() if e.fp else b"", dict(e.headers or {})


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--start", required=True, help="first target time, SGT, e.g. 2026-10-19T00:00:00")
    ap.add_argument("--end", required=True, help="last target time, SGT, inclusive")
    ap.add_argument("--interval-min", type=int, default=30)
    ap.add_argument("--raw-dir", type=Path, default=default_raw_dir())
    ap.add_argument("--min-gap-s", type=float, default=DEFAULT_MIN_GAP_S, help="minimum seconds between request starts")
    ap.add_argument("--attempts", type=int, default=6)
    ap.add_argument("--timeout", type=float, default=60.0)
    args = ap.parse_args(argv)

    start = datetime.fromisoformat(args.start)
    end = datetime.fromisoformat(args.end)
    todo = targets(start, end, timedelta(minutes=args.interval_min))
    manifest = args.raw_dir / "availability" / "manifest.jsonl"
    manifest.parent.mkdir(parents=True, exist_ok=True)
    print(f"{len(todo)} target times {start} .. {end}; raw dir {args.raw_dir}", flush=True)

    got = skipped = failed = empty = 0
    last_start = 0.0

    def log(rec: dict) -> None:
        rec["fetched_at"] = datetime.now().astimezone().isoformat(timespec="seconds")
        with manifest.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(rec) + "\n")

    for i, t in enumerate(todo, 1):
        path = snapshot_path(args.raw_dir, t)
        if path.exists():
            skipped += 1
            continue
        path.parent.mkdir(parents=True, exist_ok=True)
        outcome = "failed"
        for attempt in range(1, args.attempts + 1):
            wait = args.min_gap_s - (time.monotonic() - last_start)
            if wait > 0:
                time.sleep(wait)
            last_start = time.monotonic()
            try:
                status, body, headers = fetch_one(t, args.timeout)
            except Exception as e:  # network error: back off and retry
                status, body, headers = -1, str(e).encode(), {}
            items = None
            if status == 200:
                try:
                    items = json.loads(body).get("items") or []
                except ValueError:
                    items = None
            if items:
                tmp = path.with_suffix(".tmp")
                with gzip.open(tmp, "wb") as fh:
                    fh.write(body)
                os.replace(tmp, path)
                log({"target": t.isoformat(), "status": status, "bytes": len(body),
                     "sha256": hashlib.sha256(body).hexdigest(),
                     "api_timestamp": items[0].get("timestamp"),
                     "n_carparks": len(items[0].get("carpark_data", [])), "attempts": attempt})
                outcome = "ok"
                break
            if items == [] and attempt >= 3:  # the API has no snapshot for this minute
                outcome = "empty"
                break
            retry_after = headers.get("Retry-After") or headers.get("retry-after")
            if items == []:
                backoff = 5.0
            elif retry_after and str(retry_after).isdigit():
                backoff = float(retry_after)
            else:
                backoff = min(300.0, 15.0 * 2 ** (attempt - 1))
            print(f"  {t} attempt {attempt}: status {status}; backing off {backoff:.0f}s", flush=True)
            time.sleep(backoff)
        if outcome == "ok":
            got += 1
        else:
            failed += outcome == "failed"
            empty += outcome == "empty"
            log({"target": t.isoformat(), "status": outcome})
        if i % 48 == 0:
            print(f"{i}/{len(todo)} done (new {got}, cached {skipped}, empty {empty}, failed {failed})", flush=True)
    print(f"FINISHED new {got}, cached {skipped}, empty {empty}, failed {failed} of {len(todo)}", flush=True)
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

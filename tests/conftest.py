import sys
from datetime import datetime, timedelta
from pathlib import Path

import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = Path(__file__).resolve().parent / "fixtures"
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from hdbcp import config, feed  # noqa: E402

T0 = datetime(2026, 11, 10, 8, 0)


@pytest.fixture
def rules():
    return config.rules()


def series(carpark, values, start=T0, step_min=30, update="advancing", total=100.0, lot_type="C"):
    """Long records for one car park: one value per slot (None = missing snapshot).

    update: 'advancing' -> update_ts = slot + 20 s; 'frozen' -> update_ts = start;
            an int -> update_ts = slot - that many minutes.
    """
    rows = []
    for i, v in enumerate(values):
        if v is None:
            continue
        slot = start + timedelta(minutes=step_min * i)
        api = slot + timedelta(seconds=36)
        if update == "advancing":
            upd = slot + timedelta(seconds=20)
        elif update == "frozen":
            upd = start
        else:
            upd = slot - timedelta(minutes=update)
        rows.append((slot, api, carpark, lot_type, float(total), float(v), upd))
    return feed.frame(rows)


def concat(*frames):
    return pd.concat(frames, ignore_index=True)

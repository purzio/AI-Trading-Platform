# ─────────────────────────────────────────────
#  webapp / data.py
#  CSV-backed OHLC loader for the dashboard.
#  Reads the LATEST CSV that the gathering step wrote under
#  Data/Market Data/<symbol>/<TF>/, so the widget always shows
#  the same bars the rest of the pipeline is working from.
# ─────────────────────────────────────────────
import logging
from pathlib import Path
from typing import List, Tuple

import pandas as pd

log = logging.getLogger(__name__)


# Dashboard tab label  →  folder name used under Data/Market Data/<symbol>/
# The project stores monthly bars as 'MN' (no '1'), matching Data/Config/Timeframe.txt.
TIMEFRAMES: List[Tuple[str, str]] = [
    ("1 Min",   "M1"),
    ("5 Min",   "M5"),
    ("15 Min",  "M15"),
    ("30 Min",  "M30"),
    ("1 Hour",  "H1"),
    ("4 Hours", "H4"),
    ("Daily",   "D1"),
    ("Weekly",  "W1"),
    ("Monthly", "MN"),
]
_VALID_KEYS = {k for _, k in TIMEFRAMES}


class CSVUnavailable(RuntimeError):
    """Raised when no usable CSV is available for the requested symbol/timeframe."""


def market_data_root(project_root: Path) -> Path:
    return project_root / "Data" / "Market Data"


def latest_csv(project_root: Path, symbol: str, tf_key: str) -> Path:
    folder = market_data_root(project_root) / symbol / tf_key
    if not folder.exists():
        raise CSVUnavailable(
            f"No data folder yet for {symbol}/{tf_key}. "
            f"Run step 1 (Gathering Information) first."
        )
    csvs = sorted(folder.glob("*.csv"))
    if not csvs:
        raise CSVUnavailable(
            f"No CSV files in Data/Market Data/{symbol}/{tf_key}."
        )
    # Filenames embed YYYYMMDD_HHMMSS, so alphabetic sort == chronological.
    return csvs[-1]


def fetch_ohlc(project_root: Path, symbol: str, tf_key: str,
               bars: int = 300) -> pd.DataFrame:
    if tf_key not in _VALID_KEYS:
        raise ValueError(f"Unknown timeframe key '{tf_key}'")

    csv_path = latest_csv(project_root, symbol, tf_key)
    df = pd.read_csv(csv_path)

    # Different pipeline steps emit slightly different column casing:
    #   Step 1 (Gathering Information) -> 'time, open, high, low, close, ...'
    #   Step 2 (Elaborate CSV)         -> 'time, Open, High, Low, Close, ...'
    # Normalize to lowercase so the rest of the loader is case-insensitive.
    df.columns = [str(c).strip().lower() for c in df.columns]

    if "time" not in df.columns:
        raise CSVUnavailable(
            f"CSV {csv_path.name} is missing the 'time' column."
        )

    required = {"open", "high", "low", "close"}
    missing = required - set(df.columns)
    if missing:
        raise CSVUnavailable(
            f"CSV {csv_path.name} is missing OHLC columns: "
            f"{sorted(missing)}. Found columns: {list(df.columns)[:12]}..."
        )

    df["time"] = pd.to_datetime(df["time"], utc=True, errors="coerce")
    df = df.dropna(subset=["time"]).set_index("time").sort_index()
    df = df.tail(bars).copy()

    if len(df) < 50:
        raise CSVUnavailable(
            f"Not enough bars in {csv_path.name}: need at least 50, "
            f"got {len(df)}. Increase TimeFrameCount.txt or wait for "
            f"more data."
        )
    return df

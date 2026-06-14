# ─────────────────────────────────────────────
#  Backtest / data_loader.py
#  Builds continuous per-timeframe history from the overlapping CSV
#  downloads in Data/Market Data/<symbol>/<TF>/ (each file is the last
#  N bars at its download time; union of files = the full history kept
#  by the retention policy).
# ─────────────────────────────────────────────

from pathlib import Path
from typing import Dict, Optional

import pandas as pd

# Bar duration in seconds, used to compute when a bar is CLOSED.
TF_SECONDS = {
    "M1": 60, "M5": 300, "M15": 900, "M30": 1800,
    "H1": 3600, "H4": 14400, "D1": 86400, "W1": 604800, "MN": 2592000,
}

# OHLC name normalization (step-1 raw files are lowercase, elaborated
# files are Title case; strategies expect Title case).
_RENAMES = {"open": "Open", "high": "High", "low": "Low", "close": "Close",
            "time": "time"}


def load_tf_history(market_dir: Path, symbol: str, tf: str) -> Optional[pd.DataFrame]:
    """Union of all CSVs for one symbol/timeframe, deduped on bar time."""
    folder = market_dir / symbol / tf
    if not folder.exists():
        return None
    frames = []
    for csv in sorted(folder.glob("*.csv")):
        try:
            df = pd.read_csv(csv)
        except (OSError, pd.errors.EmptyDataError, pd.errors.ParserError):
            continue
        df = df.rename(columns={c: _RENAMES.get(c, c) for c in df.columns})
        if "time" not in df.columns or "Close" not in df.columns:
            continue
        frames.append(df)
    if not frames:
        return None

    merged = pd.concat(frames, ignore_index=True)
    merged["time"] = pd.to_datetime(merged["time"], errors="coerce")
    merged = merged.dropna(subset=["time", "Close"])
    # Later downloads carry indicator columns for the same bars - keep last.
    merged = merged.drop_duplicates(subset=["time"], keep="last")
    merged = merged.sort_values("time").reset_index(drop=True)
    return merged


def load_symbol_history(market_dir: Path, symbol: str,
                        timeframes=("D1", "H4", "H1", "M30", "M15"),
                        ) -> Dict[str, pd.DataFrame]:
    """history per TF; missing TFs are simply absent from the dict."""
    out = {}
    for tf in timeframes:
        df = load_tf_history(market_dir, symbol, tf)
        if df is not None and len(df) >= 10:
            out[tf] = df
    return out

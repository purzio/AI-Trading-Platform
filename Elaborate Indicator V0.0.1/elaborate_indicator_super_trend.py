from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd


ATR_PERIOD = 10
ATR_MULTIPLIER = 3.0
USE_TRADINGVIEW_ATR = True
SIGNAL_COLUMN = "SuperTrend_Signal"


def normalize_ohlc_columns(df: pd.DataFrame) -> pd.DataFrame:
    rename_map: dict[str, str] = {}
    for column in df.columns:
        lowered = column.strip().lower()
        if lowered == "time":
            rename_map[column] = "time"
        elif lowered == "open":
            rename_map[column] = "open"
        elif lowered == "high":
            rename_map[column] = "high"
        elif lowered == "low":
            rename_map[column] = "low"
        elif lowered == "close":
            rename_map[column] = "close"

    out = df.rename(columns=rename_map).copy()
    required = {"time", "open", "high", "low", "close"}
    missing = required.difference(out.columns)
    if missing:
        raise ValueError(f"Missing required columns: {sorted(missing)}")

    out["time"] = pd.to_datetime(out["time"], errors="coerce")
    for column in ["open", "high", "low", "close"]:
        out[column] = pd.to_numeric(out[column], errors="coerce")

    out = out.dropna(subset=["time", "open", "high", "low", "close"])
    return out.sort_values("time").reset_index(drop=True)


def rma(series: pd.Series, period: int) -> pd.Series:
    values = series.to_numpy(dtype=float)
    out = np.full(values.shape[0], np.nan, dtype=float)
    alpha = 1.0 / period

    first_valid_index = period - 1
    if values.shape[0] <= first_valid_index:
        return pd.Series(out, index=series.index)

    seed = np.nanmean(values[:period])
    if np.isnan(seed):
        return pd.Series(out, index=series.index)

    out[first_valid_index] = seed
    for i in range(first_valid_index + 1, values.shape[0]):
        current = values[i]
        previous = out[i - 1]
        out[i] = previous if np.isnan(current) else previous + alpha * (current - previous)

    return pd.Series(out, index=series.index)


def calculate_supertrend_components(
    df: pd.DataFrame,
    period: int = ATR_PERIOD,
    multiplier: float = ATR_MULTIPLIER,
) -> pd.DataFrame:
    out = df.copy()
    prev_close = out["close"].shift(1)

    true_range = pd.concat(
        [
            (out["high"] - out["low"]).abs(),
            (out["high"] - prev_close).abs(),
            (out["low"] - prev_close).abs(),
        ],
        axis=1,
    ).max(axis=1)

    atr = rma(true_range, period) if USE_TRADINGVIEW_ATR else true_range.rolling(period).mean()
    source = (out["high"] + out["low"]) / 2.0
    up = source - (multiplier * atr)
    down = source + (multiplier * atr)

    final_up = np.full(len(out), np.nan, dtype=float)
    final_down = np.full(len(out), np.nan, dtype=float)
    trend = np.full(len(out), 1, dtype=int)
    close_values = out["close"].to_numpy(dtype=float)
    up_values = up.to_numpy(dtype=float)
    down_values = down.to_numpy(dtype=float)

    for i in range(len(out)):
        if np.isnan(up_values[i]) or np.isnan(down_values[i]):
            if i > 0:
                final_up[i] = final_up[i - 1]
                final_down[i] = final_down[i - 1]
                trend[i] = trend[i - 1]
            continue

        if i == 0 or np.isnan(final_up[i - 1]):
            final_up[i] = up_values[i]
            final_down[i] = down_values[i]
            trend[i] = 1
            continue

        final_up[i] = max(up_values[i], final_up[i - 1]) if close_values[i - 1] > final_up[i - 1] else up_values[i]
        final_down[i] = min(down_values[i], final_down[i - 1]) if close_values[i - 1] < final_down[i - 1] else down_values[i]

        previous_trend = trend[i - 1]
        if previous_trend == -1 and close_values[i] > final_down[i - 1]:
            trend[i] = 1
        elif previous_trend == 1 and close_values[i] < final_up[i - 1]:
            trend[i] = -1
        else:
            trend[i] = previous_trend

    out["supertrend_trend"] = trend
    return out


def generate_supertrend_signal(df: pd.DataFrame) -> pd.Series:
    trend = df["supertrend_trend"]
    signals = np.where(trend.eq(1), "Buy", "Sell")
    return pd.Series(signals, index=df.index, name=SIGNAL_COLUMN)


def append_supertrend_signal(raw_df: pd.DataFrame) -> pd.DataFrame:
    normalized = normalize_ohlc_columns(raw_df)
    calculated = calculate_supertrend_components(normalized)
    signal_frame = calculated[["time"]].copy()
    signal_frame[SIGNAL_COLUMN] = generate_supertrend_signal(calculated)

    raw_with_time = raw_df.copy()
    time_column = next((column for column in raw_with_time.columns if column.strip().lower() == "time"), None)
    if time_column is None:
        raise ValueError("Missing required 'time' column in raw CSV data.")

    raw_with_time["_supertrend_time_key"] = pd.to_datetime(raw_with_time[time_column], errors="coerce")
    raw_with_time = raw_with_time.drop(columns=[SIGNAL_COLUMN], errors="ignore")
    merged = raw_with_time.merge(
        signal_frame.rename(columns={"time": "_supertrend_time_key"}),
        on="_supertrend_time_key",
        how="left",
    )
    aligned_signals = merged[SIGNAL_COLUMN].fillna("Buy").astype(object)

    out = raw_df.drop(columns=[SIGNAL_COLUMN], errors="ignore").copy()
    out[SIGNAL_COLUMN] = aligned_signals
    return out


def find_latest_csv(market_data_path: Path, symbol: str, timeframe: str) -> Path | None:
    timeframe_dir = market_data_path / symbol / timeframe
    if not timeframe_dir.exists():
        return None

    csv_files = list(timeframe_dir.glob("*.csv"))
    if not csv_files:
        return None
    return max(csv_files, key=lambda path: path.stat().st_mtime)


def process_csv_file(csv_path: Path) -> tuple[pd.DataFrame, str]:
    raw_df = pd.read_csv(csv_path)
    previous_signal = raw_df[SIGNAL_COLUMN].copy() if SIGNAL_COLUMN in raw_df.columns else None
    processed_df = append_supertrend_signal(raw_df)

    status = "Modified"
    if previous_signal is not None and previous_signal.fillna("").astype(str).equals(processed_df[SIGNAL_COLUMN].fillna("").astype(str)):
        status = "Analyzed"

    processed_df.to_csv(csv_path, index=False)
    return processed_df, status


def process_and_save(
    market_data_path: Path,
    symbol: str,
    timeframe: str,
    row_count: int,
) -> tuple[pd.DataFrame | None, bool, str, list[str]]:
    log_steps: list[str] = []
    latest_file = find_latest_csv(market_data_path, symbol, timeframe)

    if latest_file is None:
        return None, False, "Missing", ["[!] No CSV found."]

    try:
        log_steps.append(f"[>] Step 1: Reading {latest_file.name}")
        processed_df, status = process_csv_file(latest_file)
        log_steps.append("[~] Step 2: Standardizing OHLC columns.")
        log_steps.append("[~] Step 3: Calculating SuperTrend ATR and trend state.")
        log_steps.append(f"[+] Step 4: Saving CSV with {SIGNAL_COLUMN}.")

        output = processed_df.tail(row_count).copy()
        latest_signal = str(output[SIGNAL_COLUMN].iloc[-1]) if not output.empty else "Hold"
        alert = latest_signal in {"Buy", "Sell"}
        return output, alert, status, log_steps
    except Exception as exc:
        return None, False, "Error", [f"[!] Error: {exc}"]

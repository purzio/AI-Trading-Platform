# ─────────────────────────────────────────────
#  Indicators / basic.py
#  Building blocks reused everywhere else.
# ─────────────────────────────────────────────
import numpy as np
import pandas as pd


def sma(series: pd.Series, period: int) -> pd.Series:
    return series.rolling(period).mean()


def ema(series: pd.Series, period: int) -> pd.Series:
    return series.ewm(span=period, adjust=False).mean()


def true_range(df: pd.DataFrame) -> pd.Series:
    hi, lo, cl = df["high"], df["low"], df["close"]
    prev_cl = cl.shift(1)
    return pd.concat([
        hi - lo,
        (hi - prev_cl).abs(),
        (lo - prev_cl).abs(),
    ], axis=1).max(axis=1)


def atr(df: pd.DataFrame, period: int = 14) -> pd.Series:
    return true_range(df).ewm(alpha=1 / period, adjust=False).mean()


def add_indicators(df: pd.DataFrame, fast: int, slow: int, atr_p: int) -> pd.DataFrame:
    """LTF indicator stack."""
    df = df.copy()
    df["fast_ema"] = ema(df["close"], fast)
    df["slow_ema"] = ema(df["close"], slow)
    df["atr"]      = atr(df, atr_p)

    prev_fast = df["fast_ema"].shift(1)
    prev_slow = df["slow_ema"].shift(1)
    df["cross"] = np.where(
        (prev_fast <= prev_slow) & (df["fast_ema"] > df["slow_ema"]),  1,
        np.where(
            (prev_fast >= prev_slow) & (df["fast_ema"] < df["slow_ema"]), -1, 0
        )
    )
    return df


def htf_trend(df: pd.DataFrame, ema_period: int) -> int:
    """+1 bullish / -1 bearish / 0 neutral on the last CLOSED bar."""
    if len(df) < ema_period + 5:
        return 0
    df = df.copy()
    df["ema"] = ema(df["close"], ema_period)
    last = df.iloc[-2]
    if pd.isna(last["ema"]):
        return 0
    return 1 if last["close"] > last["ema"] else -1

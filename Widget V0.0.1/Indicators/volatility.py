# ─────────────────────────────────────────────
#  Indicators / volatility.py
#  ATR (with volatility classification) and Highs/Lows breakout.
#
#  ATR action ("More Volatility" / "Less Volatility") is informational —
#  it does NOT count toward the Buy/Sell verdict.
# ─────────────────────────────────────────────
from typing import Tuple
import pandas as pd

from .basic import atr as atr_series


def atr_classified(df: pd.DataFrame, period: int = 14) -> Tuple[float, str]:
    a = atr_series(df, period)
    v = float(a.iloc[-1])
    prev_avg = float(a.iloc[-period - 1:-1].mean())
    if v > prev_avg:
        return v, "More Volatility"
    return v, "Less Volatility"


def highs_lows(df: pd.DataFrame, period: int = 14) -> Tuple[float, str]:
    """
    Highs/Lows: signal on where price sits within the N-bar range.
      > 0  → upper half (closer to the highs)  → Buy
      < 0  → lower half (closer to the lows)   → Sell
    """
    hh = df["high"].rolling(period).max()
    ll = df["low"].rolling(period).min()
    last_close = float(df["close"].iloc[-1])
    last_hh = float(hh.iloc[-1])
    last_ll = float(ll.iloc[-1])
    mid = (last_hh + last_ll) / 2
    v = last_close - mid
    if v > 0:
        return v, "Buy"
    if v < 0:
        return v, "Sell"
    return v, "Neutral"

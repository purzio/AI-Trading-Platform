# ─────────────────────────────────────────────
#  Indicators / trend.py
#  MACD, ADX, Bull/Bear Power. Each returns (value, action).
# ─────────────────────────────────────────────
from typing import Tuple
import numpy as np
import pandas as pd

from .basic import ema, true_range


def macd(df: pd.DataFrame, fast: int = 12, slow: int = 26, signal: int = 9) -> Tuple[float, str]:
    macd_line = ema(df["close"], fast) - ema(df["close"], slow)
    signal_line = ema(macd_line, signal)
    v = float(macd_line.iloc[-1])
    sig = float(signal_line.iloc[-1])
    if v > sig:
        return v, "Buy"
    if v < sig:
        return v, "Sell"
    return v, "Neutral"


def adx(df: pd.DataFrame, period: int = 14) -> Tuple[float, str]:
    up_move   = df["high"].diff()
    down_move = -df["low"].diff()
    plus_dm  = np.where((up_move > down_move) & (up_move > 0),   up_move,   0.0)
    minus_dm = np.where((down_move > up_move) & (down_move > 0), down_move, 0.0)

    tr = true_range(df)
    atr_s = tr.ewm(alpha=1 / period, adjust=False).mean()
    plus_di  = 100 * pd.Series(plus_dm,  index=df.index).ewm(alpha=1 / period, adjust=False).mean() / atr_s
    minus_di = 100 * pd.Series(minus_dm, index=df.index).ewm(alpha=1 / period, adjust=False).mean() / atr_s

    dx = 100 * (plus_di - minus_di).abs() / (plus_di + minus_di).replace(0, np.nan)
    adx_s = dx.ewm(alpha=1 / period, adjust=False).mean()

    v = float(adx_s.iloc[-1])
    p_di = float(plus_di.iloc[-1])
    m_di = float(minus_di.iloc[-1])
    if v < 20:
        return v, "Neutral"
    if p_di > m_di:
        return v, "Buy"
    if m_di > p_di:
        return v, "Sell"
    return v, "Neutral"


def bull_bear_power(df: pd.DataFrame, period: int = 13) -> Tuple[float, str]:
    e = ema(df["close"], period)
    bull = df["high"] - e
    bear = df["low"]  - e
    v = float((bull + bear).iloc[-1])
    if v > 0:
        return v, "Buy"
    if v < 0:
        return v, "Sell"
    return v, "Neutral"

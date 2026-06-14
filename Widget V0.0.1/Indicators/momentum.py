# ─────────────────────────────────────────────
#  Indicators / momentum.py
#  Oscillators: RSI, Stochastic, StochRSI, Williams %R, CCI, ROC,
#  Ultimate Oscillator. Each returns (value, action).
#
#  Action vocabulary:
#    Buy / Sell / Neutral      → counted in the verdict
#    Overbought / Oversold     → informational, NOT counted
# ─────────────────────────────────────────────
from typing import Tuple
import numpy as np
import pandas as pd

from .basic import ema, sma


def rsi(df: pd.DataFrame, period: int = 14) -> Tuple[float, str]:
    delta = df["close"].diff()
    gain = delta.clip(lower=0)
    loss = (-delta).clip(lower=0)
    avg_gain = gain.ewm(alpha=1 / period, adjust=False).mean()
    avg_loss = loss.ewm(alpha=1 / period, adjust=False).mean()
    rs = avg_gain / avg_loss.replace(0, np.nan)
    rsi_val = 100 - (100 / (1 + rs))
    v = float(rsi_val.iloc[-1])
    if v >= 70:
        return v, "Overbought"
    if v <= 30:
        return v, "Oversold"
    if v > 50:
        return v, "Buy"
    if v < 50:
        return v, "Sell"
    return v, "Neutral"


def stochastic(df: pd.DataFrame, k_period: int = 9, d_period: int = 6) -> Tuple[float, str]:
    low_min  = df["low"].rolling(k_period).min()
    high_max = df["high"].rolling(k_period).max()
    k = 100 * (df["close"] - low_min) / (high_max - low_min)
    d = k.rolling(d_period).mean()
    v = float(d.iloc[-1])
    cur_k = float(k.iloc[-1])
    if v >= 80:
        return v, "Overbought"
    if v <= 20:
        return v, "Oversold"
    if cur_k > v:
        return v, "Buy"
    if cur_k < v:
        return v, "Sell"
    return v, "Neutral"


def stoch_rsi(df: pd.DataFrame, period: int = 14) -> Tuple[float, str]:
    delta = df["close"].diff()
    gain = delta.clip(lower=0).ewm(alpha=1 / period, adjust=False).mean()
    loss = (-delta).clip(lower=0).ewm(alpha=1 / period, adjust=False).mean()
    rs = gain / loss.replace(0, np.nan)
    rsi_s = 100 - (100 / (1 + rs))
    rsi_min = rsi_s.rolling(period).min()
    rsi_max = rsi_s.rolling(period).max()
    sr = 100 * (rsi_s - rsi_min) / (rsi_max - rsi_min)
    v = float(sr.iloc[-1])
    if v >= 80:
        return v, "Overbought"
    if v <= 20:
        return v, "Oversold"
    if v > 50:
        return v, "Buy"
    if v < 50:
        return v, "Sell"
    return v, "Neutral"


def williams_r(df: pd.DataFrame, period: int = 14) -> Tuple[float, str]:
    high_max = df["high"].rolling(period).max()
    low_min  = df["low"].rolling(period).min()
    wr = -100 * (high_max - df["close"]) / (high_max - low_min)
    v = float(wr.iloc[-1])
    if v >= -20:
        return v, "Overbought"
    if v <= -80:
        return v, "Oversold"
    if v > -50:
        return v, "Buy"
    if v < -50:
        return v, "Sell"
    return v, "Neutral"


def cci(df: pd.DataFrame, period: int = 14) -> Tuple[float, str]:
    tp = (df["high"] + df["low"] + df["close"]) / 3
    ma = tp.rolling(period).mean()
    md = (tp - ma).abs().rolling(period).mean()
    cci_s = (tp - ma) / (0.015 * md.replace(0, np.nan))
    v = float(cci_s.iloc[-1])
    if v > 0:
        return v, "Buy"
    if v < 0:
        return v, "Sell"
    return v, "Neutral"


def roc(df: pd.DataFrame, period: int = 10) -> Tuple[float, str]:
    r = (df["close"] / df["close"].shift(period) - 1) * 100
    v = float(r.iloc[-1])
    if v > 0:
        return v, "Buy"
    if v < 0:
        return v, "Sell"
    return v, "Neutral"


def ultimate_oscillator(df: pd.DataFrame,
                        p1: int = 7, p2: int = 14, p3: int = 28) -> Tuple[float, str]:
    cl_prev = df["close"].shift(1)
    bp = df["close"] - pd.concat([df["low"], cl_prev], axis=1).min(axis=1)
    tr = pd.concat([
        df["high"] - df["low"],
        (df["high"] - cl_prev).abs(),
        (df["low"]  - cl_prev).abs(),
    ], axis=1).max(axis=1)
    avg1 = bp.rolling(p1).sum() / tr.rolling(p1).sum()
    avg2 = bp.rolling(p2).sum() / tr.rolling(p2).sum()
    avg3 = bp.rolling(p3).sum() / tr.rolling(p3).sum()
    uo = 100 * (4 * avg1 + 2 * avg2 + avg3) / 7
    v = float(uo.iloc[-1])
    if v >= 70:
        return v, "Overbought"
    if v <= 30:
        return v, "Oversold"
    if v > 50:
        return v, "Buy"
    if v < 50:
        return v, "Sell"
    return v, "Neutral"

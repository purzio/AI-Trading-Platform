# ─────────────────────────────────────────────
#  Indicators / pivots.py
#  Classic, Fibonacci, Camarilla, Woodie's and DeMark's pivots.
#  All five use the PREVIOUS bar's H/L/C (and O for DeMark) so the
#  values are stable until the bar closes.
# ─────────────────────────────────────────────
from typing import Dict, Optional
import pandas as pd


def _prev_ohlc(df: pd.DataFrame) -> Optional[Dict[str, float]]:
    if len(df) < 2:
        return None
    row = df.iloc[-2]
    return {
        "open":  float(row["open"]),
        "high":  float(row["high"]),
        "low":   float(row["low"]),
        "close": float(row["close"]),
    }


def classic(df: pd.DataFrame) -> Optional[Dict[str, float]]:
    p = _prev_ohlc(df)
    if not p:
        return None
    H, L, C = p["high"], p["low"], p["close"]
    P = (H + L + C) / 3
    return {
        "S3": L - 2 * (H - P),
        "S2": P - (H - L),
        "S1": 2 * P - H,
        "P":  P,
        "R1": 2 * P - L,
        "R2": P + (H - L),
        "R3": H + 2 * (P - L),
    }


def fibonacci(df: pd.DataFrame) -> Optional[Dict[str, float]]:
    p = _prev_ohlc(df)
    if not p:
        return None
    H, L, C = p["high"], p["low"], p["close"]
    P = (H + L + C) / 3
    rng = H - L
    return {
        "S3": P - 1.000 * rng,
        "S2": P - 0.618 * rng,
        "S1": P - 0.382 * rng,
        "P":  P,
        "R1": P + 0.382 * rng,
        "R2": P + 0.618 * rng,
        "R3": P + 1.000 * rng,
    }


def camarilla(df: pd.DataFrame) -> Optional[Dict[str, float]]:
    p = _prev_ohlc(df)
    if not p:
        return None
    H, L, C = p["high"], p["low"], p["close"]
    P = (H + L + C) / 3
    rng = H - L
    return {
        "S3": C - rng * 1.1 / 4,
        "S2": C - rng * 1.1 / 6,
        "S1": C - rng * 1.1 / 12,
        "P":  P,
        "R1": C + rng * 1.1 / 12,
        "R2": C + rng * 1.1 / 6,
        "R3": C + rng * 1.1 / 4,
    }


def woodie(df: pd.DataFrame) -> Optional[Dict[str, float]]:
    p = _prev_ohlc(df)
    if not p:
        return None
    H, L, C = p["high"], p["low"], p["close"]
    P = (H + L + 2 * C) / 4
    return {
        "S3": L - 2 * (H - P),
        "S2": P - (H - L),
        "S1": 2 * P - H,
        "P":  P,
        "R1": 2 * P - L,
        "R2": P + (H - L),
        "R3": H + 2 * (P - L),
    }


def demark(df: pd.DataFrame) -> Optional[Dict[str, float]]:
    """DeMark only defines S1, P, R1 — the rest are left as None."""
    p = _prev_ohlc(df)
    if not p:
        return None
    O, H, L, C = p["open"], p["high"], p["low"], p["close"]
    if C < O:
        X = H + 2 * L + C
    elif C > O:
        X = 2 * H + L + C
    else:
        X = H + L + 2 * C
    P  = X / 4
    R1 = X / 2 - L
    S1 = X / 2 - H
    return {
        "S3": None,
        "S2": None,
        "S1": S1,
        "P":  P,
        "R1": R1,
        "R2": None,
        "R3": None,
    }


def all_pivots(df: pd.DataFrame) -> Dict[str, Optional[Dict[str, float]]]:
    return {
        "Classic":   classic(df),
        "Fibonacci": fibonacci(df),
        "Camarilla": camarilla(df),
        "Woodie's":  woodie(df),
        "DeMark's":  demark(df),
    }

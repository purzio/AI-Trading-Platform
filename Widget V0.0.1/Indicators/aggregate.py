# ─────────────────────────────────────────────
#  Indicators / aggregate.py
#  Orchestrates the per-bar calculation of all indicators + MAs + pivots
#  and produces the investing.com-style Buy/Sell counts and verdicts.
# ─────────────────────────────────────────────
from datetime import datetime, timezone
from typing import Dict, List, Tuple, Any, Optional
import math

import pandas as pd


def _safe(v: Optional[float], digits: int = 4) -> Optional[float]:
    """NaN/inf → None so the dashboard's JSON stays valid."""
    if v is None:
        return None
    if isinstance(v, float) and (math.isnan(v) or math.isinf(v)):
        return None
    return round(float(v), digits)


from .basic import sma, ema
from .momentum import (
    rsi, stochastic, stoch_rsi, williams_r, cci, roc, ultimate_oscillator
)
from .trend import macd, adx, bull_bear_power
from .volatility import atr_classified, highs_lows
from .pivots import all_pivots


COUNTED_BUY  = {"Buy"}
COUNTED_SELL = {"Sell"}


def verdict(buys: int, sells: int) -> str:
    if buys >= 7 and sells <= 2:
        return "Strong Buy"
    if sells >= 7 and buys <= 2:
        return "Strong Sell"
    diff = buys - sells
    if diff >= 2:
        return "Buy"
    if diff <= -2:
        return "Sell"
    return "Neutral"


def _count(actions: List[str]) -> Tuple[int, int, int]:
    buys  = sum(1 for a in actions if a in COUNTED_BUY)
    sells = sum(1 for a in actions if a in COUNTED_SELL)
    neutral = len(actions) - buys - sells
    return buys, sells, neutral


def _build_indicators(df: pd.DataFrame) -> List[Dict[str, Any]]:
    spec = [
        ("RSI(14)",             rsi(df, 14)),
        ("STOCH(9,6)",          stochastic(df, 9, 6)),
        ("STOCHRSI(14)",        stoch_rsi(df, 14)),
        ("MACD(12,26)",         macd(df, 12, 26, 9)),
        ("ADX(14)",             adx(df, 14)),
        ("Williams %R",         williams_r(df, 14)),
        ("CCI(14)",             cci(df, 14)),
        ("ATR(14)",             atr_classified(df, 14)),
        ("Highs/Lows(14)",      highs_lows(df, 14)),
        ("Ultimate Oscillator", ultimate_oscillator(df, 7, 14, 28)),
        ("ROC",                 roc(df, 10)),
        ("Bull/Bear Power(13)", bull_bear_power(df, 13)),
    ]
    return [
        {"name": name, "value": _safe(value), "action": action}
        for name, (value, action) in spec
    ]


def _build_moving_averages(df: pd.DataFrame) -> List[Dict[str, Any]]:
    periods = [5, 10, 20, 50, 100, 200]
    close = df["close"]
    last_close = float(close.iloc[-1])
    rows = []
    for p in periods:
        s_val = float(sma(close, p).iloc[-1])
        e_val = float(ema(close, p).iloc[-1])
        s_action = "Buy" if last_close > s_val else "Sell"
        e_action = "Buy" if last_close > e_val else "Sell"
        rows.append({
            "name": f"MA{p}",
            "simple":      {"value": _safe(s_val), "action": s_action},
            "exponential": {"value": _safe(e_val), "action": e_action},
        })
    return rows


def _summary_block(actions: List[str]) -> Dict[str, Any]:
    buys, sells, neutral = _count(actions)
    return {
        "verdict": verdict(buys, sells),
        "buy": buys,
        "sell": sells,
        "neutral": neutral,
    }


def analyze(df: pd.DataFrame) -> Dict[str, Any]:
    """Full per-timeframe analysis bundle for the dashboard."""
    indicators = _build_indicators(df)
    mas        = _build_moving_averages(df)
    pivots_raw = all_pivots(df)

    pivots = {}
    for name, levels in pivots_raw.items():
        if levels is None:
            pivots[name] = None
            continue
        pivots[name] = {k: _safe(v) for k, v in levels.items()}

    ind_actions = [r["action"] for r in indicators]
    ma_actions  = [r["simple"]["action"] for r in mas] + \
                  [r["exponential"]["action"] for r in mas]

    ind_summary = _summary_block(ind_actions)
    ma_summary  = _summary_block(ma_actions)
    overall_summary = _summary_block(ind_actions + ma_actions)

    last_time = df.index[-1] if isinstance(df.index, pd.DatetimeIndex) else None
    as_of = last_time.isoformat() if last_time is not None else datetime.now(timezone.utc).isoformat()

    return {
        "indicators":      indicators,
        "moving_averages": mas,
        "pivots":          pivots,
        "summary": {
            "indicators":      ind_summary,
            "moving_averages": ma_summary,
            "overall":         overall_summary,
            "as_of":           as_of,
            "last_close":      _safe(float(df["close"].iloc[-1])),
        },
    }

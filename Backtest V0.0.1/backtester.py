# ─────────────────────────────────────────────
#  Backtest / backtester.py
#  Replays history through the LIVE SynthesisEngine + strategy classes
#  (imported from AI Srategy V0.1.7 - zero duplicated logic) with a
#  simulated broker.
#
#  Fidelity model (documented divergences from live):
#    * Decisions on CLOSED M15 bars; fills at the NEXT M15 open
#      (no look-ahead). Live decides mid-bar on the forming candle.
#    * Higher-TF slices contain completed bars only (live also sees the
#      forming HTF candle).
#    * AI votes come from a provider:
#        proxy  - mechanical votes derived from the same indicator columns
#                 (long window; approximates the AI)
#        replay - the actual saved analysis files (short window; exact)
#    * P/L is measured in R units (risk distance entry->SL = 1R) with a
#      configurable per-trade cost; Operation Check's intraday profit
#      lock-in is NOT simulated.
#    * SL and TP in the same bar -> SL assumed first (conservative).
# ─────────────────────────────────────────────

import json
import re
import sys
from datetime import timedelta
from pathlib import Path
from typing import Dict, List, Optional

import pandas as pd

from data_loader import TF_SECONDS

_PROJECT_ROOT = Path(__file__).resolve().parent.parent
_STRATEGY_DIR = _PROJECT_ROOT / "AI Srategy V0.1.7"
if str(_STRATEGY_DIR) not in sys.path:
    sys.path.insert(0, str(_STRATEGY_DIR))

from synthesis_engine import SynthesisEngine   # noqa: E402  (live code!)

DECISION_TF = "M15"
TIMEFRAMES = ("D1", "H4", "H1", "M30", "M15")


# ══════════════════════════════════════════════════════════════════
#  AI providers
# ══════════════════════════════════════════════════════════════════
class ProxyAI:
    """
    Mechanical stand-in for the DeepSeek votes, derived from the same
    indicator columns the AI reads. Rule (per timeframe, last closed bar):
        action BUY  = SuperTrend says Buy  AND Close > EMA_50
        action SELL = SuperTrend says Sell AND Close < EMA_50
        else HOLD
        trend bullish/bearish by EMA20 vs EMA50 + Close position, else ranging
    """

    def get(self, symbol: str, tf: str, t, df_slice: pd.DataFrame) -> dict:
        if df_slice is None or df_slice.empty:
            return {}
        last = df_slice.iloc[-1]

        def fv(col):
            try:
                v = last.get(col)
                return None if v is None or pd.isna(v) else float(v)
            except (TypeError, ValueError):
                return None

        close, ema20, ema50 = fv("Close"), fv("EMA_20"), fv("EMA_50")
        st = str(last.get("SuperTrend_Signal", "")).strip().lower()

        action = "HOLD"
        if close is not None and ema50 is not None:
            if st == "buy" and close > ema50:
                action = "BUY"
            elif st == "sell" and close < ema50:
                action = "SELL"

        trend = "ranging"
        if None not in (close, ema20, ema50):
            if ema20 > ema50 and close > ema50:
                trend = "bullish"
            elif ema20 < ema50 and close < ema50:
                trend = "bearish"

        return {
            "suggested_action": action,
            "trend_direction": trend,
            "key_levels": {"resistance": [], "support": []},
        }


class ReplayAI:
    """
    Serves the REAL saved analyses from Data/Data Result AI Analysis/.
    File stems embed the source CSV download time
    (analysis_<SYM>_<TF>_<YYYYMMDD>_<HHMMSS>.txt); at decision time t the
    newest analysis at or before t is used.
    """

    _STEM = re.compile(r"_(\d{8})_(\d{6})$")

    def __init__(self, result_dir: Path):
        self._cache: Dict[tuple, List[tuple]] = {}
        self._dir = result_dir

    def _series(self, symbol: str, tf: str) -> List[tuple]:
        key = (symbol, tf)
        if key in self._cache:
            return self._cache[key]
        items = []
        folder = self._dir / symbol / tf
        if folder.exists():
            for f in folder.glob("analysis_*.txt"):
                m = self._STEM.search(f.stem)
                if not m:
                    continue
                try:
                    when = pd.Timestamp(
                        f"{m.group(1)[:4]}-{m.group(1)[4:6]}-{m.group(1)[6:]} "
                        f"{m.group(2)[:2]}:{m.group(2)[2:4]}:{m.group(2)[4:]}")
                    with open(f, "r", encoding="utf-8") as fh:
                        items.append((when, json.load(fh)))
                except (ValueError, json.JSONDecodeError, OSError):
                    continue
        items.sort(key=lambda x: x[0])
        self._cache[key] = items
        return items

    def get(self, symbol: str, tf: str, t, df_slice) -> dict:
        series = self._series(symbol, tf)
        payload = {}
        for when, data in series:
            if when <= t:
                payload = data
            else:
                break
        return payload


# ══════════════════════════════════════════════════════════════════
#  Simulated broker (R-unit accounting)
# ══════════════════════════════════════════════════════════════════
class SimBroker:
    def __init__(self, cost_r: float = 0.05):
        self.cost_r = cost_r
        self.open: Dict[tuple, dict] = {}     # (symbol, magic) -> position
        self.trades: List[dict] = []
        self._next_id = 1

    def has_open(self, symbol: str, magic: int) -> bool:
        return (symbol, magic) in self.open

    def open_position(self, symbol, magic, direction, fill_price, sl, tp, t):
        risk = abs(fill_price - sl)
        if risk <= 0:
            return False
        if direction == "BUY" and not (sl < fill_price):
            return False
        if direction == "SELL" and not (sl > fill_price):
            return False
        self.open[(symbol, magic)] = {
            "position_id": self._next_id, "symbol": symbol, "magic": magic,
            "direction": direction, "entry": fill_price, "sl": sl, "tp": tp,
            "risk": risk, "open_time": t,
        }
        self._next_id += 1
        return True

    def _close(self, key, exit_price, t, reason):
        pos = self.open.pop(key)
        sign = 1.0 if pos["direction"] == "BUY" else -1.0
        r = sign * (exit_price - pos["entry"]) / pos["risk"] - self.cost_r
        self.trades.append({
            "position_id": pos["position_id"], "symbol": pos["symbol"],
            "magic": pos["magic"], "direction": pos["direction"],
            "volume": 1.0, "open_time": pos["open_time"], "close_time": t,
            "net_profit": round(r, 4), "exit_reason": reason,
        })

    def check_bar(self, symbol, bar, t_close):
        """SL/TP check on one closed M15 bar. SL first when both hit."""
        hi, lo = float(bar["High"]), float(bar["Low"])
        for key in [k for k in self.open if k[0] == symbol]:
            pos = self.open[key]
            if pos["direction"] == "BUY":
                if lo <= pos["sl"]:
                    self._close(key, pos["sl"], t_close, "sl")
                elif hi >= pos["tp"]:
                    self._close(key, pos["tp"], t_close, "tp")
            else:
                if hi >= pos["sl"]:
                    self._close(key, pos["sl"], t_close, "sl")
                elif lo <= pos["tp"]:
                    self._close(key, pos["tp"], t_close, "tp")

    def close_all(self, symbol, price, t):
        for key in [k for k in self.open if k[0] == symbol]:
            self._close(key, price, t, "eod")


# ══════════════════════════════════════════════════════════════════
#  Per-symbol replay loop
# ══════════════════════════════════════════════════════════════════
def run_symbol(symbol: str, history: Dict[str, pd.DataFrame], ai_provider,
               broker: SimBroker, *, strength_min=50.0, step=1,
               warmup_bars=64, log=print) -> dict:
    if DECISION_TF not in history:
        log(f"  {symbol}: no {DECISION_TF} history - skipped.")
        return {"decisions": 0, "signals": 0}

    m15 = history[DECISION_TF]
    # Pre-extract close times per TF (bar open + duration = closed at)
    closes = {
        tf: (df["time"] + timedelta(seconds=TF_SECONDS[tf])).to_numpy()
        for tf, df in history.items()
    }

    decisions = signals = 0
    n = len(m15)
    for i in range(warmup_bars, n - 1, step):
        t_close = m15["time"].iloc[i] + timedelta(seconds=TF_SECONDS[DECISION_TF])

        # 1. Manage open positions on this bar (it just closed)
        broker.check_bar(symbol, m15.iloc[i], t_close)

        # 2. Build tf_data with completed bars only (no look-ahead)
        tf_data = {}
        for tf, df in history.items():
            upto = closes[tf].searchsorted(t_close.to_numpy(), side="right")
            if upto >= 10:
                sl_df = df.iloc[:upto]
                tf_data[tf] = {
                    "df": sl_df,
                    "ai": ai_provider.get(symbol, tf, t_close, sl_df),
                }
        if "D1" not in tf_data or "M15" not in tf_data:
            continue

        # 3. Live decision logic, verbatim
        decision = SynthesisEngine(tf_data).get_final_decision()
        decisions += 1

        if decision["direction"] not in ("BUY", "SELL"):
            continue
        if decision.get("strength", 0) < strength_min:
            continue
        magic = decision.get("magic_number")
        if magic is None or broker.has_open(symbol, magic):
            continue
        sl, tp = decision.get("sl"), decision.get("tp")
        if not sl or not tp:
            continue

        # 4. Fill at the NEXT bar's open
        fill = float(m15["Open"].iloc[i + 1])
        t_fill = m15["time"].iloc[i + 1]
        if broker.open_position(symbol, magic, decision["direction"],
                                fill, float(sl), float(tp), t_fill):
            signals += 1

    # Close anything still open at the last bar's close
    broker.close_all(symbol, float(m15["Close"].iloc[-1]),
                     m15["time"].iloc[-1] + timedelta(seconds=900))
    log(f"  {symbol}: {decisions} decisions -> {signals} trades "
        f"({m15['time'].iloc[warmup_bars].date()} .. {m15['time'].iloc[-1].date()})")
    return {"decisions": decisions, "signals": signals}

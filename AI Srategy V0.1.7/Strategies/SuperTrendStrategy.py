import os


def _load_strategy_params():
    """
    Read Data/Config/StrategyParams.txt (flat key=value, '#' comments).
    Returns {key: float}. Missing file or malformed lines -> {} so the
    class defaults below apply unchanged. Read once at import: every
    pipeline cycle launches a fresh process, so live picks up edits on
    the next cycle; the backtester's sweep harness overrides the class
    attributes in-memory after import, which still takes precedence.
    """
    path = os.path.join(
        os.path.dirname(os.path.abspath(__file__)),
        "..", "..", "Data", "Config", "StrategyParams.txt")
    params = {}
    try:
        with open(path, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                k, v = line.split("=", 1)
                try:
                    params[k.strip().lower()] = float(v.strip())
                except ValueError:
                    continue
    except OSError:
        pass
    return params


_PARAMS = _load_strategy_params()


class SuperTrendStrategy:
    MAGIC_NUMBER = 400
    STRONG_EXPOSURE = 2.0
    STANDARD_EXPOSURE = 1.0
    NO_FLIP_LOOKBACK = 32
    SL_ATR_MULTIPLIER = _PARAMS.get("400_sl_atr_multiplier", 1.8)
    TP_ATR_MULTIPLIER = _PARAMS.get("400_tp_atr_multiplier", 2.4)

    def __init__(self, m15_df, m30_df, h1_df, h4_df, d1_df):
        self.m15_df = m15_df
        self.m30_df = m30_df
        self.h1_df = h1_df
        self.h4_df = h4_df
        self.d1_df = d1_df

    def _signal_to_side(self, value):
        signal = str(value).strip().lower()
        if signal == "buy":
            return 1
        if signal == "sell":
            return -1
        return 0

    def _latest_side(self, df):
        if df is None or df.empty or "SuperTrend_Signal" not in df.columns:
            return 0
        return self._signal_to_side(df.iloc[-1]["SuperTrend_Signal"])

    def _m15_flip_count(self):
        if self.m15_df is None or self.m15_df.empty or "SuperTrend_Signal" not in self.m15_df.columns:
            return self.NO_FLIP_LOOKBACK + 1

        recent = self.m15_df["SuperTrend_Signal"].tail(self.NO_FLIP_LOOKBACK).astype(str).str.strip().str.lower()
        if recent.empty:
            return self.NO_FLIP_LOOKBACK + 1

        return int(recent.ne(recent.shift(1)).fillna(False).sum() - 1)

    def _determine_regime(self):
        sides = {
            "M15": self._latest_side(self.m15_df),
            "M30": self._latest_side(self.m30_df),
            "H1": self._latest_side(self.h1_df),
            "H4": self._latest_side(self.h4_df),
            "D1": self._latest_side(self.d1_df),
        }

        bullish_count = sum(1 for side in sides.values() if side == 1)
        bearish_count = sum(1 for side in sides.values() if side == -1)

        if bullish_count >= 3 and bullish_count > bearish_count:
            direction = "BUY"
            side = 1
        elif bearish_count >= 3 and bearish_count > bullish_count:
            direction = "SELL"
            side = -1
        else:
            return {
                "direction": "HOLD",
                "side": 0,
                "exposure": 0.0,
                "setup_type": "supertrend_flat",
                "regime_label": "supertrend_flat",
                "bullish_count": bullish_count,
                "bearish_count": bearish_count,
                "m15_flip_count": self._m15_flip_count(),
            }

        h4_agrees = sides["H4"] == side
        d1_agrees = sides["D1"] == side
        consensus_count = max(bullish_count, bearish_count)
        m15_flip_count = self._m15_flip_count()

        if h4_agrees and d1_agrees:
            return {
                "direction": direction,
                "side": side,
                "exposure": self.STRONG_EXPOSURE,
                "setup_type": "strong_supertrend_regime",
                "regime_label": "Super Trend Strong",
                "bullish_count": bullish_count,
                "bearish_count": bearish_count,
                "m15_flip_count": m15_flip_count,
            }

        if consensus_count >= 4 and m15_flip_count == 0:
            return {
                "direction": direction,
                "side": side,
                "exposure": self.STANDARD_EXPOSURE,
                "setup_type": "mixed_supertrend_regime",
                "regime_label": "Super Trend Mixed",
                "bullish_count": bullish_count,
                "bearish_count": bearish_count,
                "m15_flip_count": m15_flip_count,
            }

        return {
            "direction": "HOLD",
            "side": 0,
            "exposure": 0.0,
            "setup_type": "supertrend_flat",
            "regime_label": "Super Trend Flat",
            "bullish_count": bullish_count,
            "bearish_count": bearish_count,
            "m15_flip_count": m15_flip_count,
        }

    def get_plan(self, direction=None):
        regime = self._determine_regime()
        plan_direction = regime["direction"]

        if plan_direction == "HOLD":
            return {
                "strategy": "Super Trend",
                "magic": self.MAGIC_NUMBER,
                "direction": "HOLD",
                "entry": None,
                "sl": None,
                "tp": None,
                "order_type": "NONE",
                "setup_type": regime["setup_type"],
                "exposure": 0.0,
                "regime_label": regime["regime_label"],
            }

        if direction in {"BUY", "SELL"} and direction != plan_direction:
            return {
                "strategy": "Super Trend",
                "magic": self.MAGIC_NUMBER,
                "direction": "HOLD",
                "entry": None,
                "sl": None,
                "tp": None,
                "order_type": "NONE",
                "setup_type": "supertrend_direction_conflict",
                "exposure": 0.0,
                "regime_label": "Super Trend Conflict",
            }

        m15_last = self.m15_df.iloc[-1]
        h4_last = self.h4_df.iloc[-1] if self.h4_df is not None and not self.h4_df.empty else m15_last

        entry = float(m15_last["Close"])
        m15_atr = float(m15_last.get("ATR", 0.0))
        h4_atr = float(h4_last.get("ATR", m15_atr))
        reward_multiplier = self.TP_ATR_MULTIPLIER * max(regime["exposure"], 1.0)

        if plan_direction == "BUY":
            sl = entry - (m15_atr * self.SL_ATR_MULTIPLIER)
            tp = entry + (h4_atr * reward_multiplier)
        else:
            sl = entry + (m15_atr * self.SL_ATR_MULTIPLIER)
            tp = entry - (h4_atr * reward_multiplier)

        return {
            "strategy": "Super Trend",
            "magic": self.MAGIC_NUMBER,
            "direction": plan_direction,
            "entry": round(entry, 5),
            "sl": round(sl, 5),
            "tp": round(tp, 5),
            "order_type": "MARKET",
            "setup_type": regime["setup_type"],
            "exposure": regime["exposure"],
            "regime_label": regime["regime_label"],
        }

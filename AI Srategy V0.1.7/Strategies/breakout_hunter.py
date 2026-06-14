class BreakoutHunter:
    SL_ATR_MULTIPLIER = 1.2
    RR_MULTIPLIER = 2.2
    LOOKBACK_BARS = 5

    def __init__(self, m15_df, h1_df=None, key_levels=None):
        self.m15_df = m15_df
        self.h1_df = h1_df if h1_df is not None else m15_df
        self.key_levels = key_levels or {}

    def _nearest_level(self, values, current_price, direction):
        valid = [float(value) for value in values if value is not None]
        if not valid:
            return None

        if direction == "BUY":
            above = sorted([value for value in valid if value >= current_price])
            return above[0] if above else max(valid)

        below = sorted([value for value in valid if value <= current_price], reverse=True)
        return below[0] if below else min(valid)

    def get_plan(self, direction):
        m15_last = self.m15_df.iloc[-1]
        close = m15_last["Close"]
        atr = m15_last["ATR"]

        recent_high = self.m15_df.iloc[-self.LOOKBACK_BARS:]["High"].max()
        recent_low = self.m15_df.iloc[-self.LOOKBACK_BARS:]["Low"].min()

        resistance = self._nearest_level(self.key_levels.get("resistance", []), close, "BUY")
        support = self._nearest_level(self.key_levels.get("support", []), close, "SELL")

        if direction == "BUY":
            trigger = max(recent_high, resistance) if resistance is not None else recent_high
            entry = max(close, trigger)
            sl = entry - (atr * self.SL_ATR_MULTIPLIER)
            tp = entry + ((entry - sl) * self.RR_MULTIPLIER)
        else:
            trigger = min(recent_low, support) if support is not None else recent_low
            entry = min(close, trigger)
            sl = entry + (atr * self.SL_ATR_MULTIPLIER)
            tp = entry - ((sl - entry) * self.RR_MULTIPLIER)

        return {
            "strategy": "Breakout Hunter",
            "magic": 300,
            "entry": round(entry, 5),
            "sl": round(sl, 5),
            "tp": round(tp, 5),
            "order_type": "STOP",
            "setup_type": "level_breakout",
        }

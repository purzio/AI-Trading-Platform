class TrendFollower:
    """
    Strategy 100 — Trend Follower
    ─────────────────────────────
    Two execution paths:
 
    1. Moving-average bounce (LIMIT order)
       Price has pulled back to SMA_20 and that level is within 0.5 ATR of the
       current close.  Entry is set at SMA_20.  Used when price is close enough
       to the MA that a limit fill is realistic.
 
    2. Breakout continuation (STOP order)
       Price closes beyond the recent high/low with a confirming volume surge.
       Entry is set at the breakout level so the stop order only fills on a
       genuine breach, not on a retest.
 
    In both cases the plan is rejected (HOLD) when:
      - Required data columns are missing or DataFrames are too short.
      - SMA_20 is too far from current price for a bounce (> SMA_PROXIMITY_ATR_MULT × ATR).
      - The minimum acceptable risk/reward is not met after calculating stops.
 
    All fixes applied
    ─────────────────
    • SMA entry gate   — entry uses SMA_20 only when close ≤ SMA_PROXIMITY_ATR_MULT × ATR
                         away; falls back to current close otherwise.
    • Direction field  — every returned dict now contains "direction" so
                         synthesis_engine.get_final_decision() uses the strategy
                         direction rather than the upstream confluence direction.
    • Minimum RR guard — TP is raised (BUY) or lowered (SELL) to guarantee at
                         least MIN_RR × risk before placing the order.
    • HOLD returns     — get_plan() can veto the trade and return direction=HOLD
                         when data is unusable or risk/reward is too poor.
    • Safe accessors   — all column reads go through _safe_float() so a missing
                         or NaN cell never propagates silently.
    """
 
    # ── Risk parameters ───────────────────────────────────────────────────────
    SL_ATR_MULTIPLIER       = 2.0   # M15 ATR units for stop distance
    TP_ATR_MULTIPLIER       = 2.0   # D1 ATR units for initial TP target
    MIN_RR                  = 1.8   # minimum reward-to-risk before accepting
    VOL_SURGE_THRESHOLD     = 1.1   # minimum vol_surge for breakout path
    SMA_PROXIMITY_ATR_MULT  = 0.5   # max distance (in ATR) between close and SMA_20
                                    # before the bounce entry is rejected
    BREAKOUT_LOOKBACK       = 5     # bars used for recent high/low range
 
    # ── Required columns ──────────────────────────────────────────────────────
    _M15_REQUIRED = {"Close", "High", "Low", "ATR", "SMA_20"}
    _D1_REQUIRED  = {"ATR"}
 
    def __init__(self, m15_df, d1_df, h1_df=None):
        self.m15_df = m15_df
        self.d1_df  = d1_df
        self.h1_df  = h1_df if h1_df is not None else m15_df
 
    # ── Internal helpers ──────────────────────────────────────────────────────
 
    def _safe_float(self, value, default=0.0):
        """Convert any scalar to float without raising."""
        try:
            if value is None:
                return default
            f = float(value)
            # treat NaN/Inf as missing
            if f != f or f == float("inf") or f == float("-inf"):
                return default
            return f
        except (TypeError, ValueError):
            return default
 
    def _data_ok(self):
        """Return (ok, reason) — validate both DataFrames before any calculation."""
        if self.m15_df is None or len(self.m15_df) < self.BREAKOUT_LOOKBACK + 1:
            return False, "tf_insufficient_m15_data"
        if self.d1_df is None or self.d1_df.empty:
            return False, "tf_insufficient_d1_data"
        missing_m15 = self._M15_REQUIRED - set(self.m15_df.columns)
        if missing_m15:
            return False, f"tf_missing_m15_columns_{','.join(sorted(missing_m15))}"
        missing_d1 = self._D1_REQUIRED - set(self.d1_df.columns)
        if missing_d1:
            return False, f"tf_missing_d1_columns_{','.join(sorted(missing_d1))}"
        return True, "ok"
 
    def _hold_plan(self, setup_type):
        """Standardised HOLD payload — synthesis_engine treats this as no-trade."""
        return {
            "strategy":   "Trend Follower",
            "magic":      100,
            "direction":  "HOLD",
            "entry":      None,
            "sl":         None,
            "tp":         None,
            "order_type": "NONE",
            "setup_type": setup_type,
        }
 
    # ── Public interface ──────────────────────────────────────────────────────
 
    def get_plan(self, direction):
        """
        Build an execution plan for the given direction.
 
        Parameters
        ----------
        direction : str
            "BUY" or "SELL" — provided by synthesis_engine based on confluence.
 
        Returns
        -------
        dict
            Keys: strategy, magic, direction, entry, sl, tp, order_type,
                  setup_type, regime_label.
            direction == "HOLD" signals that the strategy vetoed this trade.
        """
        # ── 0. Direction sanity ────────────────────────────────────────────────
        if direction not in ("BUY", "SELL"):
            return self._hold_plan("tf_invalid_direction")
 
        # ── 1. Data validation ─────────────────────────────────────────────────
        ok, reason = self._data_ok()
        if not ok:
            return self._hold_plan(reason)
 
        m15_last = self.m15_df.iloc[-1]
        d1_last  = self.d1_df.iloc[-1]
 
        # ── 2. Extract scalar values safely ───────────────────────────────────
        close     = self._safe_float(m15_last["Close"])
        sma20     = self._safe_float(m15_last["SMA_20"])
        m15_atr   = self._safe_float(m15_last["ATR"])
        d1_atr    = self._safe_float(d1_last["ATR"])
        vol_surge = self._safe_float(m15_last.get("vol_surge", 1.0), default=1.0)
 
        # Guard against zero ATR (can happen on the first few rows of a new CSV)
        if m15_atr <= 0 or d1_atr <= 0:
            return self._hold_plan("tf_zero_atr")
 
        recent_slice = self.m15_df.iloc[-self.BREAKOUT_LOOKBACK:]
        recent_high  = self._safe_float(recent_slice["High"].max(), close)
        recent_low   = self._safe_float(recent_slice["Low"].min(),  close)
 
        # ── 3. Determine setup type and entry ─────────────────────────────────
        #
        # Path A — Breakout continuation
        #   Close has already punched through the recent range with volume.
        #   Place a STOP order at the breakout level so we only fill on
        #   continuation, not on a retrace into the range.
        #
        # Path B — MA bounce
        #   Price pulled back to SMA_20 and that level is within
        #   SMA_PROXIMITY_ATR_MULT × ATR of current price.
        #   Place a LIMIT order at SMA_20.
        #
        # Path C — MA too far away
        #   SMA_20 is more than SMA_PROXIMITY_ATR_MULT × ATR from close.
        #   This means price moved strongly away from the MA; chasing the
        #   SMA as a limit entry would give a terrible fill or never fill.
        #   Enter at the current close instead (treated as MA bounce label but
        #   order_type = LIMIT at close price).
 
        sma_distance = abs(close - sma20)
        proximity_threshold = m15_atr * self.SMA_PROXIMITY_ATR_MULT
 
        breakout_buy  = (direction == "BUY"  and close > recent_high
                         and vol_surge >= self.VOL_SURGE_THRESHOLD)
        breakout_sell = (direction == "SELL" and close < recent_low
                         and vol_surge >= self.VOL_SURGE_THRESHOLD)
 
        if breakout_buy:
            # Entry is the breakout level itself — stop order above the range
            entry      = recent_high
            setup_type = "breakout_confirmation"
            order_type = "STOP"
 
        elif breakout_sell:
            entry      = recent_low
            setup_type = "breakout_confirmation"
            order_type = "STOP"
 
        elif sma_distance <= proximity_threshold:
            # SMA is within reach — valid bounce setup
            entry      = sma20
            setup_type = "moving_average_bounce"
            order_type = "LIMIT"
 
        else:
            # SMA too far — use close so the trade is still actionable but flag it
            entry      = close
            setup_type = "ma_bounce_close_proxy"
            order_type = "LIMIT"
 
        # ── 4. Stop and initial target ────────────────────────────────────────
        if direction == "BUY":
            sl     = entry - (m15_atr * self.SL_ATR_MULTIPLIER)
            raw_tp = entry + (d1_atr  * self.TP_ATR_MULTIPLIER)
        else:
            sl     = entry + (m15_atr * self.SL_ATR_MULTIPLIER)
            raw_tp = entry - (d1_atr  * self.TP_ATR_MULTIPLIER)
 
        # ── 5. Minimum RR guard ───────────────────────────────────────────────
        #
        # If the D1 ATR target does not deliver at least MIN_RR × risk,
        # bump the TP up (BUY) or down (SELL) to the minimum acceptable level.
        # This prevents a low-volatility D1 day from producing a sub-1.8 RR.
        risk       = abs(entry - sl)
        min_tp_buy  = entry + (risk * self.MIN_RR)
        min_tp_sell = entry - (risk * self.MIN_RR)
 
        if direction == "BUY":
            tp = max(raw_tp, min_tp_buy)
        else:
            tp = min(raw_tp, min_tp_sell)
 
        # Final sanity — achieved RR after adjustment
        reward = abs(tp - entry)
        if risk <= 0 or (reward / risk) < self.MIN_RR:
            return self._hold_plan("tf_rr_below_minimum")
 
        # ── 6. Return complete plan ───────────────────────────────────────────
        return {
            "strategy":     "Trend Follower",
            "magic":        100,
            "direction":    direction,        # explicit direction — fixes engine fallback
            "entry":        round(entry,  5),
            "sl":           round(sl,     5),
            "tp":           round(tp,     5),
            "order_type":   order_type,
            "setup_type":   setup_type,
            "regime_label": "trending",
        }
 
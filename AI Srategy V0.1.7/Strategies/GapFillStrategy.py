class GapFillStrategy:
    """
    Strategy 500 — Gap Fill
    ────────────────────────
    Fades opening session gaps that have a statistically high probability
    of returning to the previous session's closing price.
 
    Theory foundation
    ─────────────────
    A gap is the difference between the previous session's closing price
    and the current session's opening price.  Studies suggest roughly 70%
    of gaps eventually fill, but the type of gap determines whether that
    fill happens in hours or weeks.  This strategy only trades the two
    high-fill-probability gap types:
 
        Common Gap    — appears in sideways / ranging markets, low volume,
                        no strong trend context.  Fills within a session.
 
        Exhaustion Gap — appears at the end of a long directional move.
                        High volume, RSI extreme, price already far from
                        its mean.  The gap is the final "jump" before the
                        trend reverses.  Best risk/reward of any gap type.
 
    Gap types that are REJECTED (low fill probability):
 
        Breakaway Gap — price breaks out of consolidation on high volume
                        with rising ADX.  The trend is just starting.
                        Fading this is the classic "gap and go" mistake.
 
        Runaway Gap   — occurs in the middle of a strong established trend.
                        Moderate-to-high volume, steep EMA slope.
                        Price is accelerating, not exhausting.
 
    M15 adaptation
    ──────────────
    The strategy scans the M15 DataFrame for the most recent session
    boundary — defined as a time gap of more than GAP_MINUTES_THRESHOLD
    minutes between consecutive bars.  That boundary gives:
 
        prev_close  — Close of the last bar before the boundary
        session_open — Open of the first bar after the boundary
 
    An Opening Range is then formed from the first OPENING_RANGE_BARS
    M15 bars of the new session.  Entry is only allowed after the opening
    range is established so the strategy never enters blind on the first bar.
 
    Entry, SL, and TP
    ──────────────────
        Entry  — LIMIT order in the direction of the fill (if gap up → SELL
                  back toward prev_close; if gap down → BUY back toward it).
        SL     — just beyond the Opening Range extreme + SL_ATR_BUFFER × ATR
                  to absorb normal M15 noise without getting clipped.
        TP1    — 50% of the gap (partial fill target for risk management).
        TP     — prev_close (full gap fill target; used as the plan TP).
 
    Risk guard
    ──────────
    If the risk (entry → SL) is larger than MAX_RISK_ATR × ATR the trade
    is rejected — the opening range is too wide to produce an acceptable RR.
    Minimum RR (entry → TP vs entry → SL) must be ≥ MIN_ACCEPTABLE_RR.
 
    Gap size filter
    ───────────────
    The gap must be at least MIN_GAP_ATR × ATR to be worth trading.
    Micro-gaps (less than half an ATR) are noise, not tradeable gaps.
    Gaps larger than MAX_GAP_ATR × ATR are too extreme and likely
    represent a fundamental event — not a technical fill candidate.
 
    All columns used come from the standard elaborateCSV.py output:
        Open, High, Low, Close, time
        ATR, adx_14, vol_surge, Volume_MA
        RSI, rsi_slope, dist_sma_200, ema_50_slope
        SMA_200, EMA_50
    """
 
    MAGIC_NUMBER = 500
 
    # ── Gap size filter ───────────────────────────────────────────────────────
    MIN_GAP_ATR             = 0.5   # gap must be at least 0.5 × ATR
    MAX_GAP_ATR             = 5.0   # gap larger than 5 × ATR is likely news/event
 
    # ── Opening range ─────────────────────────────────────────────────────────
    OPENING_RANGE_BARS      = 4     # M15 bars used to form the opening range
                                    # (4 bars = first hour of the new session)
 
    # ── Session boundary detection ────────────────────────────────────────────
    GAP_MINUTES_THRESHOLD   = 20    # time jump (minutes) that defines a new
                                    # session boundary between two M15 bars
 
    # ── Gap classification thresholds ─────────────────────────────────────────
    # Volume
    HIGH_VOL_SURGE          = 1.8   # vol_surge above this = high conviction gap
    LOW_VOL_SURGE           = 1.2   # vol_surge below this = low conviction gap
 
    # Trend strength
    ADX_TRENDING            = 25    # adx_14 above this = established trend
    ADX_RANGING             = 18    # adx_14 below this = no trend
 
    # Exhaustion detection
    RSI_EXTREME_HIGH        = 72    # RSI above this at gap open = possible exhaustion
    RSI_EXTREME_LOW         = 28    # RSI below this at gap open = possible exhaustion
    DIST_SMA200_EXHAUSTION  = 0.02  # dist_sma_200 above this = price far from mean
    EMA_SLOPE_STEEP         = 0.0003 # ema_50_slope above this = strong trend
 
    # ── Risk / RR parameters ──────────────────────────────────────────────────
    SL_ATR_BUFFER           = 0.3   # extra ATR cushion beyond opening range extreme
    MAX_RISK_ATR            = 2.0   # reject if SL distance > this × ATR
    MIN_ACCEPTABLE_RR       = 1.5   # minimum RR from entry to full fill TP
 
    # ── Required columns ──────────────────────────────────────────────────────
    _REQUIRED = {
        "Open", "High", "Low", "Close", "time",
        "ATR", "adx_14", "vol_surge",
        "RSI", "rsi_slope", "dist_sma_200", "ema_50_slope",
    }
 
    # ─────────────────────────────────────────────────────────────────────────
 
    def __init__(self, m15_df, d1_df=None):
        """
        Parameters
        ----------
        m15_df : pd.DataFrame
            Enriched M15 data from elaborateCSV.  Must contain all _REQUIRED
            columns plus at minimum 10 bars of history before the gap bar.
 
        d1_df  : pd.DataFrame | None
            Optional D1 DataFrame used to read the previous session's close
            more reliably than inferring it from M15 alone.  Falls back to
            M15-derived prev_close when None.
        """
        self.m15_df = m15_df
        self.d1_df  = d1_df
 
    # ══════════════════════════════════════════════════════════════════════════
    # Internal helpers
    # ══════════════════════════════════════════════════════════════════════════
 
    def _safe_float(self, value, default=0.0):
        try:
            if value is None:
                return default
            f = float(value)
            if f != f or f in (float("inf"), float("-inf")):
                return default
            return f
        except (TypeError, ValueError):
            return default
 
    def _hold_plan(self, setup_type):
        """Fully keyed HOLD dict — synthesis_engine never KeyErrors on this."""
        return {
            "strategy":    "Gap Fill",
            "magic":       self.MAGIC_NUMBER,
            "direction":   "HOLD",
            "entry":       None,
            "sl":          None,
            "tp":          None,
            "tp1":         None,
            "order_type":  "NONE",
            "setup_type":  setup_type,
            "regime_label": "Gap Fill",
            "exposure":    0.0,
        }
 
    def _data_ok(self):
        """Validate DataFrame before any calculation."""
        min_bars = self.OPENING_RANGE_BARS + 5
        if self.m15_df is None or len(self.m15_df) < min_bars:
            return False, "gf_insufficient_data"
        missing = self._REQUIRED - set(self.m15_df.columns)
        if missing:
            return False, f"gf_missing_cols_{'_'.join(sorted(missing))}"
        return True, "ok"
 
    def _find_session_boundary(self):
        """
        Scan the M15 DataFrame from the end backwards to find the most
        recent session boundary (time gap > GAP_MINUTES_THRESHOLD minutes).
 
        Returns
        -------
        boundary_idx : int
            Index of the FIRST bar of the new session (the gap bar).
            Returns -1 when no boundary is found in the available data.
        """
        import pandas as pd
 
        df = self.m15_df
        times = pd.to_datetime(df["time"], errors="coerce")
 
        # Scan backward so we find the most recent gap
        for i in range(len(df) - 1, 0, -1):
            try:
                delta_minutes = (times.iloc[i] - times.iloc[i - 1]).total_seconds() / 60.0
            except Exception:
                continue
            if delta_minutes > self.GAP_MINUTES_THRESHOLD:
                return i   # i is the first bar of the new session
 
        return -1   # no boundary found
 
    def _classify_gap(self, gap_bar_idx, gap_size, gap_direction, atr):
        """
        Score the gap against the four gap types using available indicators.
 
        Parameters
        ----------
        gap_bar_idx  : int   — index of the first bar of the new session
        gap_size     : float — absolute gap size in price units
        gap_direction: str   — "UP" or "DOWN"
        atr          : float — ATR at the gap bar
 
        Returns
        -------
        gap_type : str   — "COMMON" | "EXHAUSTION" | "BREAKAWAY" | "RUNAWAY"
        score    : float — confidence score (higher = more certain of type)
        reason   : str   — short classification rationale for logging
        """
        df        = self.m15_df
        gap_row   = df.iloc[gap_bar_idx]
        # Use a lookback window BEFORE the gap to assess prior trend
        lookback_start = max(0, gap_bar_idx - 20)
        prior_rows     = df.iloc[lookback_start:gap_bar_idx]
 
        vol_surge       = self._safe_float(gap_row.get("vol_surge",      1.0), 1.0)
        adx             = self._safe_float(gap_row.get("adx_14",          0.0))
        rsi             = self._safe_float(gap_row.get("RSI",            50.0))
        dist_sma200     = abs(self._safe_float(gap_row.get("dist_sma_200", 0.0)))
        ema_slope       = abs(self._safe_float(gap_row.get("ema_50_slope", 0.0)))
 
        # Average ADX over the 10 bars before the gap
        avg_prior_adx = 0.0
        if not prior_rows.empty and "adx_14" in prior_rows.columns:
            avg_prior_adx = float(prior_rows["adx_14"].tail(10).mean())
 
        # ── Breakaway indicators ──────────────────────────────────────────────
        # High conviction gap breaking out of consolidation or range
        breakaway_score = 0
        if vol_surge >= self.HIGH_VOL_SURGE:            breakaway_score += 2
        if adx >= self.ADX_TRENDING:                    breakaway_score += 2
        if avg_prior_adx < self.ADX_RANGING:            breakaway_score += 1  # broke from range
        if gap_size >= atr * 1.5:                       breakaway_score += 1  # large gap = conviction
 
        # ── Runaway indicators ────────────────────────────────────────────────
        # Mid-trend acceleration gap
        runaway_score = 0
        if self.ADX_RANGING < adx < self.ADX_TRENDING:  runaway_score += 2   # trend in progress
        if ema_slope >= self.EMA_SLOPE_STEEP:            runaway_score += 2   # steep trend
        if self.LOW_VOL_SURGE <= vol_surge < self.HIGH_VOL_SURGE:
            runaway_score += 1                                                 # moderate volume
        if avg_prior_adx >= self.ADX_RANGING:            runaway_score += 1   # sustained trend
 
        # ── Exhaustion indicators ─────────────────────────────────────────────
        # Final "FOMO jump" at the end of a mature trend
        exhaustion_score = 0
        if vol_surge >= self.HIGH_VOL_SURGE:             exhaustion_score += 2  # panic/FOMO surge
        if dist_sma200 >= self.DIST_SMA200_EXHAUSTION:   exhaustion_score += 2  # price far from mean
        if avg_prior_adx >= self.ADX_TRENDING:           exhaustion_score += 1  # mature trend
        if gap_direction == "UP"   and rsi >= self.RSI_EXTREME_HIGH:
            exhaustion_score += 2                                               # RSI overbought
        if gap_direction == "DOWN" and rsi <= self.RSI_EXTREME_LOW:
            exhaustion_score += 2                                               # RSI oversold
        if ema_slope >= self.EMA_SLOPE_STEEP:            exhaustion_score += 1  # steep prior trend
 
        # ── Common indicators ─────────────────────────────────────────────────
        # Routine noise gap in a ranging market
        common_score = 0
        if vol_surge < self.LOW_VOL_SURGE:               common_score += 3   # low conviction
        if adx < self.ADX_RANGING:                       common_score += 2   # no trend
        if dist_sma200 < self.DIST_SMA200_EXHAUSTION:    common_score += 1   # near mean
        if ema_slope < self.EMA_SLOPE_STEEP:             common_score += 1   # flat trend
 
        scores = {
            "BREAKAWAY":  breakaway_score,
            "RUNAWAY":    runaway_score,
            "EXHAUSTION": exhaustion_score,
            "COMMON":     common_score,
        }
 
        best_type  = max(scores, key=lambda k: scores[k])
        best_score = scores[best_type]
 
        reason = (
            f"vol_surge={vol_surge:.2f} adx={adx:.1f} "
            f"rsi={rsi:.1f} dist_sma200={dist_sma200:.4f} "
            f"scores={scores}"
        )
 
        return best_type, best_score, reason
 
    def _opening_range(self, boundary_idx):
        """
        Build the opening range from the first OPENING_RANGE_BARS bars of
        the new session.
 
        Returns (or_high, or_low) — the high and low of the opening range.
        Returns (None, None) if there are not enough bars available yet.
        """
        end_idx   = boundary_idx + self.OPENING_RANGE_BARS
        available = len(self.m15_df)
 
        if end_idx > available:
            # Opening range has not fully formed yet — wait
            return None, None
 
        or_slice = self.m15_df.iloc[boundary_idx:end_idx]
        or_high  = self._safe_float(or_slice["High"].max())
        or_low   = self._safe_float(or_slice["Low"].min())
        return or_high, or_low
 
    def _reversal_confirmed(self, boundary_idx, gap_direction):
        """
        Check whether price is showing weakness in the direction of the gap
        AFTER the opening range has formed.  This prevents entering blind on
        bar 1 of the new session.
 
        For GAP UP  (we want to SELL to fill):
            - Current close is below the opening range high (failed to hold up)
            - RSI slope is turning negative
            - Current close below the opening bar's open (inside or lower)
 
        For GAP DOWN (we want to BUY to fill):
            - Current close is above the opening range low (failed to hold down)
            - RSI slope is turning positive
            - Current close above the opening bar's open (inside or higher)
 
        Requires at least 2 of 3 signals.
        """
        or_end_idx = boundary_idx + self.OPENING_RANGE_BARS
        if len(self.m15_df) <= or_end_idx:
            return False, "gf_opening_range_incomplete"
 
        current   = self.m15_df.iloc[-1]
        gap_open  = self.m15_df.iloc[boundary_idx]
 
        close     = self._safe_float(current.get("Close"))
        rsi_slope = self._safe_float(current.get("rsi_slope", 0.0))
        gap_open_price = self._safe_float(gap_open.get("Open"))
 
        or_high, or_low = self._opening_range(boundary_idx)
        if or_high is None:
            return False, "gf_opening_range_not_ready"
 
        if gap_direction == "UP":
            # Want to see the gap-up failing — price moving back down
            signals = sum([
                close < or_high,          # failed to hold the opening range top
                rsi_slope < 0,            # momentum turning down
                close < gap_open_price,   # trading below session open
            ])
        else:
            # Want to see the gap-down failing — price moving back up
            signals = sum([
                close > or_low,           # failed to hold the opening range bottom
                rsi_slope > 0,            # momentum turning up
                close > gap_open_price,   # trading above session open
            ])
 
        if signals >= 2:
            return True, "gf_reversal_confirmed"
        return False, f"gf_reversal_weak_{signals}_of_3"
 
    # ══════════════════════════════════════════════════════════════════════════
    # Public interface
    # ══════════════════════════════════════════════════════════════════════════
 
    def get_plan(self, direction=None):
        """
        Identify, classify, and trade a gap fill setup on the M15 chart.
 
        The `direction` parameter from the synthesis engine is accepted but
        not required — the gap itself determines trade direction.  If the
        synthesis engine passes a direction that conflicts with the gap fill
        direction, the setup is rejected to avoid trading against its own
        confirmation logic.
 
        Returns
        -------
        dict with keys:
            strategy, magic, direction, entry, sl, tp, tp1,
            order_type, setup_type, regime_label, exposure,
            gap_size, gap_type, prev_close
        direction == "HOLD" means the strategy vetoed this setup.
        """
 
        # ── Data validation ───────────────────────────────────────────────────
        ok, reason = self._data_ok()
        if not ok:
            return self._hold_plan(reason)
 
        df = self.m15_df
 
        # ── Step 1: Find the most recent session boundary ─────────────────────
        boundary_idx = self._find_session_boundary()
        if boundary_idx < 0:
            return self._hold_plan("gf_no_session_boundary_found")
 
        # Need at least a few bars of history before the gap
        if boundary_idx < 3:
            return self._hold_plan("gf_insufficient_pre_gap_history")
 
        # ── Step 2: Measure the gap ───────────────────────────────────────────
        prev_bar   = df.iloc[boundary_idx - 1]
        gap_bar    = df.iloc[boundary_idx]
 
        prev_close   = self._safe_float(prev_bar.get("Close"))
        session_open = self._safe_float(gap_bar.get("Open"))
        atr          = self._safe_float(gap_bar.get("ATR"))
 
        if atr <= 0:
            return self._hold_plan("gf_zero_atr")
 
        # If D1 is available, prefer its prev close for a cleaner gap reference
        if self.d1_df is not None and not self.d1_df.empty and "Close" in self.d1_df.columns:
            d1_prev_close = self._safe_float(self.d1_df.iloc[-2].get("Close")) \
                if len(self.d1_df) >= 2 else None
            if d1_prev_close and d1_prev_close > 0:
                prev_close = d1_prev_close
 
        gap_size      = abs(session_open - prev_close)
        gap_direction = "UP" if session_open > prev_close else "DOWN"
 
        # ── Step 3: Gap size filter ───────────────────────────────────────────
        if gap_size < atr * self.MIN_GAP_ATR:
            return self._hold_plan("gf_gap_too_small")
 
        if gap_size > atr * self.MAX_GAP_ATR:
            return self._hold_plan("gf_gap_too_large_likely_news")
 
        # ── Step 4: Classify the gap ──────────────────────────────────────────
        gap_type, gap_score, classification_reason = self._classify_gap(
            boundary_idx, gap_size, gap_direction, atr
        )
 
        # Only trade COMMON and EXHAUSTION gaps (high fill probability)
        if gap_type == "BREAKAWAY":
            return self._hold_plan("gf_breakaway_gap_rejected")
 
        if gap_type == "RUNAWAY":
            return self._hold_plan("gf_runaway_gap_rejected")
 
        # Require minimum scoring confidence to avoid ambiguous classifications
        if gap_score < 3:
            return self._hold_plan("gf_classification_score_too_low")
 
        # ── Step 5: Opening range ─────────────────────────────────────────────
        or_high, or_low = self._opening_range(boundary_idx)
        if or_high is None or or_low is None:
            return self._hold_plan("gf_opening_range_incomplete")
 
        # ── Step 6: Reversal confirmation ─────────────────────────────────────
        confirmed, confirm_reason = self._reversal_confirmed(boundary_idx, gap_direction)
        if not confirmed:
            return self._hold_plan(confirm_reason)
 
        # ── Step 7: Determine fill direction and check synthesis agreement ────
        # Gap UP   → price must come DOWN to fill → SELL
        # Gap DOWN → price must come UP   to fill → BUY
        fill_direction = "SELL" if gap_direction == "UP" else "BUY"
 
        # If synthesis engine provided a direction and it contradicts the gap,
        # require at least neutral (HOLD) to proceed.  A direct contradiction
        # (BUY gap-down fill when synthesis says SELL) is rejected.
        if direction is not None and direction not in ("HOLD", fill_direction):
            return self._hold_plan("gf_synthesis_direction_conflict")
 
        # ── Step 8: Build order levels ────────────────────────────────────────
        current_close = self._safe_float(df.iloc[-1].get("Close"))
 
        if fill_direction == "SELL":
            # Entry at or just below the opening range high (limit sell)
            entry = or_high
            # SL just above the opening range high + ATR buffer
            sl    = or_high + (atr * self.SL_ATR_BUFFER)
            # Full TP = previous session close (the fill level)
            tp    = prev_close
            # Partial TP at the 50% mark (risk management per the rules)
            tp1   = entry - ((entry - prev_close) * 0.5)
 
        else:  # BUY
            # Entry at or just above the opening range low (limit buy)
            entry = or_low
            # SL just below the opening range low − ATR buffer
            sl    = or_low - (atr * self.SL_ATR_BUFFER)
            # Full TP = previous session close
            tp    = prev_close
            # Partial TP at the 50% mark
            tp1   = entry + ((prev_close - entry) * 0.5)
 
        # ── Step 9: Risk validation ───────────────────────────────────────────
        risk   = abs(entry - sl)
        reward = abs(entry - tp)
 
        if risk <= 0:
            return self._hold_plan("gf_zero_risk")
 
        if risk > atr * self.MAX_RISK_ATR:
            return self._hold_plan("gf_opening_range_too_wide")
 
        achieved_rr = reward / risk
        if achieved_rr < self.MIN_ACCEPTABLE_RR:
            return self._hold_plan("gf_rr_below_minimum")
 
        # For a SELL fill the TP must be below entry and SL must be above
        if fill_direction == "SELL" and (tp >= entry or sl <= entry):
            return self._hold_plan("gf_invalid_sell_levels")
        if fill_direction == "BUY"  and (tp <= entry or sl >= entry):
            return self._hold_plan("gf_invalid_buy_levels")
 
        # ── Step 10: Return complete plan ─────────────────────────────────────
        setup_label = (
            f"gap_fill_{gap_type.lower()}_{gap_direction.lower()}"
        )
 
        return {
            "strategy":     "Gap Fill",
            "magic":        self.MAGIC_NUMBER,
            "direction":    fill_direction,
            "entry":        round(entry,  5),
            "sl":           round(sl,     5),
            "tp":           round(tp,     5),
            "tp1":          round(tp1,    5),   # 50% partial fill target
            "order_type":   "LIMIT",
            "setup_type":   setup_label,
            "regime_label": "Gap Fill",
            "exposure":     1.0,
            # Diagnostic fields surfaced for logging and backtesting
            "gap_size":     round(gap_size,   5),
            "gap_type":     gap_type,
            "gap_direction": gap_direction,
            "prev_close":   round(prev_close, 5),
            "or_high":      round(or_high,    5),
            "or_low":       round(or_low,     5),
            "achieved_rr":  round(achieved_rr, 3),
            "gap_score":    gap_score,
        }
 
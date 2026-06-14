class MeanReversion:
    """
    Strategy 200 — Mean Reversion
    ──────────────────────────────
    Fades price extremes in low-trend, low-expansion environments.
    The strategy is structured as a four-stage gatekeeper:

        Stage 1 — Regime Validation
            Confirm the market is not trending strongly.
            Block counter-trend entries using SMA_200 location.
            Reject when Bollinger width is expanding aggressively.

        Stage 2 — Extreme Condition Detection
            Price must have touched or breached the Bollinger Band on
            the prior bar, AND RSI must have reached the oversold /
            overbought threshold on that same prior bar.
            This stage arms the setup but does NOT trigger entry alone.

        Stage 3 — Reversal Confirmation
            The current bar must show at least CONFIRMATION_NEEDED signs
            that momentum has turned:
              • RSI curling away from extreme  (rsi_slope direction)
              • RSI value improving vs prior bar
              • Price closing back inside the Bollinger Band
              • Candle closing in the favourable half of its range
                (bullish body ratio for longs, bearish for shorts)
            "RSI below 35" is NOT a buy signal.
            "RSI below 35 then curling up while price re-enters the band
            in a low-ADX environment" IS a valid mean-reversion signal.

        Stage 4 — Order Construction
            Entry  = current close (market order, measured from here)
            SL     = entry ± SL_ATR_MULTIPLIER × ATR
            TP     = entry ± TP_ATR_MULTIPLIER × ATR  (base RR target)
            The TP is then capped at the nearest logical reversion magnet
            (SMA_20 → Bollinger mid-band → M30 SMA_20).
            If the capped TP still delivers ≥ MIN_ACCEPTABLE_RR the order
            is placed; otherwise the setup is vetoed and HOLD is returned.

    Risk math (from fix document):
        Old:  SL=1.5 ATR, TP=1.25 ATR → RR=0.83, BEWR=54.6%  (losing)
        New:  SL=1.2 ATR, TP=2.4 ATR  → RR=2.0,  BEWR=33.3%  (viable)

    All fixes applied (Mean_Reversion_200_Fix.md)
    ──────────────────────────────────────────────
    • RR fix           — SL=1.2 ATR / TP=2.4 ATR base, minimum RR=1.5
    • RSI gates        — RSI_OVERSOLD / RSI_OVERBOUGHT now used as hard
                         entry gates, not passive constants
    • RSI confirmation — requires RSI to be turning, not just sitting at extreme
    • Candle body      — bullish/bearish close ratio added as 4th confirmation
    • SMA_200 regime   — blocks counter-trend entries with ATR tolerance band
    • BB width filter  — adaptive rolling percentile threshold (not hardcoded)
    • TP logical cap   — capped at nearest mean magnet, rejected if cap < 1.5R
    • Entry dilution   — SL/TP measured from actual close, not from band anchor
    • HOLD returns     — every rejection path returns a fully keyed HOLD dict
    • Safe accessors   — _safe_float() used on every column read
    • VSA filter       — optional volume-spread confirmation for longs/shorts
    """

    # ── Risk / RR parameters ──────────────────────────────────────────────────
    SL_ATR_MULTIPLIER   = 1.2   # stop distance from entry in ATR units
    TP_ATR_MULTIPLIER   = 2.4   # base target from entry in ATR units (RR = 2.0)
    MIN_ACCEPTABLE_RR   = 1.5   # hard floor after logical TP cap is applied

    # ── Regime filters ────────────────────────────────────────────────────────
    ADX_MAX             = 20    # avg ADX above this = trending → reject
    SMA200_ATR_BUFFER   = 0.5   # ATR units of tolerance around SMA_200

    # ── RSI thresholds ────────────────────────────────────────────────────────
    RSI_OVERSOLD        = 35    # extreme low — now used as a HARD gate
    RSI_OVERBOUGHT      = 65    # extreme high — now used as a HARD gate

    # ── Confirmation controls ─────────────────────────────────────────────────
    CONFIRMATION_NEEDED = 3     # out of 4 signals required (RSI slope,
                                # RSI vs prev, band re-entry, candle body)

    # ── BB width adaptive filter ──────────────────────────────────────────────
    BB_WIDTH_LOOKBACK   = 50    # bars used to build the rolling distribution
    BB_WIDTH_PERCENTILE = 0.60  # reject when current width > this percentile
                                # of recent history (expansion phase)

    # ── Candle body ratio ─────────────────────────────────────────────────────
    BULLISH_BODY_FLOOR  = 0.55  # close must be in top 45 % of candle range
    BEARISH_BODY_CEIL   = 0.45  # close must be in bottom 55 % of candle range

    # ── VSA (volume-spread analysis) — optional ───────────────────────────────
    USE_VSA_FILTER      = False # set True to enable volume-spread confirmation
    VSA_SURGE_MAX       = 1.5   # for longs: reject if vol_surge > this AND
                                # the candle is still bearish (capitulation not
                                # yet confirmed by next-bar follow-through)

    # ── Required columns ──────────────────────────────────────────────────────
    _M15_REQUIRED = {
        "Close", "High", "Low",
        "ATR", "RSI", "rsi_slope",
        "SMA_20", "SMA_200",
        "Bollinger_Up", "Bollinger_Down",
        "adx_14", "bb_width",
    }
    _M30_REQUIRED = {"Close", "ATR", "SMA_20", "SMA_200", "adx_14"}

    # ─────────────────────────────────────────────────────────────────────────
    def __init__(self, m15_df, m30_df=None):
        self.m15_df = m15_df
        self.m30_df = m30_df if m30_df is not None else m15_df

    # ══════════════════════════════════════════════════════════════════════════
    # Internal helpers
    # ══════════════════════════════════════════════════════════════════════════

    def _safe_float(self, value, default=0.0):
        """Convert any scalar to float, returning default on NaN / None / inf."""
        try:
            if value is None:
                return default
            f = float(value)
            if f != f or f in (float("inf"), float("-inf")):
                return default
            return f
        except (TypeError, ValueError):
            return default

    def _data_ok(self):
        """
        Validate both DataFrames before touching any values.
        Returns (ok: bool, reason: str).
        """
        if self.m15_df is None or len(self.m15_df) < 2:
            return False, "mr_insufficient_m15_data"
        if self.m30_df is None or self.m30_df.empty:
            return False, "mr_insufficient_m30_data"

        missing_m15 = self._M15_REQUIRED - set(self.m15_df.columns)
        if missing_m15:
            return False, f"mr_missing_m15_cols_{'_'.join(sorted(missing_m15))}"

        missing_m30 = self._M30_REQUIRED - set(self.m30_df.columns)
        if missing_m30:
            return False, f"mr_missing_m30_cols_{'_'.join(sorted(missing_m30))}"

        return True, "ok"

    def _hold_plan(self, setup_type):
        """Return a fully keyed HOLD dict so synthesis_engine never KeyErrors."""
        return {
            "strategy":    "Mean Reversion",
            "magic":       200,
            "direction":   "HOLD",
            "entry":       None,
            "sl":          None,
            "tp":          None,
            "order_type":  "NONE",
            "setup_type":  setup_type,
            "regime_label": "sideways",
        }

    # ── Stage 1 helpers ───────────────────────────────────────────────────────

    def _bb_width_threshold(self):
        """
        Adaptive BB width threshold — 60th percentile of the last 50 bars.
        This is instrument-agnostic: it adjusts to Gold, FX majors, indices,
        and crypto without needing a hardcoded number per symbol.
        Falls back to a generous constant when insufficient data exists.
        """
        col = "bb_width"
        if col not in self.m15_df.columns or len(self.m15_df) < 5:
            return 0.04  # safe fallback
        series = self.m15_df[col].tail(self.BB_WIDTH_LOOKBACK).dropna()
        if series.empty:
            return 0.04
        return float(series.quantile(self.BB_WIDTH_PERCENTILE))

    def _is_bb_width_expanding(self, df, lookback=3):
        """
        Return True if bb_width has increased on every bar in the
        last `lookback` bars — i.e. volatility is actively expanding.
        """
        if df is None or len(df) < lookback + 1 or "bb_width" not in df.columns:
            return False
        recent = df["bb_width"].tail(lookback + 1).astype(float)
        return bool(recent.diff().dropna().gt(0).all())

    def _avg_adx(self, m15_val, m30_val):
        return (self._safe_float(m15_val) + self._safe_float(m30_val)) / 2.0

    # ── Stage 3 helpers ───────────────────────────────────────────────────────

    def _candle_body_ratio(self, row):
        """
        Where in the candle range did price close?
        0.0 = close at the low (fully bearish)
        1.0 = close at the high (fully bullish)
        0.5 = close in the middle
        Returns 0.5 on a doji / zero-range candle.
        """
        high  = self._safe_float(row.get("High", row.get("high", None)), 0.0)
        low   = self._safe_float(row.get("Low",  row.get("low",  None)), 0.0)
        close = self._safe_float(row.get("Close", row.get("close", None)), 0.0)
        candle_range = high - low
        if candle_range <= 0:
            return 0.5
        return (close - low) / candle_range

    # ── Stage 4 helpers ───────────────────────────────────────────────────────

    def _min_valid_above(self, entry, candidates):
        """Nearest level strictly above entry from a list of candidates."""
        valid = []
        for c in candidates:
            v = self._safe_float(c, None)
            if v is not None and v > entry:
                valid.append(v)
        return min(valid) if valid else None

    def _max_valid_below(self, entry, candidates):
        """Nearest level strictly below entry from a list of candidates."""
        valid = []
        for c in candidates:
            v = self._safe_float(c, None)
            if v is not None and v < entry:
                valid.append(v)
        return max(valid) if valid else None

    def _vsa_long_ok(self, m15_last, m15_prev):
        """
        Optional VSA check for longs.
        A very high-volume bearish candle without a bullish follow-through
        on the current bar is NOT yet a capitulation — reject it.
        Only active when USE_VSA_FILTER = True.
        """
        if not self.USE_VSA_FILTER:
            return True
        vol_surge = self._safe_float(m15_prev.get("vol_surge", 1.0), 1.0)
        prev_ratio = self._candle_body_ratio(m15_prev)
        curr_ratio = self._candle_body_ratio(m15_last)
        # High-volume down candle on the prior bar needs a bullish follow-through
        if vol_surge > self.VSA_SURGE_MAX and prev_ratio < 0.4:
            return curr_ratio >= self.BULLISH_BODY_FLOOR
        return True

    def _vsa_short_ok(self, m15_last, m15_prev):
        """Mirror of _vsa_long_ok for shorts."""
        if not self.USE_VSA_FILTER:
            return True
        vol_surge = self._safe_float(m15_prev.get("vol_surge", 1.0), 1.0)
        prev_ratio = self._candle_body_ratio(m15_prev)
        curr_ratio = self._candle_body_ratio(m15_last)
        if vol_surge > self.VSA_SURGE_MAX and prev_ratio > 0.6:
            return curr_ratio <= self.BEARISH_BODY_CEIL
        return True

    # ══════════════════════════════════════════════════════════════════════════
    # Public interface
    # ══════════════════════════════════════════════════════════════════════════

    def get_plan(self, direction):
        """
        Four-stage gatekeeper.  Returns a trade dict or a HOLD dict.

        Parameters
        ----------
        direction : str
            "BUY" or "SELL" from the synthesis engine.

        Returns
        -------
        dict
            Keys: strategy, magic, direction, entry, sl, tp,
                  order_type, setup_type, regime_label.
            direction == "HOLD" means the strategy vetoed this setup.
        """

        # ── Direction sanity ──────────────────────────────────────────────────
        if direction not in ("BUY", "SELL"):
            return self._hold_plan("mr_no_direction")

        # ── Data validation ───────────────────────────────────────────────────
        ok, reason = self._data_ok()
        if not ok:
            return self._hold_plan(reason)

        # ── Extract rows ──────────────────────────────────────────────────────
        m15_last = self.m15_df.iloc[-1]
        m15_prev = self.m15_df.iloc[-2]
        m30_last = self.m30_df.iloc[-1]

        # ── Extract scalar values safely ──────────────────────────────────────
        close           = self._safe_float(m15_last["Close"])
        high            = self._safe_float(m15_last.get("High", close))
        low             = self._safe_float(m15_last.get("Low",  close))
        atr             = self._safe_float(m15_last["ATR"])
        rsi             = self._safe_float(m15_last["RSI"],       50.0)
        rsi_slope       = self._safe_float(m15_last["rsi_slope"],  0.0)
        prev_rsi        = self._safe_float(m15_prev["RSI"],       50.0)
        sma20           = self._safe_float(m15_last["SMA_20"],    close)
        sma200          = self._safe_float(m15_last["SMA_200"],   close)
        lower_band      = self._safe_float(m15_last["Bollinger_Down"])
        upper_band      = self._safe_float(m15_last["Bollinger_Up"])
        prev_lower_band = self._safe_float(m15_prev["Bollinger_Down"])
        prev_upper_band = self._safe_float(m15_prev["Bollinger_Up"])
        adx_m15         = self._safe_float(m15_last["adx_14"],     0.0)
        bb_width        = self._safe_float(m15_last["bb_width"],   0.0)

        m30_close       = self._safe_float(m30_last["Close"])
        m30_atr         = self._safe_float(m30_last["ATR"],        atr)
        higher_sma200   = self._safe_float(m30_last["SMA_200"],   close)
        higher_tf_mean  = self._safe_float(m30_last["SMA_20"],    close)
        adx_m30         = self._safe_float(m30_last["adx_14"],     0.0)

        bb_mid          = (lower_band + upper_band) / 2.0
        avg_adx         = self._avg_adx(adx_m15, adx_m30)

        if atr <= 0:
            return self._hold_plan("mr_zero_atr")

        # ── Adaptive BB width threshold ───────────────────────────────────────
        bb_width_threshold = self._bb_width_threshold()

        # ══════════════════════════════════════════════════════════════════════
        # STAGE 1 — Regime Validation
        # ══════════════════════════════════════════════════════════════════════
        #
        # Three sub-checks must ALL pass:
        #   a) SMA_200 location  — are we on the right side to fade?
        #   b) ADX level         — is the market ranging, not trending?
        #   c) BB width          — is volatility stable, not expanding?

        bb_expanding = (
            self._is_bb_width_expanding(self.m15_df)
            or self._is_bb_width_expanding(self.m30_df)
        )
        trend_risk_ok = (
            avg_adx < self.ADX_MAX
            and bb_width <= bb_width_threshold
            and not bb_expanding
        )

        if direction == "BUY":
            # Allow longs when price is above (or just below with ATR buffer)
            # SMA_200 on at least one timeframe.
            regime_ok = (
                close >= sma200 - (self.SMA200_ATR_BUFFER * atr)
                or m30_close >= higher_sma200 - (self.SMA200_ATR_BUFFER * m30_atr)
            )
        else:  # SELL
            regime_ok = (
                close <= sma200 + (self.SMA200_ATR_BUFFER * atr)
                or m30_close <= higher_sma200 + (self.SMA200_ATR_BUFFER * m30_atr)
            )

        if not regime_ok:
            return self._hold_plan("mr_regime_counter_trend")

        if not trend_risk_ok:
            return self._hold_plan("mr_regime_trending_or_expanding")

        # ══════════════════════════════════════════════════════════════════════
        # STAGE 2 — Extreme Condition Detection
        # ══════════════════════════════════════════════════════════════════════
        #
        # The PREVIOUS bar must have touched / breached the Bollinger Band
        # AND RSI must have reached the oversold / overbought threshold.
        # This stage arms the setup.  It does NOT trigger entry on its own.

        if direction == "BUY":
            prev_close  = self._safe_float(m15_prev.get("Close", close))
            extreme_ok  = (
                prev_close <= prev_lower_band
                and self._safe_float(m15_prev.get("RSI", 50.0)) <= self.RSI_OVERSOLD
            )
        else:
            prev_close  = self._safe_float(m15_prev.get("Close", close))
            extreme_ok  = (
                prev_close >= prev_upper_band
                and self._safe_float(m15_prev.get("RSI", 50.0)) >= self.RSI_OVERBOUGHT
            )

        if not extreme_ok:
            return self._hold_plan(
                "mr_long_no_extreme" if direction == "BUY" else "mr_short_no_extreme"
            )

        # ══════════════════════════════════════════════════════════════════════
        # STAGE 3 — Reversal Confirmation
        # ══════════════════════════════════════════════════════════════════════
        #
        # Four confirmation signals — require at least CONFIRMATION_NEEDED:
        #   1. RSI slope pointing in the right direction
        #   2. Current RSI improving vs prior bar
        #   3. Price closing back inside the Bollinger Band
        #   4. Candle body ratio: bullish close for longs, bearish for shorts

        body_ratio = self._candle_body_ratio(m15_last)

        if direction == "BUY":
            signals = sum([
                rsi_slope > 0,                              # 1. momentum turning up
                rsi > prev_rsi,                             # 2. RSI improving
                close > lower_band,                         # 3. price back inside band
                body_ratio >= self.BULLISH_BODY_FLOOR,      # 4. bullish candle close
            ])
        else:
            signals = sum([
                rsi_slope < 0,                              # 1. momentum turning down
                rsi < prev_rsi,                             # 2. RSI deteriorating
                close < upper_band,                         # 3. price back inside band
                body_ratio <= self.BEARISH_BODY_CEIL,       # 4. bearish candle close
            ])

        if signals < self.CONFIRMATION_NEEDED:
            return self._hold_plan(
                "mr_long_insufficient_confirmation"
                if direction == "BUY"
                else "mr_short_insufficient_confirmation"
            )

        # Optional VSA filter
        if direction == "BUY" and not self._vsa_long_ok(m15_last, m15_prev):
            return self._hold_plan("mr_long_vsa_rejected")
        if direction == "SELL" and not self._vsa_short_ok(m15_last, m15_prev):
            return self._hold_plan("mr_short_vsa_rejected")

        # ══════════════════════════════════════════════════════════════════════
        # STAGE 4 — Order Construction
        # ══════════════════════════════════════════════════════════════════════
        #
        # Entry is the confirmed bar close.
        # SL and TP are measured from the actual entry so the intended RR
        # is never diluted by a loose band anchor (fix-doc section 2).
        #
        # TP logic:
        #   1. Compute the full ATR-based target (base RR = 2.0).
        #   2. Find the nearest logical reversion magnet above / below entry.
        #      Hierarchy: SMA_20 → Bollinger mid-band → M30 SMA_20.
        #   3. Cap TP at the magnet if it is closer than the base target.
        #   4. If the capped TP still achieves ≥ MIN_ACCEPTABLE_RR → accept.
        #      Otherwise → HOLD (no low-quality compressed targets).

        entry    = float(close)
        base_risk = atr * self.SL_ATR_MULTIPLIER

        if direction == "BUY":
            sl     = entry - base_risk
            rr_tp  = entry + (atr * self.TP_ATR_MULTIPLIER)

            # Nearest logical mean target above entry
            logical_tp = self._min_valid_above(
                entry, [sma20, bb_mid, higher_tf_mean]
            )
            candidate_tp = min(rr_tp, logical_tp) if logical_tp is not None else rr_tp

            risk   = entry - sl
            if risk <= 0:
                return self._hold_plan("mr_long_zero_risk")

            achieved_rr = (candidate_tp - entry) / risk
            if achieved_rr < self.MIN_ACCEPTABLE_RR:
                return self._hold_plan("mr_long_tp_too_close")

            tp = candidate_tp

        else:  # SELL
            sl     = entry + base_risk
            rr_tp  = entry - (atr * self.TP_ATR_MULTIPLIER)

            # Nearest logical mean target below entry
            logical_tp = self._max_valid_below(
                entry, [sma20, bb_mid, higher_tf_mean]
            )
            candidate_tp = max(rr_tp, logical_tp) if logical_tp is not None else rr_tp

            risk   = sl - entry
            if risk <= 0:
                return self._hold_plan("mr_short_zero_risk")

            achieved_rr = (entry - candidate_tp) / risk
            if achieved_rr < self.MIN_ACCEPTABLE_RR:
                return self._hold_plan("mr_short_tp_too_close")

            tp = candidate_tp

        # ── Final achieved RR for logging ─────────────────────────────────────
        final_rr = round(abs(tp - entry) / abs(entry - sl), 3)

        return {
            "strategy":     "Mean Reversion",
            "magic":        200,
            "direction":    direction,
            "entry":        round(entry, 5),
            "sl":           round(sl,    5),
            "tp":           round(tp,    5),
            "order_type":   "MARKET",
            "setup_type":   (
                "mr_rsi_confirmed_long"
                if direction == "BUY"
                else "mr_rsi_confirmed_short"
            ),
            "regime_label": "sideways",
            "achieved_rr":  final_rr,         # surfaced for logging / auditing
            "confirmations": signals,          # how many of 4 signals triggered
        }
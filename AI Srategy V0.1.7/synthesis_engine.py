from Strategies.breakout_hunter import BreakoutHunter
from Strategies.mean_reversion import MeanReversion
from Strategies.SuperTrendStrategy import SuperTrendStrategy
from Strategies.trend_follower import TrendFollower
from Strategies.GapFillStrategy import GapFillStrategy


class SynthesisEngine:
    """
    SynthesisEngine — central decision coordinator.

    Routes multi-timeframe AI analysis to the correct strategy class
    and returns a fully specified trade plan or a no-trade HOLD payload.

    Strategy registry
    ─────────────────
    100 — Trend Follower      trending regime,  MA bounce / breakout
    200 — Mean Reversion      ranging regime,   Bollinger + RSI fade
    300 — Breakout Hunter     breakout regime,  volume + S/R breach
    400 — SuperTrend          multi-TF SuperTrend consensus
    500 — Gap Fill            session gap with high fill probability

    Selection priority (evaluated top-down):
        1. Gap Fill   — detected session gap with valid classification
        2. SuperTrend — multi-timeframe SuperTrend consensus
        3. Breakout   — volume + range breach confirmed
        4. Range      — ADX + BB width ranging environment
        5. Trending   — strong ADX + aligned MAs
        6. Fallbacks  — strength-based routing with regime requirement
        7. No Trade   — nothing qualifies
    """

    STRATEGY_META = {
        100: {
            "name":   "Trend Follower-100",
            "focus":  "Focus on Moving Average bounces and breakout confirmation.",
            "regime": "trending",
        },
        200: {
            "name":   "Mean Reversion-200",
            "focus":  "Focus on RSI overbought/oversold and Bollinger Band mean reversion.",
            "regime": "sideways",
        },
        300: {
            "name":   "Breakout Hunter-300",
            "focus":  "Focus on volume spikes and support/resistance breach tests.",
            "regime": "breakout",
        },
        400: {
            "name":   "Super Trend - 400",
            "focus":  "Focus on the SuperTrend Strategy.",
            "regime": "Super Trend",
        },
        500: {
            "name":   "Gap Fill Strategy - 500",
            "focus":  "Gap fill. Fade high-probability session gaps back to prev close.",
            "regime": "Gap Fill",
        },
    }

    def __init__(self, all_data):
        self.data        = all_data
        self.weights     = {"D1": 5, "H4": 4, "H1": 3, "M30": 2, "M15": 1}
        self.total_points = sum(self.weights.values())

    # ══════════════════════════════════════════════════════════════════════════
    # Safe data accessors
    # ══════════════════════════════════════════════════════════════════════════

    def _safe_float(self, value, default=0.0):
        try:
            if value is None:
                return default
            return float(value)
        except (TypeError, ValueError):
            return default

    def _get_df(self, timeframe):
        payload = self.data.get(timeframe)
        return payload.get("df") if payload else None

    def _get_ai(self, timeframe):
        payload = self.data.get(timeframe)
        return payload.get("ai", {}) if payload else {}

    def _get_last_value(self, timeframe, column, default=0.0):
        df = self._get_df(timeframe)
        if df is None or df.empty or column not in df.columns:
            return default
        return self._safe_float(df.iloc[-1][column], default)

    # ══════════════════════════════════════════════════════════════════════════
    # Key level aggregation
    # ══════════════════════════════════════════════════════════════════════════

    def _combine_key_levels(self):
        resistance = []
        support    = []
        for timeframe in ("H1", "M30", "M15"):
            ai_payload = self._get_ai(timeframe)
            key_levels = ai_payload.get("key_levels", {})
            resistance.extend(key_levels.get("resistance", []))
            support.extend(key_levels.get("support",    []))
        return {
            "resistance": [lv for lv in resistance if lv is not None],
            "support":    [lv for lv in support    if lv is not None],
        }

    # ══════════════════════════════════════════════════════════════════════════
    # Confluence calculation
    # ══════════════════════════════════════════════════════════════════════════

    def calculate_confluence(self):
        """
        Aggregate weighted AI votes across all available timeframes.

        Returns (direction, strength_pct):
            direction   — "BUY" | "SELL" | "HOLD"
            strength_pct — 0–100 float expressing conviction
        """
        buy_pts  = 0.0
        sell_pts = 0.0

        for timeframe, weight in self.weights.items():
            if timeframe not in self.data:
                continue
            ai         = self._get_ai(timeframe)
            action     = str(ai.get("suggested_action", "HOLD")).upper()
            # Weight by optional AI confidence score (0.0–1.0)
            confidence = float(ai.get("confidence", 1.0))
            confidence = max(0.1, min(1.0, confidence))
            adjusted   = weight * confidence

            if   action == "BUY":  buy_pts  += adjusted
            elif action == "SELL": sell_pts += adjusted

        if buy_pts == 0 and sell_pts == 0:
            return "HOLD", 0.0
        if buy_pts == sell_pts:
            return "HOLD", (buy_pts / self.total_points) * 100

        if buy_pts > sell_pts:
            return "BUY",  (buy_pts  / self.total_points) * 100
        return "SELL", (sell_pts / self.total_points) * 100

    # ══════════════════════════════════════════════════════════════════════════
    # Regime detection helpers
    # ══════════════════════════════════════════════════════════════════════════

    def _trend_alignment_count(self, direction):
        expected = "bullish" if direction == "BUY" else "bearish"
        count    = 0
        for tf in ("D1", "H4", "H1"):
            trend = str(self._get_ai(tf).get("trend_direction", "")).lower()
            if trend == expected:
                count += 1
        return count

    def _average_metric(self, timeframes, column):
        values = []
        for tf in timeframes:
            v = self._get_last_value(tf, column, None)
            if v is not None:
                values.append(v)
        return sum(values) / len(values) if values else 0.0

    def _supertrend_signal_to_side(self, value):
        signal = str(value).strip().lower()
        if signal == "buy":  return  1
        if signal == "sell": return -1
        return 0

    def _get_last_signal_side(self, timeframe):
        df = self._get_df(timeframe)
        if df is None or df.empty or "SuperTrend_Signal" not in df.columns:
            return 0
        return self._supertrend_signal_to_side(df.iloc[-1]["SuperTrend_Signal"])

    def _m15_supertrend_flip_count(self, lookback=32):
        df = self._get_df("M15")
        if df is None or df.empty or "SuperTrend_Signal" not in df.columns:
            return lookback + 1
        recent = df["SuperTrend_Signal"].tail(lookback).astype(str).str.strip().str.lower()
        if recent.empty:
            return lookback + 1
        return int(recent.ne(recent.shift(1)).fillna(False).sum() - 1)

    def _get_supertrend_setup(self):
        sides = {tf: self._get_last_signal_side(tf)
                 for tf in ("D1", "H4", "H1", "M30", "M15")}
        bullish = sum(1 for s in sides.values() if s ==  1)
        bearish = sum(1 for s in sides.values() if s == -1)

        if bullish >= 3 and bullish > bearish:
            direction, side = "BUY",  1
        elif bearish >= 3 and bearish > bullish:
            direction, side = "SELL", -1
        else:
            return {"direction": "HOLD", "exposure": 0.0,
                    "setup_type": "supertrend_flat"}

        flip_count    = self._m15_supertrend_flip_count(32)
        consensus_cnt = max(bullish, bearish)

        # Strong: H4 and D1 both agree — no recent M15 flip required
        if sides["H4"] == side and sides["D1"] == side:
            return {"direction": direction, "exposure": 2.0,
                    "setup_type": "strong_supertrend_regime"}

        # Mixed: broad consensus but M15 must be stable
        if consensus_cnt >= 4 and flip_count == 0:
            return {"direction": direction, "exposure": 1.0,
                    "setup_type": "mixed_supertrend_regime"}

        return {"direction": "HOLD", "exposure": 0.0,
                "setup_type": "supertrend_flat"}

    def _is_range_regime(self):
        avg_adx   = self._average_metric(("M15", "M30", "H1"), "adx_14")
        avg_width = self._average_metric(("M15", "M30"),        "bb_width")
        return avg_adx <= 20 and avg_width <= 0.04

    def _is_breakout_regime(self, direction):
        m15_df = self._get_df("M15")
        if m15_df is None or len(m15_df) < 6:
            return False
        current_close = self._get_last_value("M15", "Close")
        vol_surge     = self._get_last_value("M15", "vol_surge", 1.0)
        prior_slice   = m15_df.iloc[-6:-1]
        prior_high    = self._safe_float(prior_slice["High"].max(), current_close)
        prior_low     = self._safe_float(prior_slice["Low"].min(),  current_close)
        if direction == "BUY":
            return current_close > prior_high and vol_surge >= 1.15
        if direction == "SELL":
            return current_close < prior_low  and vol_surge >= 1.15
        return False

    def _is_trending_regime(self, direction, strength):
        avg_adx       = self._average_metric(("M15", "H1", "H4"), "adx_14")
        aligned_trends = self._trend_alignment_count(direction)
        return strength >= 70 and avg_adx >= 22 and aligned_trends >= 2

    # ── Gap Fill regime check ─────────────────────────────────────────────────

    def _is_gap_fill_regime(self):
        """
        Quick pre-screen for a session gap on the M15 DataFrame.

        Returns True when there is a time gap of more than 20 minutes between
        two consecutive M15 bars somewhere in the recent history.  The full
        gap classification and validation is done inside GapFillStrategy itself;
        this method is just a fast gate to avoid building the strategy object
        on every bar when no gap exists.

        Only checks the last 50 bars to avoid scanning the entire history.
        """
        import pandas as pd

        m15_df = self._get_df("M15")
        if m15_df is None or len(m15_df) < 10:
            return False
        if "time" not in m15_df.columns:
            return False

        try:
            times = pd.to_datetime(m15_df["time"].tail(50), errors="coerce")
            deltas = times.diff().dt.total_seconds().dropna() / 60.0
            return bool((deltas > 20).any())
        except Exception:
            return False

    # ══════════════════════════════════════════════════════════════════════════
    # Strategy selection
    # ══════════════════════════════════════════════════════════════════════════

    def select_strategy(self, direction, strength):
        """
        Select the most appropriate strategy for current market conditions.

        Priority order
        ──────────────
        1. Gap Fill (500)     — session gap present; classified as fillable
        2. SuperTrend (400)   — multi-TF consensus; must agree with confluence
        3. Breakout (300)     — range breach + vol surge; strength ≥ 40
        4. Mean Reversion (200) — ADX + BB ranging regime
        5. Trend Follower (100) — strong ADX + aligned higher-TF trends
        6. Strength fallbacks — with regime confirmation; no blind routing
        7. No Trade           — nothing qualifies
        """

        # ── 1. Gap Fill — highest priority when a gap is present ─────────────
        # The gap fill direction is set by the gap itself, so we pass the
        # confluence direction only as a soft hint.  Conflicts are handled
        # inside GapFillStrategy.get_plan().
        if self._is_gap_fill_regime():
            return {"magic": 500, **self.STRATEGY_META[500]}

        # ── 2. SuperTrend — requires explicit confluence agreement ────────────
        supertrend_setup = self._get_supertrend_setup()
        st_dir = supertrend_setup["direction"]
        if st_dir != "HOLD" and direction == st_dir:
            return {"magic": 400, **self.STRATEGY_META[400]}

        # ── HOLD after this point needs no further routing ───────────────────
        if direction == "HOLD":
            return {
                "name":   "No Trade",
                "magic":  None,
                "focus":  "No directional edge — preserve capital.",
                "regime": "neutral",
            }

        # ── 3. Breakout ───────────────────────────────────────────────────────
        if self._is_breakout_regime(direction) and strength >= 40:
            return {"magic": 300, **self.STRATEGY_META[300]}

        # ── 4. Mean Reversion — range regime required ─────────────────────────
        if self._is_range_regime():
            return {"magic": 200, **self.STRATEGY_META[200]}

        # ── 5. Trend Follower ─────────────────────────────────────────────────
        if self._is_trending_regime(direction, strength):
            return {"magic": 100, **self.STRATEGY_META[100]}

        # ── 6. Fallbacks — regime gated, not blind ────────────────────────────
        if strength >= 75:
            return {"magic": 100, **self.STRATEGY_META[100]}

        if strength >= 45 and self._is_range_regime():
            return {"magic": 200, **self.STRATEGY_META[200]}

        # ── 7. No clear regime match ──────────────────────────────────────────
        return {
            "name":   "No Trade",
            "magic":  None,
            "focus":  "No regime match at current strength.",
            "regime": "neutral",
        }

    # ══════════════════════════════════════════════════════════════════════════
    # Strategy instantiation
    # ══════════════════════════════════════════════════════════════════════════

    def _build_strategy(self, magic):
        m15_df = self._get_df("M15")
        d1_df  = self._get_df("D1")
        h1_df  = self._get_df("H1")
        m30_df = self._get_df("M30")

        if magic == 100:
            return TrendFollower(m15_df, d1_df, h1_df)
        if magic == 200:
            return MeanReversion(m15_df, m30_df)
        if magic == 300:
            return BreakoutHunter(m15_df, h1_df, self._combine_key_levels())
        if magic == 400:
            return SuperTrendStrategy(m15_df, m30_df, h1_df,
                                      self._get_df("H4"), d1_df)
        if magic == 500:
            # Pass D1 so GapFillStrategy can use the D1 previous close
            # for a cleaner gap reference than M15-derived prev_close
            return GapFillStrategy(m15_df, d1_df)
        return None

    # ══════════════════════════════════════════════════════════════════════════
    # Final decision
    # ══════════════════════════════════════════════════════════════════════════

    def get_final_decision(self):
        """
        Orchestrate confluence, strategy selection, and plan construction.

        Returns a fully keyed dict suitable for main.py's record_trade().
        direction == "HOLD" indicates no trade should be placed.
        """
        direction, strength = self.calculate_confluence()
        strategy_meta       = self.select_strategy(direction, strength)

        # ── No-trade path ─────────────────────────────────────────────────────
        if strategy_meta["magic"] is None:
            return {
                "direction":    "HOLD",
                "strength":     strength,
                "strategy":     strategy_meta["name"],
                "magic_number": None,
                "prompt_focus": strategy_meta["focus"],
                "regime":       strategy_meta["regime"],
                "entry":        None,
                "sl":           None,
                "tp":           None,
                "order_type":   "NONE",
                "setup_type":   "no_trade",
            }

        # ── Build and run the selected strategy ───────────────────────────────
        strategy      = self._build_strategy(strategy_meta["magic"])
        if strategy is None:
            return {
                "direction":    "HOLD",
                "strength":     strength,
                "strategy":     strategy_meta["name"],
                "magic_number": strategy_meta["magic"],
                "prompt_focus": strategy_meta["focus"],
                "regime":       strategy_meta["regime"],
                "entry":        None,
                "sl":           None,
                "tp":           None,
                "order_type":   "NONE",
                "setup_type":   "strategy_build_failed",
                "exposure":     0.0,
            }

        plan           = strategy.get_plan(direction)
        plan_direction = plan.get("direction", direction)

        # ── Strategy vetoed the trade ─────────────────────────────────────────
        if plan_direction == "HOLD":
            return {
                "direction":    "HOLD",
                "strength":     strength,
                "strategy":     strategy_meta["name"],
                "magic_number": plan.get("magic", strategy_meta["magic"]),
                "prompt_focus": strategy_meta["focus"],
                "regime":       plan.get("regime_label", strategy_meta["regime"]),
                "entry":        None,
                "sl":           None,
                "tp":           None,
                "order_type":   "NONE",
                "setup_type":   plan.get("setup_type", "strategy_rejected"),
                "exposure":     0.0,
            }

        # ── Valid trade ───────────────────────────────────────────────────────
        return {
            "direction":    plan_direction,
            "strength":     strength,
            "strategy":     strategy_meta["name"],
            "magic_number": plan["magic"],
            "prompt_focus": strategy_meta["focus"],
            "regime":       plan.get("regime_label",  strategy_meta["regime"]),
            "entry":        plan["entry"],
            "sl":           plan["sl"],
            "tp":           plan["tp"],
            "order_type":   plan.get("order_type",    "MARKET"),
            "setup_type":   plan.get("setup_type",    "default"),
            "exposure":     plan.get("exposure",      1.0),
            # Pass through gap-specific diagnostics when present
            "gap_type":     plan.get("gap_type",      None),
            "gap_size":     plan.get("gap_size",      None),
            "prev_close":   plan.get("prev_close",    None),
            "tp1":          plan.get("tp1",           None),
            "achieved_rr":  plan.get("achieved_rr",   None),
        }
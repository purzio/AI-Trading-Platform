import pandas as pd
import json
from io import StringIO
from openai import OpenAI

class agent:
    LEVEL_LOOKBACK = 100
    LEVEL_PIVOT_ORDER = 3
    LEVEL_ATR_MULT = 10
    LEVEL_PCT_FLOOR = 0.01
    LEVEL_PCT_CAP = 0.05

    def __init__(self, api_key, model="deepseek-reasoner", temperature=0.0,
                 max_tokens=4000):
        self.client = OpenAI(api_key=api_key, base_url="https://api.deepseek.com")
        self.model = model
        self.temperature = temperature
        self.max_tokens = max_tokens
        # Total tokens consumed by the most recent API call (prompt +
        # completion + reasoning). Read by main.py's token-budget guard.
        self.last_token_usage = 0
        self.system_prompt = """
Role: Senior Quantitative Market Analyst and Technical Strategist.

Task: Perform a multi-factor technical analysis on a specific asset using the provided data points to generate a high-probability trading recommendation.

Data Inputs:

Levels: Recent, actionable Support and Resistance derived from nearby structural pivots.

Trend Structure: SMA (20, 50, 200), EMA (20, 50, 200), KAMA, and SuperTrend Signal.

Volatility & Momentum: Bollinger Bands (Upper/Lower/Width), RSI, RSI Slope, ADX, and ATR.

Volume: Volume MA (10 periods) and 'vol_surge' to confirm conviction. Higher `vol_surge` implies stronger participation.

Reasoning Process (Chain of Thought):

Evaluate price relative to SMA 200, EMA stack, and SuperTrend to establish the primary regime.

Use ADX to distinguish trending from ranging conditions.

Check RSI, RSI slope, and Bollinger Band positioning for exhaustion, continuation, or breakout conditions.

Use the nearest actionable support or resistance plus ATR to determine a logical stop-loss zone.

Cross-reference price action with Volume MA and vol_surge to confirm conviction.

Constraints:

Output MUST be a single, valid JSON object.

No markdown preamble or conversational filler.

The stop_loss_suggestion must demonstrate a calculation based on ATR (e.g., "Price +/- 2*ATR"):
{
  "trend_direction": "bullish | bearish | ranging",
  "suggested_action": "BUY | SELL | HOLD",
  "technical_summary": "[One sentence synthesizing SMA stack and RSI status]",
  "stop_loss_suggestion": "[Specific price point calculated via ATR context]",
  "brief_reasoning": "[Concise logic explaining the confluence of indicators and S/R levels]"
}
"""

    def _safe_float(self, value, default=None):
        try:
            if pd.isna(value):
                return default
            return float(value)
        except (TypeError, ValueError):
            return default

    def _resolve_proximity(self, current_price, atr):
        atr = atr or 0.0
        atr_component = atr * self.LEVEL_ATR_MULT
        pct_floor = current_price * self.LEVEL_PCT_FLOOR
        pct_cap = current_price * self.LEVEL_PCT_CAP
        return min(max(atr_component, pct_floor), pct_cap)

    def _find_pivot_values(self, series, pivot_type, order=None):
        order = order or self.LEVEL_PIVOT_ORDER
        if series is None or len(series) < (order * 2 + 1):
            return []

        pivots = []
        for idx in range(order, len(series) - order):
            current = self._safe_float(series.iloc[idx])
            left = series.iloc[idx - order:idx]
            right = series.iloc[idx + 1:idx + order + 1]

            if current is None:
                continue

            if pivot_type == "high" and current > left.max() and current > right.max():
                pivots.append(current)
            elif pivot_type == "low" and current < left.min() and current < right.min():
                pivots.append(current)

        return pivots

    def _unique_levels(self, levels):
        unique = []
        seen = set()
        for level in levels:
            normalized = round(float(level), 5)
            if normalized not in seen:
                seen.add(normalized)
                unique.append(normalized)
        return unique

    def _calculate_levels_from_csv(self, df, lookback=None, pivot_order=None):
        """
        Computes recent actionable support and resistance levels using
        multi-bar pivots plus an ATR-aware proximity filter.
        """
        if df is None or df.empty:
            return [None, None, None], [None, None, None]

        lookback = lookback or self.LEVEL_LOOKBACK
        pivot_order = pivot_order or self.LEVEL_PIVOT_ORDER
        df_recent = df.tail(lookback).reset_index(drop=True)

        current_price = self._safe_float(df_recent["Close"].iloc[-1], 0.0)
        atr = self._safe_float(df_recent["ATR"].iloc[-1], 0.0) if "ATR" in df_recent.columns else 0.0
        proximity = self._resolve_proximity(current_price, atr)

        swing_highs = self._find_pivot_values(df_recent["High"], "high", pivot_order)
        swing_lows = self._find_pivot_values(df_recent["Low"], "low", pivot_order)

        resistance = sorted(
            self._unique_levels(
                [h for h in swing_highs if current_price < h < current_price + proximity]
            )
        )[:3]
        support = sorted(
            self._unique_levels(
                [l for l in swing_lows if current_price - proximity < l < current_price]
            ),
            reverse=True,
        )[:3]

        while len(resistance) < 3:
            resistance.append(None)
        while len(support) < 3:
            support.append(None)

        return resistance, support

    def build_htf_snapshot(self, csv_paths):
        """
        Build a compact higher-timeframe context block from the latest CSVs.
        csv_paths: {"D1": Path, "H4": Path, ...} -> one summary line per TF.
        Unreadable files are silently skipped; returns "" if nothing usable.
        """
        lines = []
        for tf, path in csv_paths.items():
            try:
                df = pd.read_csv(path)
                if "Close" not in df.columns:
                    continue
                df = df.dropna(subset=["Close"])
                if df.empty:
                    continue
                last = df.iloc[-1]

                def fmt(col):
                    v = last.get(col)
                    if v is None or pd.isna(v):
                        return "n/a"
                    return f"{float(v):.5g}"

                lines.append(
                    f"- {tf}: Close={fmt('Close')}, SMA200={fmt('SMA_200')}, "
                    f"EMA20={fmt('EMA_20')}, EMA50={fmt('EMA_50')}, "
                    f"RSI={fmt('RSI')}, ADX={fmt('adx_14')}, ATR={fmt('ATR')}, "
                    f"SuperTrend={last.get('SuperTrend_Signal', 'N/A')}"
                )
            except Exception:
                continue
        return "\n".join(lines)

    def analyze_csv(self, file_path, symbol="Unknown", additional_context="",
                    htf_context=""):
        try:
            # 1. Read CSV with correct column names
            df = pd.read_csv(file_path)
            required_cols = ["Close", "High", "Low", "ATR"]
            missing_cols = [col for col in required_cols if col not in df.columns]
            if missing_cols:
                return f"Error: CSV missing required columns: {', '.join(missing_cols)}"

            # Remove rows missing core pricing/ATR data while allowing optional indicator columns.
            df = df.dropna(subset=required_cols).reset_index(drop=True)
            if df.empty:
                return "Error: CSV contains no valid data after removing NaN indicators."
            
            # 2. Extract latest indicators from the LAST row of the CSV
            latest = df.iloc[-1]
            indicators = {
                "price_close": latest['Close'],
                "sma_20": latest.get('SMA_20'),
                "sma_50": latest.get('SMA_50'),
                "sma_200": latest.get('SMA_200'),
                "ema_20": latest.get('EMA_20'),
                "ema_50": latest.get('EMA_50'),
                "ema_200": latest.get('EMA_200'),
                "kama": latest.get('KAMA'),
                "bollinger_up": latest.get('Bollinger_Up'),
                "bollinger_down": latest.get('Bollinger_Down'),
                "rsi": latest.get('RSI'),
                "atr": latest.get('ATR'),
                "adx": latest.get('adx_14'),
                "rsi_slope": latest.get('rsi_slope'),
                "bb_width": latest.get('bb_width'),
                "ma_spread": latest.get('ma_spread'),
                "volume_ma": latest.get('Volume_MA'),
                "vol_surge": latest.get('vol_surge'),
                "supertrend_signal": latest.get('SuperTrend_Signal', 'N/A'),
            }

            # 3. Pre-compute Support/Resistance using corrected headers
            resistance_levels, support_levels = self._calculate_levels_from_csv(df)
            nearest_resistance = next((level for level in resistance_levels if level is not None), None)
            nearest_support = next((level for level in support_levels if level is not None), None)
            
            # 4. Build the AI Prompt with indicators and levels
            prompt = f"""
Analyze {symbol}. 
Context: {additional_context}

LATEST MARKET DATA:
- Analyze {symbol} {additional_context}.
- Current Price: {indicators['price_close']}
- SMA: 20={indicators['sma_20']}, 50={indicators['sma_50']}, 200={indicators['sma_200']}
- EMA: 20={indicators['ema_20']}, 50={indicators['ema_50']}, 200={indicators['ema_200']}
- KAMA: {indicators['kama']}
- Bollinger Bands: Upper={indicators['bollinger_up']}, Lower={indicators['bollinger_down']}, Width={indicators['bb_width']}
- Momentum (RSI): {indicators['rsi']} (Slope: {indicators['rsi_slope']})
- Trend Strength (ADX): {indicators['adx']}
- ATR: {indicators['atr']}
- Volume MA: {indicators['volume_ma']}
- Volume Surge: {indicators['vol_surge']}
- MA Spread: {indicators['ma_spread']}
- SuperTrend Signal: {indicators['supertrend_signal']}

LEVELS IDENTIFIED (recent, proximity-filtered):
- Resistance: {resistance_levels}
- Support: {support_levels}
- Nearest Resistance: {nearest_resistance}
- Nearest Support: {nearest_support}
{f'''
HIGHER-TIMEFRAME CONTEXT (latest values, for alignment):
{htf_context}

Alignment rule: weigh this timeframe's setup against the higher-timeframe
context above. If the higher timeframes contradict the local setup
(e.g. D1 bearish while this TF prints a BUY), reduce confidence and prefer
HOLD unless the local evidence is very strong. Mention the alignment (or
conflict) explicitly in brief_reasoning.
''' if htf_context else ''}
Instructions:
            - Use SMA200, EMA alignment, and SuperTrend to identify the primary regime.
            - If SuperTrend agrees with SMA/EMA structure, confidence increases.
            - If SuperTrend conflicts with the setup, reduce confidence and prefer HOLD unless the reversal evidence is very strong.
            - If ADX < 20, the market is ranging; prioritize nearby Support/Resistance and Bollinger context.
            - If ADX > 25, the market is trending; prioritize SMA/EMA alignment and SuperTrend confirmation.
            - Use RSI Slope to identify if momentum is fading or accelerating.
            - Use Bollinger upper/lower levels to decide whether price is stretched or breaking out.
            - Use Volume MA and vol_surge to confirm whether the move has conviction.
            - Base Stop Loss on the nearest actionable support/resistance with ATR breathing room.
            - Mention if the nearest support/resistance is close enough to matter for the current setup.

Identify Golden Cross/Death Cross scenarios, classify the regime, and suggest a Stop Loss based on ATR.
"""
            # 5. Get AI reasoning
            model_response = self.analyze_market(prompt)
            if not model_response: return None

            # 6. Parse and Merge
            try:
                clean_response = model_response.replace('```json', '').replace('```', '').strip()
                reasoning_data = json.loads(clean_response)
                
                reasoning_data["key_levels"] = {
                    "resistance": resistance_levels,
                    "support": support_levels,
                    "nearest_resistance": nearest_resistance,
                    "nearest_support": nearest_support,
                }
                return json.dumps(reasoning_data, indent=2)

            except Exception as e:
                print(f"JSON Parse Error: {e}")
                return None
        
        except Exception as e:
            print(f"Unexpected error in analyze_csv: {e}")
            return None

    def analyze_market(self, data_prompt):
        self.last_token_usage = 0
        try:
            response = self.client.chat.completions.create(
                model=self.model,
                messages=[
                    {"role": "system", "content": self.system_prompt},
                    {"role": "user", "content": data_prompt}
                ],
                # deepseek-reasoner ignores temperature; harmless to send.
                temperature=self.temperature,
                max_tokens=self.max_tokens
            )
            usage = getattr(response, "usage", None)
            if usage is not None:
                self.last_token_usage = int(getattr(usage, "total_tokens", 0) or 0)
            return response.choices[0].message.content
        except Exception as e:
            print(f"API Error: {e}")
            return None

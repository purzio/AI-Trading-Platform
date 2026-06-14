import pandas as pd
import numpy as np
import os
from pathlib import Path

class CSVProcessor:
    def __init__(self, market_data_path):
        self.market_data_path = market_data_path

    def _standardize_and_clean(self, df):
        """Standardizes core columns and aggressively removes duplicates."""
        df.columns = [col.strip().lower() for col in df.columns]
        
        # Added new AI features to the removal list to prevent column duplication
        to_remove = [
            'sma_20', 'sma_50', 'sma_200', 
            'ema_20', 'ema_50', 'ema_200', 
            'bollinger_up', 'bollinger_down', 
            'volume_ma', 'rsi', 'atr', 'kama',
            'dist_sma_200', 'ma_spread', 'adx_14', 
            'bb_width', 'ema_50_slope', 'rsi_slope', 'vol_surge'
        ]
        df = df.drop(columns=[c for c in to_remove if c in df.columns], errors='ignore')
        df = df.loc[:, ~df.columns.duplicated()]

        column_map = {
            'open': 'Open', 'high': 'High', 'low': 'Low', 
            'close': 'Close', 'tick_volume': 'tick_volume'
        }
        df = df.rename(columns={k: v for k, v in column_map.items() if k in df.columns})
        return df

    def calculate_kama(self, series, n=10, pow1=2, pow2=30):
        """Calculates Kaufman's Adaptive Moving Average (AMA in MT5)"""
        close = series.values
        change = np.abs(series.diff(n).values)
        volatility = series.diff().abs().rolling(n).sum().values
        er = np.divide(change, volatility, out=np.zeros_like(change), where=volatility != 0)
        fastest, slowest = 2 / (pow1 + 1), 2 / (pow2 + 1)
        sc = (er * (fastest - slowest) + slowest) ** 2
        
        kama = np.zeros_like(close)
        kama[n] = close[n]
        for i in range(n + 1, len(series)):
            kama[i] = kama[i-1] + sc[i] * (close[i] - kama[i-1])
        
        kama[:n] = np.nan
        return pd.Series(kama, index=series.index)
       
    def calculate_indicators(self, df, log_steps):
        """Adds standard indicators and advanced AI features with zero-safe division."""
        df = df.copy()
        period = 14
        
        # 1. Base Moving Averages
        log_steps.append("[~] Step 3: Calculating Base MAs...")
        df['SMA_20'] = df['Close'].rolling(window=20).mean()
        df['SMA_50'] = df['Close'].rolling(window=50).mean()
        df['SMA_200'] = df['Close'].rolling(window=200).mean()
        df['EMA_20'] = df['Close'].ewm(span=20, adjust=False).mean()
        df['EMA_50'] = df['Close'].ewm(span=50, adjust=False).mean()
        df['EMA_200'] = df['Close'].ewm(span=200, adjust=False).mean()
        df['KAMA'] = self.calculate_kama(df["Close"], n=10)

        # 2. AI Feature: Trend Overextension & MA Spread (Crash-Proof)
        log_steps.append("[+] Step 4: Calculating Trend Distances (Safe)...")
        # Quantifies trend strength and mean reversion risk
        df['dist_sma_200'] = np.divide((df['Close'] - df['SMA_200']), df['SMA_200'], 
                                       out=np.zeros_like(df['Close']), where=df['SMA_200'] != 0)
        # Quantifies the strength of a "Golden Cross" or "Death Cross"
        df['ma_spread'] = np.divide((df['EMA_50'] - df['EMA_200']), df['EMA_200'], 
                                    out=np.zeros_like(df['Close']), where=df['EMA_200'] != 0)

        # 3. Bollinger Bands & BB Width (Crash-Proof)
        log_steps.append("[~] Step 5: Calculating Volatility Squeeze (Safe)...")
        std_dev = df['Close'].rolling(window=20).std()
        df['Bollinger_Up'] = df['SMA_20'] + (std_dev * 2)
        df['Bollinger_Down'] = df['SMA_20'] - (std_dev * 2)
        # Anticipates volatility "explosions"
        df['bb_width'] = np.divide((df['Bollinger_Up'] - df['Bollinger_Down']), df['SMA_20'], 
                                   out=np.zeros_like(df['Close']), where=df['SMA_20'] != 0)

        

        # 4. RSI (Wilder's MT5 Logic) & Momentum Slopes
        log_steps.append("[~] Step 6: Calculating RSI and Momentum Slopes...")
        delta = df['Close'].diff()
        gain, loss = delta.where(delta > 0, 0), -delta.where(delta < 0, 0)
        avg_gain, avg_loss = np.zeros(len(df)), np.zeros(len(df))
        
        # Initialization (SMA of first 14)
        avg_gain[period], avg_loss[period] = gain[1:period+1].mean(), loss[1:period+1].mean()
        
        # Wilder's smoothing recursion (Recursive memory)
        for i in range(period + 1, len(df)):
            avg_gain[i] = (avg_gain[i-1] * (period - 1) + gain.iloc[i]) / period
            avg_loss[i] = (avg_loss[i-1] * (period - 1) + loss.iloc[i]) / period
        
        # Safe RS and RSI calculation to prevent division by zero during flat loss
        rs = np.divide(avg_gain, avg_loss, out=np.full_like(avg_gain, 100.0), where=avg_loss != 0)
        df['RSI'] = np.where(avg_loss == 0, 100, 100 - (100 / (1 + rs)))
        
        # Identifies momentum exhaustion before the price turns
        df['rsi_slope'] = (df['RSI'] - df['RSI'].shift(3)) / 3
        df['ema_50_slope'] = (df['EMA_50'] - df['EMA_50'].shift(3)) / 3
     
        # 5. ADX Calculation (Wilder's Logic - Zero-Safe Version)
        log_steps.append("[+] Step 7: Calculating ADX_14 (Safe Division)...")
        # Identifies if the AI should use trend-following or mean-reversion logic
        hl, hc, lc = df['High']-df['Low'], abs(df['High']-df['Close'].shift()), abs(df['Low']-df['Close'].shift())
        tr = pd.concat([hl, hc, lc], axis=1).max(axis=1)
        
        up_move = df['High'].diff()
        down_move = df['Low'].shift() - df['Low']
        plus_dm = np.where((up_move > down_move) & (up_move > 0), up_move, 0)
        minus_dm = np.where((down_move > up_move) & (down_move > 0), down_move, 0)
        
        # Smoothing TR, +DM, -DM (s_tr prevents shadowing built-in str)
        s_tr, s_plus, s_minus = np.zeros(len(df)), np.zeros(len(df)), np.zeros(len(df))
        s_tr[period], s_plus[period], s_minus[period] = tr[1:period+1].sum(), plus_dm[1:period+1].sum(), minus_dm[1:period+1].sum()
        for i in range(period + 1, len(df)):
            s_tr[i] = s_tr[i-1] - (s_tr[i-1]/period) + tr.iloc[i]
            s_plus[i] = s_plus[i-1] - (s_plus[i-1]/period) + plus_dm[i]
            s_minus[i] = s_minus[i-1] - (s_minus[i-1]/period) + minus_dm[i]
            
        plus_di = np.divide(100 * s_plus, s_tr, out=np.zeros_like(s_plus), where=s_tr != 0)
        minus_di = np.divide(100 * s_minus, s_tr, out=np.zeros_like(s_minus), where=s_tr != 0)
        di_sum = plus_di + minus_di
        dx = np.divide(100 * abs(plus_di - minus_di), di_sum, out=np.zeros_like(di_sum), where=di_sum != 0)
        
        adx = np.zeros(len(df))
        adx[period*2-1] = dx[period:period*2].mean()
        for i in range(period*2, len(df)):
            adx[i] = (adx[i-1] * (period - 1) + dx[i]) / period
        df['adx_14'] = adx

        

        # 6. Volume Surge Logic (Safe)
        log_steps.append("[~] Step 8: Calculating Relative Volume (Safe)...")
        if 'tick_volume' in df.columns:
            df['Volume_MA'] = df['tick_volume'].rolling(window=10).mean()
            # Ratio indicating if current volume is elevated relative to average
            df['vol_surge'] = np.divide(df['tick_volume'], df['Volume_MA'], 
                                        out=np.ones_like(df['tick_volume']), where=df['Volume_MA'] != 0)
            
        # 7. ATR (Wilder's Smoothing)
        # Re-calculating ATR using exact MT5 smoothing for better AI precision
        atr = np.zeros(len(df))
        atr[period] = tr[1:period+1].mean()
        for i in range(period + 1, len(df)):
            atr[i] = (atr[i-1] * (period - 1) + tr.iloc[i]) / period
        df['ATR'] = atr

        return df

    def check_golden_cross(self, df):
        if len(df) < 2 or 'SMA_200' not in df.columns or df['SMA_200'].isnull().iloc[-1]: return False
        return df['SMA_50'].iloc[-2] <= df['SMA_200'].iloc[-2] and df['SMA_50'].iloc[-1] > df['SMA_200'].iloc[-1]

    def process_and_save(self, symbol, timeframe, row_count):
        log_steps = []
        tf_folder = self.market_data_path / symbol / timeframe
        csv_files = list(tf_folder.glob("*.csv"))
        if not csv_files: return None, False, "Missing", ["[!] No CSV found."]
        latest_file = max(csv_files, key=os.path.getmtime)
        
        try:
            log_steps.append(f"[>] Step 1: Reading {latest_file.name}")
            df = pd.read_csv(latest_file)
            cols_lower = [c.strip().lower() for c in df.columns]
            # Check for one of the new features to decide if reprocessing is needed
            if 'adx_14' in cols_lower and len(set(cols_lower)) == len(df.columns):
                log_steps.append(f"[i] Advanced indicators verified. Skipping.")
                df.columns = [c.strip() for c in df.columns]
                return df.tail(row_count), self.check_golden_cross(df), "Analyzed", log_steps
            
            df_cleaned = self._standardize_and_clean(df)
            df_final = self.calculate_indicators(df_cleaned, log_steps)
            log_steps.append(f"[+] Step 9: Saving enriched CSV.")
            df_final.to_csv(latest_file, index=False)
            return df_final.tail(row_count), self.check_golden_cross(df_final), "Modified", log_steps
        except Exception as e:
            return None, False, "Error", [f"[!] Error: {e}"]
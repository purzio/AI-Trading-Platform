import pandas as pd
import numpy as np
import os
from pathlib import Path

class CSVProcessor:
    def __init__(self, market_data_path):
        self.market_data_path = market_data_path

    def _standardize_and_clean(self, df):
        """Cleans headers and ensures no duplicates before adding new indicators."""
        df.columns = [col.strip() for col in df.columns]
        # Avoid duplicate column names if the script runs multiple times
        df = df.loc[:, ~df.columns.duplicated()]
        return df

    def calculate_kama(self, series, n=10, pow1=2, pow2=30):
        """
        Calculates Kaufman's Adaptive Moving Average.
        n = Efficiency Ratio period (Standard is 10)
        pow1 = Fastest EMA constant (Standard is 2)
        pow2 = Slowest EMA constant (Standard is 30)
        """
        close = series.values
        # 1. Calculate Efficiency Ratio (ER)
        change = np.abs(series.diff(n).values)
        volatility = series.diff().abs().rolling(n).sum().values
        er = np.divide(change, volatility, out=np.zeros_like(change), where=volatility != 0)
        
        # 2. Calculate Smoothing Constant (SC)
        fastest = 2 / (pow1 + 1)
        slowest = 2 / (pow2 + 1)
        sc = (er * (fastest - slowest) + slowest) ** 2
        
        # 3. Calculate KAMA
        kama = np.zeros_like(close)
        # Seed with the first available price
        kama[n] = close[n]
        
        for i in range(n + 1, len(series)):
            kama[i] = kama[i-1] + sc[i] * (close[i] - kama[i-1])
            
        return pd.Series(kama, index=series.index)

    def calculate_indicators(self, df, log_steps):
        """Calculates indicators and adds the requested KAMA column."""
        df = df.copy()
        
        # --- YOUR EXISTING INDICATORS ---
        log_steps.append("[~] Step 3: Calculating standard indicators...")
        df['SMA_20'] = df['Close'].rolling(window=20).mean()
        df['SMA_50'] = df['Close'].rolling(window=50).mean()
        df['SMA_200'] = df['Close'].rolling(window=200).mean()
        df['EMA_20'] = df['Close'].ewm(span=20, adjust=False).mean()
        df['EMA_50'] = df['Close'].ewm(span=50, adjust=False).mean()
        df['EMA_200'] = df['Close'].ewm(span=200, adjust=False).mean()

        # --- NEW KAMA COLUMN ---
        log_steps.append("[+] Step 4: Adding Kaufman Adaptive Moving Average (KAMA)...")
        # Note: We use 10 for the ER period, which is the standard MT5 setting
        df['KAMA'] = self.calculate_kama(df['Close'], n=10)

        # Bollinger, RSI, ATR (Keep your existing code here)
        std = df['Close'].rolling(window=20).std()
        df['Bollinger_Up'] = df['SMA_20'] + (std * 2)
        df['Bollinger_Down'] = df['SMA_20'] - (std * 2)
        
        delta = df['Close'].diff()
        gain = (delta.where(delta > 0, 0)).rolling(window=14).mean()
        loss = (-delta.where(delta < 0, 0)).rolling(window=14).mean()
        df['RSI'] = 100 - (100 / (1 + (gain / loss)))
        
        hl, hc, lc = df['High']-df['Low'], np.abs(df['High']-df['Close'].shift()), np.abs(df['Low']-df['Close'].shift())
        df['ATR'] = pd.concat([hl, hc, lc], axis=1).max(axis=1).rolling(window=14).mean()
        
        return df

    def process_and_save(self, symbol, timeframe, row_count):
        log_steps = []
        tf_folder = self.market_data_path / symbol / timeframe
        csv_files = list(tf_folder.glob("*.csv"))
        if not csv_files: return None, False, "Missing", ["[!] No CSV found."]

        latest_file = max(csv_files, key=os.path.getmtime)
        
        try:
            log_steps.append(f"[>] Step 1: Opening {latest_file.name}")
            df = pd.read_csv(latest_file)
            
            # Clean and Recalculate including the new KAMA column
            df_cleaned = self._standardize_and_clean(df)
            df_final = self.calculate_indicators(df_cleaned, log_steps)
            
            log_steps.append(f"[+] Step 5: Saving CSV with KAMA column.")
            df_final.to_csv(latest_file, index=False)
            
            return df_final.tail(row_count), False, "Modified", log_steps

        except Exception as e:
            return None, False, "Error", [f"[!] Error: {e}"]
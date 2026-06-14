import os
import pandas as pd
import MetaTrader5 as mt5
from datetime import datetime

class MT5Client:
    """
    MT5Client: The engine that powers MT5 connections, config reading, 
    logging, and structured data storage.
    """
    def __init__(self, symbol=None):
        # The current active symbol (e.g., 'BTCUSD.a')
        self.symbol = symbol
        # Connection state tracker
        self.connected = False
        
        # --- PATH CALCULATION ---
        # Gets the absolute path of the directory where main.py and mt5_client.py live
        current_dir = os.path.dirname(os.path.abspath(__file__))
        
        # Moves one level up for Config and Market Data
        self.project_root = os.path.dirname(current_dir)
        
        # Defining standard project subfolders
        self.config_folder = os.path.join(self.project_root, "Data", "Config")
        self.base_data_folder = os.path.join(self.project_root, "Data", "Market Data")
        
        # NEW LOG LOCATION: Saved in a "Logs" folder inside the scripts directory
        self.log_folder = os.path.join(current_dir, "Logs")
        
        # Automatically create the Logs folder if it's missing
        os.makedirs(self.log_folder, exist_ok=True)
        
        # Create a log filename based on today's date (Year_Month_Day)
        # Using mode "a" in log_event ensures information is added to this daily file
        self.log_file = os.path.join(self.log_folder, f"log_{datetime.now().strftime('%Y_%m_%d')}.txt")

        # --- DICTIONARY MAPPING ---
        # Full MT5 timeframe map — covers every period supported by MetaTrader 5.
        # NOTE: H5 is NOT a valid MT5 timeframe; use H4 or H6 instead.
        self.timeframe_map = {
            # Minutes
            "M1":  mt5.TIMEFRAME_M1,
            "M2":  mt5.TIMEFRAME_M2,
            "M3":  mt5.TIMEFRAME_M3,
            "M4":  mt5.TIMEFRAME_M4,
            "M5":  mt5.TIMEFRAME_M5,
            "M6":  mt5.TIMEFRAME_M6,
            "M10": mt5.TIMEFRAME_M10,
            "M12": mt5.TIMEFRAME_M12,
            "M15": mt5.TIMEFRAME_M15,
            "M20": mt5.TIMEFRAME_M20,
            "M30": mt5.TIMEFRAME_M30,
            # Hours
            "H1":  mt5.TIMEFRAME_H1,
            "H2":  mt5.TIMEFRAME_H2,
            "H3":  mt5.TIMEFRAME_H3,
            "H4":  mt5.TIMEFRAME_H4,
            "H6":  mt5.TIMEFRAME_H6,
            "H8":  mt5.TIMEFRAME_H8,
            "H12": mt5.TIMEFRAME_H12,
            # Daily / Weekly / Monthly
            "D1":  mt5.TIMEFRAME_D1,
            "W1":  mt5.TIMEFRAME_W1,
            "MN":  mt5.TIMEFRAME_MN1,
            "MN1": mt5.TIMEFRAME_MN1,   # alternative alias
        }

    
    def log_event(self, message):
        """
        Records an event in two places:
        1. The VS Code terminal.
        2. A .txt file (appends to the daily file).
        """
        timestamp = datetime.now().strftime("%H:%M:%S")
        formatted_message = f"[{timestamp}] {message}"
        print(formatted_message)
        # "a" mode adds to the end of the file rather than overwriting it
        with open(self.log_file, "a", encoding="utf-8") as f:
            f.write(formatted_message + "\n")

    # ... [Rest of the methods remain unchanged] ...

    def should_download(self, symbol, tf_string):
        """
        Logic Gatekeeper — one download per candle period per symbol.

        Supported periods and their freshness rules:
        ┌────────┬───────────────────────────────────────────────────┐
        │ MN/MN1 │ Once per calendar month                           │
        │ W1     │ Once per ISO calendar week                        │
        │ D1     │ Once per calendar day                             │
        │ H12    │ Once per 12-hour block (00-12, 12-24)            │
        │ H8     │ Once per 8-hour block  (00-08, 08-16, 16-24)    │
        │ H6     │ Once per 6-hour block  (00-06, 06-12, …)        │
        │ H4     │ Once per 4-hour block  (00-04, 04-08, …)        │
        │ H3     │ Once per 3-hour block                            │
        │ H2     │ Once per 2-hour block                            │
        │ H1     │ Once per hour                                     │
        │ M30    │ Once per 30-minute block                          │
        │ M20    │ Once per 20-minute block                          │
        │ M15    │ Once per 15-minute block                          │
        │ M12    │ Once per 12-minute block                          │
        │ M10    │ Once per 10-minute block                          │
        │ M6     │ Once per 6-minute block                           │
        │ M5     │ Once per 5-minute block                           │
        │ M4     │ Once per 4-minute block                           │
        │ M3     │ Once per 3-minute block                           │
        │ M2     │ Once per 2-minute block                           │
        │ M1     │ Once per 1-minute block                           │
        └────────┴───────────────────────────────────────────────────┘
        Returns True  → download is needed.
        Returns False → a file for the current period already exists (SKIP).
        """
        tf_folder = os.path.join(self.base_data_folder, symbol, tf_string)

        if not os.path.exists(tf_folder):
            return True

        now = datetime.now()
        files = os.listdir(tf_folder)

        if not files:
            return True

        for file in files:
            # Standard filename: Symbol_TF_YYYYMMDD_HHMMSS.csv
            parts = file.replace(".csv", "").split("_")
            if len(parts) < 4:
                continue

            file_date = parts[-2]   # e.g. "20260317"
            file_time = parts[-1]   # e.g. "053442"

            f_year  = int(file_date[:4])
            f_month = int(file_date[4:6])
            f_day   = int(file_date[6:8])
            f_h     = int(file_time[:2])
            f_m     = int(file_time[2:4])

            today = now.strftime("%Y%m%d")
            same_day = file_date == today

            # Helper: same N-hour block
            def same_hour_block(n):
                return same_day and (f_h // n == now.hour // n)

            # Helper: same N-minute block within the same hour
            def same_minute_block(n):
                return same_day and f_h == now.hour and (f_m // n == now.minute // n)

            # ── Monthly ──────────────────────────────────────────────
            if tf_string in ("MN", "MN1"):
                if f_year == now.year and f_month == now.month:
                    return False

            # ── Weekly ───────────────────────────────────────────────
            elif tf_string == "W1":
                file_dt = datetime(f_year, f_month, f_day)
                if file_dt.isocalendar()[1] == now.isocalendar()[1] and f_year == now.year:
                    return False

            # ── Daily ────────────────────────────────────────────────
            elif tf_string == "D1":
                if same_day:
                    return False

            # ── Multi-Hour blocks ────────────────────────────────────
            elif tf_string == "H12":
                if same_hour_block(12): return False
            elif tf_string == "H8":
                if same_hour_block(8):  return False
            elif tf_string == "H6":
                if same_hour_block(6):  return False
            elif tf_string == "H4":
                if same_hour_block(4):  return False
            elif tf_string == "H3":
                if same_hour_block(3):  return False
            elif tf_string == "H2":
                if same_hour_block(2):  return False
            elif tf_string == "H1":
                if same_day and f_h == now.hour: return False

            # ── Sub-Hour blocks ──────────────────────────────────────
            elif tf_string == "M30":
                if same_minute_block(30): return False
            elif tf_string == "M20":
                if same_minute_block(20): return False
            elif tf_string == "M15":
                if same_minute_block(15): return False
            elif tf_string == "M12":
                if same_minute_block(12): return False
            elif tf_string == "M10":
                if same_minute_block(10): return False
            elif tf_string == "M6":
                if same_minute_block(6):  return False
            elif tf_string == "M5":
                if same_minute_block(5):  return False
            elif tf_string == "M4":
                if same_minute_block(4):  return False
            elif tf_string == "M3":
                if same_minute_block(3):  return False
            elif tf_string == "M2":
                if same_minute_block(2):  return False
            elif tf_string == "M1":
                if same_day and f_h == now.hour and f_m == now.minute:
                    return False

        # No file found for the current period → download needed
        return True

    def get_config_symbols(self):
        file_path = os.path.join(self.config_folder, "Symbols.txt")
        with open(file_path, 'r') as f:
            return [line.strip() for line in f.readlines() if line.strip()]

    def get_config_timeframe_count(self):
        file_path = os.path.join(self.config_folder, "TimeFrameCount.txt")
        with open(file_path, 'r') as f:
            return int(f.read().strip())

    def get_config_timeframes(self):
        file_path = os.path.join(self.config_folder, "Timeframe.txt")
        try:
            with open(file_path, 'r') as f:
                content = f.read().replace(',', '\n')
                tf_list = [tf.strip().upper() for tf in content.split('\n') if tf.strip()]
            return tf_list
        except Exception as e:
            self.log_event(f"❌ Error reading Timeframe.txt: {e}")
            return ["H1"]

    def get_market_status_config(self):
        """
        Read Data/Config/MarketStatus.txt:
            skip_closed_markets = true|false
            max_stale_minutes   = int
        Missing file or bad values -> feature disabled (old behavior).
        """
        cfg = {"skip_closed_markets": False, "max_stale_minutes": 10}
        path = os.path.join(self.config_folder, "MarketStatus.txt")
        try:
            with open(path, "r", encoding="utf-8") as f:
                for line in f:
                    line = line.strip()
                    if not line or line.startswith("#") or "=" not in line:
                        continue
                    k, v = line.split("=", 1)
                    k, v = k.strip().lower(), v.strip().lower()
                    if k == "skip_closed_markets":
                        cfg["skip_closed_markets"] = v in ("true", "1", "yes", "on")
                    elif k == "max_stale_minutes":
                        try:
                            n = int(v)
                            if n > 0:
                                cfg["max_stale_minutes"] = n
                        except ValueError:
                            pass
        except (FileNotFoundError, OSError):
            pass
        return cfg

    def get_market_open_map(self, symbols, max_stale_minutes=10):
        """
        Detect which symbols' markets are currently open.

        Method: collect each symbol's last tick time and compare it against
        the FRESHEST tick across all symbols. Tick times are broker-server
        epochs, so comparing them to each other (instead of the local clock)
        sidesteps server-timezone offsets entirely. A symbol whose last tick
        lags the freshest one by more than `max_stale_minutes` is considered
        CLOSED (e.g. index CFDs overnight while forex/crypto keep ticking).

        Weekend edge case: when EVERYTHING is stale, all symbols lag the
        reference equally and are reported open - the time gate (Step 1)
        is the right tool for weekends, not this check.

        Returns {symbol: True|False}. Symbols with no tick at all -> False.
        """
        ticks = {}
        for s in symbols:
            t = mt5.symbol_info_tick(s)
            if t is not None and getattr(t, "time", 0):
                ticks[s] = int(t.time)

        if not ticks:
            # MT5 returned nothing usable - fail open so the existing
            # per-symbol error handling takes over.
            return {s: True for s in symbols}

        ref = max(ticks.values())
        max_lag = max_stale_minutes * 60
        return {
            s: (s in ticks) and (ref - ticks[s]) <= max_lag
            for s in symbols
        }

    def get_config_retention_limit(self):
        """
        Read Data/Config/RetentionLimit.txt -> int.
        Returns 0 (no retention, keep all files) when the file is missing,
        empty, non-numeric, or set to a non-positive value.
        """
        file_path = os.path.join(self.config_folder, "RetentionLimit.txt")
        try:
            with open(file_path, 'r') as f:
                value = int(f.read().strip())
            return value if value > 0 else 0
        except (FileNotFoundError, ValueError):
            return 0

    def _enforce_retention(self, tf_folder, limit):
        """
        Keep only the `limit` most recent .csv files inside `tf_folder`.
        Filenames embed a sortable YYYYMMDD_HHMMSS timestamp, so an alphabetic
        sort is also chronological. Deletes oldest files beyond the limit.
        """
        if limit <= 0:
            return
        try:
            csv_files = [f for f in os.listdir(tf_folder) if f.lower().endswith(".csv")]
        except OSError:
            return
        if len(csv_files) <= limit:
            return
        csv_files.sort()  # oldest first
        to_delete = csv_files[:-limit]
        for name in to_delete:
            full = os.path.join(tf_folder, name)
            try:
                os.remove(full)
                self.log_event(f"🗑️  Retention: removed old file {name}")
            except OSError as e:
                self.log_event(f"⚠️ Retention: could not remove {name}: {e}")

    def connect(self):
        if mt5.initialize():
            self.connected = True
            return True
        return False

    def set_symbol(self, symbol):
        self.symbol = symbol

    def get_market_data(self):
        if not self.connected: return None
        tick = mt5.symbol_info_tick(self.symbol)
        if tick is None: return None
        return {'tick': tick}

    def get_historical_data(self, tf_string, count=100):
        if not self.connected: return None

        tf_folder = os.path.join(self.base_data_folder, self.symbol, tf_string)
        retention_limit = self.get_config_retention_limit()

        # Retention runs every cycle, not only when a new CSV is saved.
        # Otherwise long timeframes (H4, D1, W1, MN) only get pruned when
        # their candle rolls over - so reducing the limit would never take
        # effect until the next period boundary.
        self._enforce_retention(tf_folder, retention_limit)

        if not self.should_download(self.symbol, tf_string):
            return "SKIPPED"
        mt5_tf = self.timeframe_map.get(tf_string)
        if mt5_tf is None:
            # Provide a helpful hint for the most common mistake (H5 is not an MT5 period)
            valid = ", ".join(sorted(self.timeframe_map.keys()))
            self.log_event(
                f"❌ '{tf_string}' is not a valid MT5 timeframe. "
                f"Valid options are: {valid}. "
                f"Check Data/Config/Timeframe.txt and replace '{tf_string}' "
                f"with one of the values above (e.g. H4 or H6 instead of H5)."
            )
            return None
        rates = mt5.copy_rates_from_pos(self.symbol, mt5_tf, 0, count)
        if rates is None or len(rates) == 0:
            self.log_event(f"❌ No data for {self.symbol} on {tf_string}")
            return None
        os.makedirs(tf_folder, exist_ok=True)
        df = pd.DataFrame(rates)
        df['time'] = pd.to_datetime(df['time'], unit='s')
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        filename = f"{self.symbol}_{tf_string}_{timestamp}.csv"
        file_path = os.path.join(tf_folder, filename)
        try:
            df.to_csv(file_path, index=False)
            self.log_event(f"📂 Saved {tf_string} data for {self.symbol}")
            # Prune again after writing, so the new file counts toward the limit.
            self._enforce_retention(tf_folder, retention_limit)
            return file_path
        except Exception as e:
            self.log_event(f"❌ Save failed: {e}")
            return None

    def disconnect(self):
        mt5.shutdown()
        self.connected = False
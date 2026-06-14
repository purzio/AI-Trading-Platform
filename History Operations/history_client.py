# ─────────────────────────────────────────────
#  History Operations / history_client.py
#  Downloads the account's trade history (deals + orders) from MT5 and
#  maintains consolidated CSVs in Data/History Operations/.
#
#  Consolidation model:
#    - One rolling CSV per record type (deals_history.csv, orders_history.csv).
#    - Each run fetches a window from (last known record - overlap) to now,
#      merges into the existing CSV and dedupes on ticket - so the files
#      only ever grow with NEW operations, never duplicate.
#    - First run backfills `lookback_days` of history.
# ─────────────────────────────────────────────

import os
from datetime import datetime, timedelta

import pandas as pd
import MetaTrader5 as mt5


# Re-fetch overlap: history records can be amended shortly after creation
# (e.g. commission/swap posted late), so each incremental fetch starts a
# little before the newest record we already have.
OVERLAP_DAYS = 7


class HistoryClient:
    def __init__(self):
        self.connected = False

        current_dir = os.path.dirname(os.path.abspath(__file__))
        self.project_root = os.path.dirname(current_dir)
        self.config_folder = os.path.join(self.project_root, "Data", "Config")
        self.output_folder = os.path.join(self.project_root, "Data", "History Operations")
        self.log_folder = os.path.join(current_dir, "Logs")

        os.makedirs(self.output_folder, exist_ok=True)
        os.makedirs(self.log_folder, exist_ok=True)

        self.log_file = os.path.join(
            self.log_folder, f"log_{datetime.now().strftime('%Y_%m_%d')}.txt")

    def log_event(self, message):
        timestamp = datetime.now().strftime("%H:%M:%S")
        formatted = f"[{timestamp}] {message}"
        print(formatted)
        with open(self.log_file, "a", encoding="utf-8") as f:
            f.write(formatted + "\n")

    # ── Config ────────────────────────────────────────────────
    def get_config(self):
        """
        Read Data/Config/HistoryOperations.txt:
            lookback_days   = 30     (initial backfill window)
            refresh_minutes = 15     (skip run if files newer than this; 0 = always)
            download_deals  = true
            download_orders = true
        Missing file / bad values -> defaults.
        """
        cfg = {
            "lookback_days": 30,
            "refresh_minutes": 15,
            "download_deals": True,
            "download_orders": True,
        }
        path = os.path.join(self.config_folder, "HistoryOperations.txt")
        try:
            with open(path, "r", encoding="utf-8") as f:
                for line in f:
                    line = line.strip()
                    if not line or line.startswith("#") or "=" not in line:
                        continue
                    k, v = line.split("=", 1)
                    k, v = k.strip().lower(), v.strip().lower()
                    if k in ("lookback_days", "refresh_minutes"):
                        try:
                            n = int(v)
                            if n >= 0:
                                cfg[k] = n
                        except ValueError:
                            pass
                    elif k in ("download_deals", "download_orders"):
                        cfg[k] = v in ("true", "1", "yes", "on")
        except (FileNotFoundError, OSError):
            pass
        return cfg

    # ── Connection ────────────────────────────────────────────
    def connect(self):
        if mt5.initialize():
            self.connected = True
            return True
        self.log_event(f"❌ MT5 initialize() failed: {mt5.last_error()}")
        return False

    def disconnect(self):
        mt5.shutdown()
        self.connected = False

    # ── Freshness ─────────────────────────────────────────────
    def is_fresh(self, refresh_minutes):
        """True if the deals CSV was updated within the refresh window."""
        if refresh_minutes <= 0:
            return False
        path = os.path.join(self.output_folder, "deals_history.csv")
        try:
            age_min = (datetime.now().timestamp() - os.path.getmtime(path)) / 60.0
            return age_min < refresh_minutes
        except OSError:
            return False

    # ── Fetch + consolidate ───────────────────────────────────
    def _fetch_window_start(self, csv_path, lookback_days, time_col):
        """Where to start fetching: just before the newest stored record,
        or `lookback_days` ago on first run."""
        try:
            existing = pd.read_csv(csv_path)
            if time_col in existing.columns and len(existing):
                newest = pd.to_datetime(existing[time_col]).max()
                return newest.to_pydatetime() - timedelta(days=OVERLAP_DAYS)
        except (FileNotFoundError, ValueError, OSError, pd.errors.EmptyDataError):
            pass
        return datetime.now() - timedelta(days=lookback_days)

    @staticmethod
    def _records_to_df(records, time_fields):
        """MT5 namedtuples -> DataFrame with epoch fields converted."""
        df = pd.DataFrame([r._asdict() for r in records])
        for col in time_fields:
            if col in df.columns:
                df[col] = pd.to_datetime(df[col], unit="s")
        # _msc fields are epoch milliseconds - drop them, the second-level
        # columns above carry the readable timestamps.
        df = df.drop(columns=[c for c in df.columns if c.endswith("_msc")],
                     errors="ignore")
        return df

    def _merge_and_save(self, csv_path, new_df, key_col, sort_col):
        """Merge new records into the consolidated CSV, dedupe on ticket."""
        try:
            existing = pd.read_csv(csv_path)
            for col in existing.columns:
                if col.startswith("time"):
                    existing[col] = pd.to_datetime(existing[col], errors="coerce")
            combined = pd.concat([existing, new_df], ignore_index=True)
        except (FileNotFoundError, OSError, pd.errors.EmptyDataError):
            combined = new_df

        before = len(combined)
        combined = combined.drop_duplicates(subset=[key_col], keep="last")
        combined = combined.sort_values(sort_col).reset_index(drop=True)

        tmp = csv_path + ".tmp"
        combined.to_csv(tmp, index=False)
        os.replace(tmp, csv_path)
        return len(combined), before - len(combined)

    def download_deals(self, lookback_days):
        """Deals = executed fills incl. P/L, commission, swap, magic."""
        csv_path = os.path.join(self.output_folder, "deals_history.csv")
        date_from = self._fetch_window_start(csv_path, lookback_days, "time")
        date_to = datetime.now() + timedelta(days=1)

        deals = mt5.history_deals_get(date_from, date_to)
        if deals is None:
            self.log_event(f"❌ history_deals_get failed: {mt5.last_error()}")
            return None
        if len(deals) == 0:
            self.log_event(f"ℹ️ No deals in window {date_from:%Y-%m-%d} → now.")
            return 0

        new_df = self._records_to_df(deals, ["time"])
        total, _ = self._merge_and_save(csv_path, new_df, "ticket", "time")
        self.log_event(
            f"📥 Deals: fetched {len(deals)} from {date_from:%Y-%m-%d}, "
            f"consolidated file now holds {total} records."
        )
        return len(deals)

    def download_orders(self, lookback_days):
        """Orders = full order lifecycle (placed/filled/cancelled)."""
        csv_path = os.path.join(self.output_folder, "orders_history.csv")
        date_from = self._fetch_window_start(csv_path, lookback_days, "time_setup")
        date_to = datetime.now() + timedelta(days=1)

        orders = mt5.history_orders_get(date_from, date_to)
        if orders is None:
            self.log_event(f"❌ history_orders_get failed: {mt5.last_error()}")
            return None
        if len(orders) == 0:
            self.log_event(f"ℹ️ No orders in window {date_from:%Y-%m-%d} → now.")
            return 0

        new_df = self._records_to_df(
            orders, ["time_setup", "time_done", "time_expiration"])
        total, _ = self._merge_and_save(csv_path, new_df, "ticket", "time_setup")
        self.log_event(
            f"📥 Orders: fetched {len(orders)} from {date_from:%Y-%m-%d}, "
            f"consolidated file now holds {total} records."
        )
        return len(orders)

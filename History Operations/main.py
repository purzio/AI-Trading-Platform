# ─────────────────────────────────────────────
#  History Operations / main.py
#  Pipeline step: download the MT5 account's trade history (deals + orders)
#  and maintain consolidated CSVs under Data/History Operations/.
#
#  Output files (merged + deduped on ticket every run):
#      Data/History Operations/deals_history.csv
#      Data/History Operations/orders_history.csv
#
#  Config: Data/Config/HistoryOperations.txt
#  Exit code: always 0 - history download is observational and must never
#  abort the pipeline cycle. Failures are logged.
# ─────────────────────────────────────────────

import sys
import time
from datetime import datetime
from pathlib import Path

_HERE = Path(__file__).resolve().parent
if str(_HERE) not in sys.path:
    sys.path.insert(0, str(_HERE))

from history_client import HistoryClient   # noqa: E402


def main() -> int:
    client = HistoryClient()
    start = time.time()

    print("\n" + "=" * 50)
    client.log_event("🗂️ HISTORY OPERATIONS - MT5 trade history sync")
    print("=" * 50)

    cfg = client.get_config()
    client.log_event(
        f"📋 Config: lookback={cfg['lookback_days']}d  "
        f"refresh={cfg['refresh_minutes']}min  "
        f"deals={cfg['download_deals']}  orders={cfg['download_orders']}"
    )

    # Freshness gate - don't hammer MT5 every cycle when nothing changed.
    if client.is_fresh(cfg["refresh_minutes"]):
        client.log_event(
            f"⏭️ History synced less than {cfg['refresh_minutes']} min ago. Skipping."
        )
        return 0

    if not cfg["download_deals"] and not cfg["download_orders"]:
        client.log_event("ℹ️ Both deals and orders disabled in config. Nothing to do.")
        return 0

    if not client.connect():
        client.log_event("⚠️ MT5 unreachable - will retry next cycle.")
        return 0

    deals_count = orders_count = None
    try:
        if cfg["download_deals"]:
            deals_count = client.download_deals(cfg["lookback_days"])
        if cfg["download_orders"]:
            orders_count = client.download_orders(cfg["lookback_days"])
    except Exception as e:
        client.log_event(f"🔥 Unexpected failure: {e}")
    finally:
        client.disconnect()

    elapsed = time.time() - start
    print("\n" + "=" * 50)
    client.log_event("📊 HISTORY SYNC REPORT")
    client.log_event(
        f"   Deals fetched:  {deals_count if deals_count is not None else 'failed/disabled'}"
    )
    client.log_event(
        f"   Orders fetched: {orders_count if orders_count is not None else 'failed/disabled'}"
    )
    client.log_event(f"   ⏱️ Time: {elapsed:.1f}s")
    print("=" * 50 + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())

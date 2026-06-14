import sys
import traceback
import MetaTrader5 as mt5
from OperationsCheck import AdvancedPositionManager
from DataSyncManager import DataSyncManager  # <-- Import the new manager


def _emit(manager, level, header, tb=None):
    """
    Log a message + optional traceback through the manager's logger when
    available; otherwise fall back to stderr so the orchestrator still
    captures it. Guarantees no traceback is silently swallowed.
    """
    msg = header if tb is None else f"{header}\n{tb}"
    if manager is not None and hasattr(manager, "logger"):
        getattr(manager.logger, level)(msg)
    else:
        # Logger not yet initialised — write directly to stderr so the
        # orchestrator's subprocess capture surfaces it.
        print(msg, file=sys.stderr, flush=True)


def main():
    manager = None

    try:
        if not mt5.initialize():
            print("MT5 Initialization Failed", flush=True)
            return

        # 1. Initialize the Position Manager (may fail before logger exists)
        manager = AdvancedPositionManager()

        # 2. Run the main operational checks and file generation
        manager.execute_check()

    except Exception:
        # Capture traceback regardless of where we crashed
        _emit(manager, "error", "Fatal Execution Error:", traceback.format_exc())

    finally:
        # 3. Synchronize Files at the END of the script — wrap separately so
        #    a sync failure is also captured with its traceback.
        try:
            sync_manager = DataSyncManager()
            sync_manager.sync_today_folder()
        except Exception:
            _emit(manager, "error", "Sync error:", traceback.format_exc())

        try:
            mt5.shutdown()
        except Exception:
            _emit(manager, "error", "MT5 shutdown error:", traceback.format_exc())

        if manager is not None and hasattr(manager, "logger"):
            manager.logger.info("STEP: MT5 session closed. Sync check completed.")


if __name__ == "__main__":
    main()

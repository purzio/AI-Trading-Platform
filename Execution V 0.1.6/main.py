import sys
import os
import glob
import time
import logging
import shutil
from datetime import datetime
import MetaTrader5 as mt5
from TradeExecutor import TradeExecutor
from FileArchiver import FileArchiver
from DailyLimitChecker import DailyLimitChecker          # ← NEW

# ══════════════════════════════════════════════════════════════════════════════
# --- CONFIG ---
# ══════════════════════════════════════════════════════════════════════════════

# Maximum number of execution attempts before a signal file is abandoned.
MAX_RETRIES = 5

# ── Strategy filter ───────────────────────────────────────────────────────────
# List the magic numbers this execution script is allowed to trade.
# The synthesis engine may produce signals for all four strategies, but only
# signals whose magic number appears in this list will be executed.
#
# Available magic numbers:
#   100 — Trend Follower
#   200 — Mean Reversion
#   300 — Breakout Hunter
#   400 — SuperTrend
#   500 - FillGap
#   600 - AI SuperTrend (magic-400 entries confirmed by the AI analyses)
#
# Examples:
#   STRATEGY_SELECTION = [100, 200, 300, 400]   ← run all strategies
#   STRATEGY_SELECTION = [100, 400]              ← trend-following only
#   STRATEGY_SELECTION = [200]                   ← mean reversion only
#
# 400 paused 2026-06-13: attribution showed PF 0.70 over 107 trades (-493).
# Being diagnosed in the backtester. Re-add 400 here to re-enable live.
STRATEGY_SELECTION = [100, 200, 300, 500, 600]

# ── Per-magic exposure control ────────────────────────────────────────────────
# When True  — a new signal for a symbol is executed even when that symbol
#              already has an open trade, provided the incoming magic number is
#              not already active on that symbol.
#              Example: symbol EURUSD has an open Trend Follower (100) trade.
#              A new SuperTrend (400) signal for EURUSD will still be placed
#              because magic 400 is not yet active on EURUSD.
#
# When False — the original behaviour is preserved: any open position on the
#              symbol blocks all further entries regardless of magic number.
#
ALLOW_SAME_SYMBOL_DIFFERENT_MAGIC = True

# ── Maximum concurrent positions per symbol per magic number ──────────────────
# Prevents the same strategy from stacking multiple trades on one symbol.
# Set to 1 to allow only one open trade per strategy per symbol (recommended).
MAX_TRADES_PER_MAGIC = 1

# ── Folder paths ──────────────────────────────────────────────────────────────
current_dir                  = os.path.dirname(os.path.abspath(__file__))
project_root                 = os.path.dirname(current_dir)
CONFIG_DIR                   = os.path.join(project_root, "Data", "Config")
OPERATIONS_BASE_DIR          = os.path.join(project_root, "Data", "Operations")
OPERATIONS_DONE_BASE_DIR     = os.path.join(project_root, "Data", "OperationsDone")
OPERATIONS_OLD_BASE_DIR      = os.path.join(project_root, "Data", "OperationsOld")
OPERATIONS_TARGET_BASE_DIR   = os.path.join(project_root, "Data", "OperationTarget")

# ══════════════════════════════════════════════════════════════════════════════
# --- LOGGING ---
# ══════════════════════════════════════════════════════════════════════════════

os.makedirs(os.path.join(current_dir, "Logs"), exist_ok=True)
log_file = os.path.join(current_dir, "Logs", f"log_{time.strftime('%Y_%m_%d')}.txt")
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[
        logging.FileHandler(log_file, encoding="utf-8"),
        logging.StreamHandler(sys.stdout),
    ],
)
logger = logging.getLogger("AI_Trading_Agent")

# ══════════════════════════════════════════════════════════════════════════════
# --- UTILITIES ---
# ══════════════════════════════════════════════════════════════════════════════

def get_list_from_config(file_path):
    """Read a plain-text config file and return non-empty stripped lines."""
    try:
        with open(file_path, "r", encoding="utf-8") as f:
            return [line.strip() for line in f if line.strip()]
    except Exception as e:
        logger.warning(f"⚠️  Could not read config file {file_path}: {e}")
        return []


def get_risk_config():
    """
    Read Data/Config/Risk.txt and return a normalized dict:
        {"mode": "percent" | "money" | "min", "value": float, "max_lot": float}

    Behaviour on errors / missing file:
        Returns {"mode": "min", "value": 0.0, "max_lot": 0.0} so the executor
        falls back to broker minimum lot — same as the pre-risk version.
    """
    fallback = {"mode": "min", "value": 0.0, "max_lot": 0.0}
    path = os.path.join(CONFIG_DIR, "Risk.txt")
    if not os.path.exists(path):
        logger.info(f"  Risk.txt not found — using broker minimum lot.")
        return fallback
    try:
        cfg = {}
        with open(path, "r", encoding="utf-8") as f:
            for raw in f:
                line = raw.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                k, v = line.split("=", 1)
                cfg[k.strip().lower()] = v.strip()
        mode = (cfg.get("mode") or "min").lower()
        if mode not in ("percent", "money", "min"):
            logger.warning(f"⚠️  Risk.txt has unknown mode '{mode}' — using min.")
            mode = "min"
        return {
            "mode":    mode,
            "value":   float(cfg.get("value", 0) or 0),
            "max_lot": float(cfg.get("max_lot", 0) or 0),
        }
    except Exception as e:
        logger.warning(f"⚠️  Could not parse Risk.txt ({e}) — using broker minimum lot.")
        return fallback


def get_retry_count(f_path):
    retry_file = f_path + ".retry"
    if os.path.exists(retry_file):
        try:
            with open(retry_file, "r") as f:
                return int(f.read().strip())
        except Exception:
            return 0
    return 0


def increment_retry_count(f_path):
    retry_file = f_path + ".retry"
    count = get_retry_count(f_path) + 1
    with open(retry_file, "w") as f:
        f.write(str(count))
    return count


def clear_retry_data(f_path):
    retry_file = f_path + ".retry"
    if os.path.exists(retry_file):
        os.remove(retry_file)


def get_shortest_timeframe(file_path):
    """Return the shortest timeframe string found in Timeframe.txt."""
    tf_values = {"M15": 15, "M30": 30, "H1": 60, "H4": 240, "D1": 1440}
    lines = get_list_from_config(file_path)
    found = [tf for line in lines for tf in tf_values if tf in line]
    return min(found, key=lambda x: tf_values[x]) if found else "M15"


def is_file_fresh(f_path, timeframe):
    """Return True if the operation file was written in the current timeframe block."""
    now   = datetime.now()
    mtime = datetime.fromtimestamp(os.path.getmtime(f_path))

    if   timeframe == "D1":  block_start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    elif timeframe == "H4":  block_start = now.replace(hour=(now.hour // 4) * 4, minute=0, second=0, microsecond=0)
    elif timeframe == "H1":  block_start = now.replace(minute=0, second=0, microsecond=0)
    elif timeframe == "M30": block_start = now.replace(minute=(now.minute // 30) * 30, second=0, microsecond=0)
    elif timeframe == "M15": block_start = now.replace(minute=(now.minute // 15) * 15, second=0, microsecond=0)
    else:                    block_start = now

    return mtime >= block_start


# ══════════════════════════════════════════════════════════════════════════════
# --- OPERATION FILE PARSER ---
# ══════════════════════════════════════════════════════════════════════════════

def parse_operation_file(file_path):
    """
    Parse a signal file and return a trade dict or None on failure.

    Expected format (comma-separated, one line):
        Symbol, Entry, BuyFlag, SellFlag, SL, TP, MagicNumber

    Field layout:
        0  Symbol      e.g. "EURUSD" or "[TAG] EURUSD"
        1  Entry       float — the strategy's intended entry price
        2  BuyFlag     "BUY" | "1" | "TRUE"  (only one of 2/3 should be active)
        3  SellFlag    "SELL" | "1" | "TRUE"
        4  SL          float — stop loss price
        5  TP          float — take profit price
        6  MagicNumber int   — strategy identifier (100/200/300/400/500)

    Returns
    -------
    dict with keys: symbol, entry, action, sl, tp, magic
    None if the file cannot be parsed or contains invalid data.
    """
    try:
        with open(file_path, "r", encoding="utf-8") as f:
            content = f.read().strip()

        if not content:
            logger.warning(f"⚠️  Empty operation file: {os.path.basename(file_path)}")
            return None

        parts = [p.strip() for p in content.split(",")]

        if len(parts) < 7:
            logger.warning(
                f"⚠️  Operation file has only {len(parts)} fields (need 7): "
                f"{os.path.basename(file_path)}"
            )
            return None

        # ── Determine trade side ──────────────────────────────────────────────
        action = ""
        if parts[2].upper() in ("BUY",  "1", "TRUE"):  action = "BUY"
        elif parts[3].upper() in ("SELL", "1", "TRUE"): action = "SELL"

        if not action:
            logger.warning(
                f"⚠️  Cannot determine BUY/SELL side in: {os.path.basename(file_path)}"
            )
            return None

        # ── Strip optional tag prefix from symbol e.g. "[ST] EURUSD" → "EURUSD"
        symbol_raw = parts[0]
        symbol = symbol_raw.split("]")[-1].strip() if "]" in symbol_raw else symbol_raw

        # ── Parse numeric fields ──────────────────────────────────────────────
        try:
            entry  = float(parts[1])
            sl     = float(parts[4])
            tp     = float(parts[5])
            magic  = int(parts[6])
        except ValueError as ve:
            logger.error(
                f"❌ Numeric parse failure in {os.path.basename(file_path)}: {ve}"
            )
            return None

        # ── Basic sanity checks ───────────────────────────────────────────────
        if entry <= 0 or sl <= 0 or tp <= 0:
            logger.warning(
                f"⚠️  Zero/negative price in {os.path.basename(file_path)} "
                f"(entry={entry}, sl={sl}, tp={tp})"
            )
            return None

        if action == "BUY"  and (sl >= entry or tp <= entry):
            logger.warning(
                f"⚠️  Invalid BUY levels in {os.path.basename(file_path)}: "
                f"entry={entry}, sl={sl}, tp={tp}"
            )
            return None

        if action == "SELL" and (sl <= entry or tp >= entry):
            logger.warning(
                f"⚠️  Invalid SELL levels in {os.path.basename(file_path)}: "
                f"entry={entry}, sl={sl}, tp={tp}"
            )
            return None

        return {
            "symbol": symbol,
            "entry":  entry,
            "action": action,
            "sl":     sl,
            "tp":     tp,
            "magic":  magic,
        }

    except Exception as e:
        logger.error(f"❌ Parsing error in {os.path.basename(file_path)}: {e}")
        return None


# ══════════════════════════════════════════════════════════════════════════════
# --- MT5 POSITION HELPERS ---
# ══════════════════════════════════════════════════════════════════════════════

def get_active_magics_for_symbol(symbol):
    """
    Return a set of magic numbers that currently have open positions on symbol.

    Used by the ALLOW_SAME_SYMBOL_DIFFERENT_MAGIC gate so a second strategy
    can enter the same symbol when a different magic is already active.
    """
    positions = mt5.positions_get(symbol=symbol)
    if not positions:
        return set()
    return {int(p.magic) for p in positions}


def count_open_positions_for_magic(symbol, magic):
    """
    Return how many open positions exist for this exact symbol + magic pair.
    Used to enforce MAX_TRADES_PER_MAGIC.
    """
    positions = mt5.positions_get(symbol=symbol)
    if not positions:
        return 0
    return sum(1 for p in positions if int(p.magic) == magic)


def is_execution_allowed(symbol, magic):
    """
    Apply the exposure rules defined in CONFIG and return (allowed, reason).

    Rules applied in order:
    1. If magic is not in STRATEGY_SELECTION → block.
    2. If this exact magic already has MAX_TRADES_PER_MAGIC open on the
       symbol → block (prevents stacking the same strategy).
    3. If ALLOW_SAME_SYMBOL_DIFFERENT_MAGIC is False and the symbol has ANY
       open position → block (original single-trade-per-symbol behaviour).
    """
    # Rule 1 — strategy filter
    if magic not in STRATEGY_SELECTION:
        return False, f"magic {magic} not in STRATEGY_SELECTION {STRATEGY_SELECTION}"

    # Rule 2 — same magic stack guard
    open_for_magic = count_open_positions_for_magic(symbol, magic)
    if open_for_magic >= MAX_TRADES_PER_MAGIC:
        return False, (
            f"magic {magic} already has {open_for_magic} open position(s) "
            f"on {symbol} (MAX_TRADES_PER_MAGIC={MAX_TRADES_PER_MAGIC})"
        )

    # Rule 3 — symbol-level gate when multi-magic is disabled
    if not ALLOW_SAME_SYMBOL_DIFFERENT_MAGIC:
        active_magics = get_active_magics_for_symbol(symbol)
        if active_magics:
            return False, (
                f"{symbol} already has open position(s) with magic(s) "
                f"{active_magics} and ALLOW_SAME_SYMBOL_DIFFERENT_MAGIC=False"
            )

    return True, "ok"


# ══════════════════════════════════════════════════════════════════════════════
# --- OPERATIONS FOLDER SCANNER ---
# ══════════════════════════════════════════════════════════════════════════════

def scan_operations_folder(base_dir, date_str):
    """
    Scan Data\\Operations for signal files.

    Search strategy:
      1. Today's dated subfolder  → Data\\Operations\\DD_MM_YYYY\\*.txt
      2. Root of Operations dir   → Data\\Operations\\*.txt
         (supports pipelines that write files without a date subfolder)

    Returns a deduplicated list of .txt file paths, sorted oldest-first so
    the most recently written signals are processed last (lowest priority) and
    earlier signals that have already been retried get processed first.

    .retry sidecar files are excluded automatically because glob matches *.txt
    and sidecars use the .retry extension.
    """
    found = []

    # Primary — dated subfolder
    dated_dir = os.path.join(base_dir, date_str)
    if os.path.isdir(dated_dir):
        found.extend(glob.glob(os.path.join(dated_dir, "*.txt")))

    # Fallback — root of Operations (no subdirectory)
    root_files = glob.glob(os.path.join(base_dir, "*.txt"))
    for f in root_files:
        if f not in found:
            found.append(f)

    # Sort oldest-first by modification time
    found.sort(key=lambda p: os.path.getmtime(p))
    return found


# ══════════════════════════════════════════════════════════════════════════════
# --- MAIN ---
# ══════════════════════════════════════════════════════════════════════════════

def main():
    print(f"\n{'═' * 60}")
    print(f"  AI Agent Execution Engine — {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    print(f"  Active strategies : {STRATEGY_SELECTION}")
    print(f"  Multi-magic mode  : {ALLOW_SAME_SYMBOL_DIFFERENT_MAGIC}")
    print(f"{'═' * 60}")

    # ── Step 1 — MT5 connection ───────────────────────────────────────────────
    print("\n--- [STEP 1] Connecting to MetaTrader 5 ---")
    if not mt5.initialize():
        logger.error(f"❌ MT5 initialisation failed: {mt5.last_error()}")
        return

    try:
        _run_cycle()
    except Exception as e:
        logger.error(f"❌ Unhandled exception in execution cycle: {e}", exc_info=True)
    finally:
        mt5.shutdown()
        print("--- [FINISH] MT5 disconnected. Cycle complete. ---\n")


def _run_cycle():
    """Inner execution loop — separated so MT5 shutdown always runs via finally."""

    now      = datetime.now()
    date_str = now.strftime("%d_%m_%Y")

    # ── Step 2 — Timeframe gatekeeper ────────────────────────────────────────
    tf_file       = os.path.join(CONFIG_DIR, "Timeframe.txt")
    gatekeeper_tf = get_shortest_timeframe(tf_file)
    print(f"--- [STEP 2] Freshness gate: {gatekeeper_tf} ---")

    # ── Step 3 — Daily limit check ────────────────────────────────────────────
    # Read OperationTarget sentinel files BEFORE scanning Operations signals.
    # If a global halt sentinel is present (DailyLossLimit or DailyProfitLimit)
    # the entire cycle is aborted immediately — no trades for any strategy.
    # Strategy-specific sentinels (Super-{MAGIC}) are checked per signal below.
    print(f"--- [STEP 3] Checking daily limits (OperationTarget) ---")
    limit_checker = DailyLimitChecker(logger, OPERATIONS_TARGET_BASE_DIR, date_str)
    limit_checker.scan()

    if limit_checker.is_global_halt():
        logger.warning(
            "  [HALT] 🛑 Daily loss or profit limit reached — "
            "no new operations will be executed today. Cycle aborted."
        )
        return

    # ── Step 4 — Load allowed symbols ────────────────────────────────────────
    allowed_symbols = get_list_from_config(os.path.join(CONFIG_DIR, "Symbols.txt"))
    if not allowed_symbols:
        logger.warning("⚠️  Symbols.txt is empty or missing — no trades will execute.")

    # ── Step 5 — Scan Operations folder ──────────────────────────────────────
    print(f"--- [STEP 4] Scanning Operations folder ---")
    op_files = scan_operations_folder(OPERATIONS_BASE_DIR, date_str)

    if not op_files:
        print("--- No operation files found. Nothing to execute. ---")
        return

    print(f"--- Found {len(op_files)} operation file(s) ---")

    # ── Shared resources ──────────────────────────────────────────────────────
    risk_cfg = get_risk_config()
    if risk_cfg["mode"] == "percent":
        logger.info(
            f"  Risk policy: {risk_cfg['value']}% of balance per trade"
            + (f" (max lot {risk_cfg['max_lot']})" if risk_cfg["max_lot"] > 0 else "")
        )
    elif risk_cfg["mode"] == "money":
        logger.info(
            f"  Risk policy: fixed {risk_cfg['value']} per trade (account currency)"
            + (f" (max lot {risk_cfg['max_lot']})" if risk_cfg["max_lot"] > 0 else "")
        )
    else:
        logger.info("  Risk policy: broker minimum lot (Risk.txt disabled or missing)")

    executor = TradeExecutor(
        logger,
        max_trades_per_symbol=MAX_TRADES_PER_MAGIC,
        risk_config=risk_cfg,
    )
    archiver = FileArchiver(logger, OPERATIONS_OLD_BASE_DIR)

    today_done_dir = os.path.join(OPERATIONS_DONE_BASE_DIR, date_str)

    # ── Step 6 — Process each file ────────────────────────────────────────────
    for f_path in op_files:
        filename = os.path.basename(f_path)
        print(f"\n  ▶ {filename}")

        # ── 6a. Retry limit ───────────────────────────────────────────────────
        current_retries = get_retry_count(f_path)
        if current_retries >= MAX_RETRIES:
            logger.info(f"  [SKIP] {filename} — reached MAX_RETRIES ({MAX_RETRIES}).")
            continue

        # ── 6b. Freshness check ───────────────────────────────────────────────
        if not is_file_fresh(f_path, gatekeeper_tf):
            logger.info(f"  [SKIP] {filename} — signal is stale for {gatekeeper_tf}.")
            archiver.archive_expired_file(f_path, date_str)
            continue

        # ── 6c. Parse the signal file ─────────────────────────────────────────
        trade_data = parse_operation_file(f_path)
        if trade_data is None:
            logger.warning(f"  [SKIP] {filename} — could not parse signal.")
            continue

        symbol = trade_data["symbol"]
        magic  = trade_data["magic"]

        # ── 6d. Strategy-level daily limit check ──────────────────────────────
        # Checked HERE (per signal) so other strategies can still trade when
        # only one magic number has hit its individual daily limit.
        if limit_checker.is_magic_halted(magic):
            logger.info(
                f"  [SKIP] {filename} — magic {magic} has reached its daily "
                f"limit (TargetReached_Super-{magic}_*.txt sentinel present)."
            )
            continue

        # ── 6e. Symbol allowlist check ────────────────────────────────────────
        if allowed_symbols and symbol not in allowed_symbols:
            logger.info(
                f"  [SKIP] {filename} — symbol '{symbol}' not in Symbols.txt."
            )
            continue

        # ── 6f. Strategy selection filter + exposure rules ────────────────────
        allowed, reason = is_execution_allowed(symbol, magic)
        if not allowed:
            logger.info(f"  [SKIP] {filename} — {reason}.")
            continue

        # ── 6g. Log what we are about to execute ──────────────────────────────
        strategy_names = {100: "Trend Follower", 200: "Mean Reversion",
                          300: "Breakout Hunter", 400: "SuperTrend",
                          500: "FillGap", 600: "AI SuperTrend"}
        strategy_label = strategy_names.get(magic, f"Strategy-{magic}")

        logger.info(
            f"  [EXECUTE] {symbol} | {trade_data['action']} | "
            f"{strategy_label} (magic={magic}) | "
            f"Entry={trade_data['entry']} SL={trade_data['sl']} TP={trade_data['tp']} | "
            f"Attempt {current_retries + 1}/{MAX_RETRIES}"
        )

        mt5.symbol_select(symbol, True)

        # ── 6h. Send the order ────────────────────────────────────────────────
        result = executor.execute_market_order(
            symbol     = symbol,
            entry      = trade_data["entry"],
            order_type = trade_data["action"],
            sl         = trade_data["sl"],
            tp         = trade_data["tp"],
            magic      = magic,
            comment    = f"AI-{strategy_label}",
        )

        # ── 6i. Handle the result ─────────────────────────────────────────────
        if result == "MAX_EXPOSURE":
            # TradeExecutor's own symbol-level guard fired (should be rare now
            # that is_execution_allowed() pre-screens, but kept as safety net)
            logger.info(
                f"  [HOLD] {symbol} magic={magic} — max exposure reached "
                f"(TradeExecutor gate). Signal retained for next cycle."
            )

        elif result == "INSUFFICIENT_MARGIN":
            # Pre-trade margin check rejected the order. Hold the signal
            # without burning a retry — the next cycle will re-evaluate
            # against fresh free-margin (existing positions may close,
            # equity may rise, etc.). If the signal goes stale before then,
            # the freshness gate at 6b will archive it to OperationsOld.
            logger.info(
                f"  [HOLD] {symbol} magic={magic} — insufficient free margin "
                f"to open even broker minimum lot. Signal retained for next "
                f"cycle (no retry increment)."
            )

        elif result and hasattr(result, "retcode") and result.retcode == mt5.TRADE_RETCODE_DONE:
            clear_retry_data(f_path)
            os.makedirs(today_done_dir, exist_ok=True)
            dest = os.path.join(today_done_dir, filename)
            shutil.move(f_path, dest)
            logger.info(
                f"  [SUCCESS] {symbol} {trade_data['action']} executed. "
                f"Order ID: {result.order}. File archived to OperationsDone."
            )

        else:
            new_count = increment_retry_count(f_path)
            err_msg   = getattr(result, "comment", "unknown") if result else "no result"
            err_code  = getattr(result, "retcode", "N/A")     if result else "N/A"
            logger.warning(
                f"  [FAILURE] {symbol} order failed — {err_msg} (code {err_code}). "
                f"Retry {new_count}/{MAX_RETRIES}."
            )


if __name__ == "__main__":
    main()
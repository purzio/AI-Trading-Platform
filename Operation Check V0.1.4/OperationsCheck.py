import MetaTrader5 as mt5
import pandas as pd
import os
import sys
from datetime import datetime, time
import logging

class AdvancedPositionManager:
    def __init__(self):
        # --- PATH CONFIGURATION ---
        # Detect the script's directory to ensure relative paths work regardless of installation folder
        self.base_path = os.path.dirname(os.path.abspath(__file__))
        self.root_dir = os.path.dirname(self.base_path)
        self.today_str = datetime.now().strftime("%d_%m_%Y")

        # Define paths targeting the shared root \Data\ directory
        self.archive_dir = os.path.join(self.root_dir, "Data", "OperationTarget", self.today_str)
        self.config_path = os.path.join(self.root_dir, "Data", "Config", "ConfigOperationCheck.txt")

        # Mandatory Folder Creation: Creates the path AI Agent V0.1.7\Data\OperationTarget\[Today_Date]
        if not os.path.exists(self.archive_dir):
            os.makedirs(self.archive_dir)
            print(f"ROOT DIRECTORY INITIALIZED: {self.archive_dir}")

        # --- CONFIGURATION LOADING ---
        # Loads magic numbers and profit targets from your ConfigOperationCheck.txt
        self.config = self._load_config()
        self.magics = self.config.get('active_magic_numbers', [100, 200, 300, 400, 500])
        
        self.profiles = {
            100: {"name": "Trend-100",  "tf": mt5.TIMEFRAME_H4,  "mult": 3.5, "min_stop_pips": 30},
            200: {"name": "Mean-200",   "tf": mt5.TIMEFRAME_M30, "mult": 2.0, "min_stop_pips": 20, "activation_tp_pct": 0.5},
            300: {"name": "Break-300",  "tf": mt5.TIMEFRAME_M5,  "mult": 1.5, "min_stop_pips": 10},
            400: {"name": "Super-400",  "tf": mt5.TIMEFRAME_H4,  "mult": 3.0, "min_stop_pips": 40},
            500: {"name": "GapFill-500", "tf": mt5.TIMEFRAME_H1,  "mult": 2.5, "min_stop_pips": 25}
        }
        self._setup_logging()

    def _load_config(self):
        """Parses the TXT file into usable Python variables."""
        config_data = {}
        if not os.path.exists(self.config_path):
            return config_data
        with open(self.config_path, 'r') as f:
            for line in f:
                if '=' not in line: continue
                key, val = line.split('=')
                # Normalizes "MAX profit 100" to "max_profit_100" for internal logic
                key = key.strip().lower().replace(" ", "_")
                val = val.strip()
                if key == 'active_magic_numbers':
                    config_data[key] = [int(x.strip()) for x in val.split(',')]
                else:
                    try: config_data[key] = float(val)
                    except: config_data[key] = val
        return config_data

    def _archive_target_reached(self, content, strategy_name):
        """Generates the structured report file in the daily folder."""
        time_str = datetime.now().strftime("%H_%M_%S")
        file_name = f"TargetReached_{strategy_name}_{time_str}.txt"
        file_path = os.path.join(self.archive_dir, file_name)
        
        with open(file_path, 'w') as f:
            f.write(content)
        
        self.logger.info(f"ARCHIVE: Detailed report generated: {file_name}")

    def _check_daily_performance(self):
        """
        Monitors total daily P&L (closed deals today + floating profit on
        currently open positions) against MAX Profit/Loss per Day caps.

        This matches the 'TOTAL WALLET' row shown in the UI so the gate and
        the displayed value cannot disagree.
        """
        acc = mt5.account_info()
        if acc is None:
            self.logger.error("DAILY: account_info() returned None — cannot evaluate limits.")
            return False

        # 1a. Closed P&L from today's deal history
        today_start = datetime.combine(datetime.now().date(), time.min).timestamp()
        deals = mt5.history_deals_get(today_start, datetime.now().timestamp())
        closed_pnl = sum(d.profit for d in deals) if deals else 0.0

        # 1b. Floating P&L on currently open positions (this is what the
        #     UI shows in the TOTAL WALLET row). MUST be included so the
        #     daily cap reflects the live account swing, not just realised PnL.
        positions = mt5.positions_get()
        floating_pnl = sum(p.profit for p in positions) if positions else 0.0

        total_pnl = closed_pnl + floating_pnl
        pnl_pct = (total_pnl / acc.balance) * 100 if acc.balance > 0 else 0

        # 2. Get limits from Config
        daily_profit_limit = self.config.get('max_profit_per_day', 10.0)
        daily_loss_limit   = self.config.get('max_loss_per_day',   10.0)

        # 3. Always log what the gate is measuring so behaviour is auditable
        self.logger.info(
            f"DAILY: closed=${closed_pnl:,.2f} floating=${floating_pnl:,.2f} "
            f"total=${total_pnl:,.2f} ({pnl_pct:+.2f}%) | "
            f"caps: profit>={daily_profit_limit:.2f}% loss<=-{daily_loss_limit:.2f}%"
        )

        # --- CHECK MAX PROFIT ---
        if pnl_pct >= daily_profit_limit:
            report = self._build_daily_report("PROFIT", total_pnl, pnl_pct, daily_profit_limit, acc)
            self._archive_target_reached(report, "DailyProfitLimit")
            self.logger.warning(
                f"HALT: Daily Profit Target reached ({pnl_pct:+.2f}% >= "
                f"{daily_profit_limit:.2f}%). Liquidating all positions."
            )
            self._close_all_positions(reason="DailyProfitLimit")
            return False

        # --- CHECK MAX LOSS (Drawdown) ---
        # pnl_pct is negative on a losing day (e.g. -10.5)
        if pnl_pct <= -daily_loss_limit:
            report = self._build_daily_report("LOSS", total_pnl, pnl_pct, daily_loss_limit, acc)
            self._archive_target_reached(report, "DailyLossLimit")
            self.logger.error(
                f"HALT: Daily Loss Limit reached ({pnl_pct:+.2f}% <= "
                f"-{daily_loss_limit:.2f}%). Liquidating all positions."
            )
            self._close_all_positions(reason="DailyLossLimit")
            return False

        return True

    def _build_daily_report(self, type_label, pnl, pnl_pct, limit, acc):
        """Helper to construct the Daily Templates (Profit or Loss)."""
        status_text = "PROFIT LIMIT REACHED" if type_label == "PROFIT" else "LOSS LIMIT REACHED"
        pct_label = "Total Growth" if type_label == "PROFIT" else "Current Drawdown"
        limit_label = "Daily Target" if type_label == "PROFIT" else "Max Loss Allowed"

        return (
            "==================================================\n"
            f"        DAILY PERFORMANCE {type_label} LIMIT REPORT\n"
            "==================================================\n"
            f"Timestamp:      {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n"
            f"Account ID:     {acc.login}\n"
            "--------------------------------------------------\n"
            f"Daily P/L:      ${pnl:,.2f}\n"
            f"Account Balance: ${acc.balance:,.2f}\n"
            f"{pct_label}:   {pnl_pct:.2f}%\n"
            f"{limit_label}:  {limit:.2f}%\n"
            "--------------------------------------------------\n"
            f"Status:         {status_text}\n"
            "Action:         Halt all new operations for today.\n"
            "=================================================="
        )

    def execute_check(self):
        """Executes the position monitoring and UI printing."""
        # ── STEP 1 — Daily P&L gate (always runs, even on a flat day) ──────
        # Writes DailyProfitLimit / DailyLossLimit sentinels and liquidates
        # all open positions immediately when the global cap is hit.
        if not self._check_daily_performance():
            self.logger.warning("CHECK: Daily limit reached — cycle aborted.")
            return

        # ── STEP 2 — Per-position monitoring ───────────────────────────────
        positions = mt5.positions_get()
        if not positions:
            self.logger.info("CHECK: No active positions.")
            return

        # TABLE HEADER with NEW % STATUS column
        self.logger.info("=" * 130)
        self.logger.info(f"{'STRAT':<15} {'SYMBOL':<12} {'TICKET':<12} {'TYPE':<6} {'PROFIT':<10} {'% STATUS':<12} {'STATUS'}")
        self.logger.info("-" * 130)

        total_profit = 0.0
        acc = mt5.account_info()

        for pos in positions:
            if pos.magic not in self.magics:
                continue

            profile = self.profiles.get(pos.magic, {"name": f"M-{pos.magic}", "tf": mt5.TIMEFRAME_H4, "mult": 3.0, "min_stop_pips": 30})
            
            # MATH: Individual Position % Status
            pos_pct = (pos.profit / acc.balance) * 100 if acc.balance > 0 else 0
            total_profit += pos.profit

            # STRATEGY LOGIC
            tick = mt5.symbol_info_tick(pos.symbol)
            atr_val = self.get_atr(pos.symbol, profile['tf'])
            status = self._apply_strategy_logic(pos, tick, atr_val, profile) if atr_val else "ATR Error"

            # UI ROW
            p_type = "BUY" if pos.type == mt5.POSITION_TYPE_BUY else "SELL"
            row = f"{profile['name']:<15} {pos.symbol:<12} {pos.ticket:<12} {p_type:<6} {pos.profit:<10.2f} {pos_pct:<12.2f}% {status}"
            self.logger.info(row)

        # TOTAL WALLET ROW: Final sum of managed operations
        self.logger.info("-" * 130)
        total_pct = (total_profit / acc.balance) * 100 if acc.balance > 0 else 0
        summary = f"{'TOTAL WALLET':<15} {'':<12} {'':<12} {'':<6} {total_profit:<10.2f} {total_pct:<12.2f}% {'[Managed Sum]'}"
        self.logger.info(summary)
        self.logger.info("=" * 130)

    def _apply_strategy_logic(self, pos, tick, atr, profile):
        """Handles percentage target detection and ATR trailing-stop ratchet."""
        acc = mt5.account_info()
        pos_pct = (pos.profit / acc.balance) * 100 if acc.balance > 0 else 0

        # 1. Target Reach Check — close THIS position + write per-magic sentinel.
        #    Filename format MUST match DailyLimitChecker.PREFIX_MAGIC:
        #        TargetReached_Super-{MAGIC}_HH_MM_SS.txt
        target_val = self.config.get(f"max_profit_{pos.magic}", 6.0)  # Default to 6% per config
        if pos_pct >= target_val:
            report = (
                "==================================================\n"
                "        STRATEGY TARGET REACHED REPORT\n"
                "==================================================\n"
                f"Timestamp:      {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n"
                f"Strategy:       {profile['name']}\n"
                f"Magic Number:   {pos.magic}\n"
                f"Symbol:         {pos.symbol}\n"
                f"Ticket:         {pos.ticket}\n"
                f"Profit:         ${pos.profit:.2f}\n"
                f"Account Impact: {pos_pct:.2f}%\n"
                f"Target Set:     {target_val:.2f}%\n"
                "Status:         TARGET ACHIEVED — CLOSING POSITION\n"
                "=================================================="
            )
            closed_ok = self._close_position(pos, reason=f"Super-{pos.magic}-Target")
            # Sentinel uses canonical "Super-{MAGIC}" tag so the Execution
            # module's DailyLimitChecker can halt this magic for the rest of the day.
            self._archive_target_reached(report, f"Super-{pos.magic}")
            return "TARGET HIT — CLOSED" if closed_ok else "TARGET HIT — CLOSE FAIL"

        # 2. Trailing Stop Logic (ATR-based ratchet).
        #    The broker closes the position when SL is hit; no extra action
        #    required here once SL is moved to its new ratcheted level.
        is_buy = pos.type == mt5.POSITION_TYPE_BUY
        info = mt5.symbol_info(pos.symbol)
        pip_size = info.point * 10 if info.digits in [3, 5] else info.point
        final_dist = max(atr * profile['mult'], profile['min_stop_pips'] * pip_size)
        new_sl = round(tick.bid - final_dist if is_buy else tick.ask + final_dist, info.digits)

        # Ratchet SL movement (only tighten — never loosen)
        if (is_buy and new_sl > pos.sl) or (not is_buy and (new_sl < pos.sl or pos.sl == 0.0)):
            if self._modify_position(pos.ticket, new_sl, pos.tp): return f"SL UPD -> {new_sl}"

        return "Holding"

    def _modify_position(self, ticket, sl, tp):
        request = {"action": mt5.TRADE_ACTION_SLTP, "position": int(ticket), "sl": float(sl), "tp": float(tp)}
        res = mt5.order_send(request)
        return res.retcode == mt5.TRADE_RETCODE_DONE if res else False

    def _close_position(self, pos, reason="OpCheck"):
        """
        Close a single open position at market.
        Returns True on success, False otherwise.
        """
        tick = mt5.symbol_info_tick(pos.symbol)
        if tick is None:
            self.logger.error(f"CLOSE FAIL: No tick for {pos.symbol} (ticket {pos.ticket}).")
            return False

        is_buy = pos.type == mt5.POSITION_TYPE_BUY
        request = {
            "action":       mt5.TRADE_ACTION_DEAL,
            "symbol":       pos.symbol,
            "volume":       pos.volume,
            "type":         mt5.ORDER_TYPE_SELL if is_buy else mt5.ORDER_TYPE_BUY,
            "position":     int(pos.ticket),
            "price":        tick.bid if is_buy else tick.ask,
            "deviation":    20,
            "magic":        int(pos.magic),
            "comment":      f"Close-{reason}",
            "type_time":    mt5.ORDER_TIME_GTC,
            "type_filling": mt5.ORDER_FILLING_IOC,
        }
        res = mt5.order_send(request)
        ok = bool(res) and res.retcode == mt5.TRADE_RETCODE_DONE
        if ok:
            self.logger.info(
                f"CLOSE OK: ticket={pos.ticket} {pos.symbol} magic={pos.magic} "
                f"vol={pos.volume:.2f} reason={reason}"
            )
        else:
            err = getattr(res, "comment", "no result")
            code = getattr(res, "retcode", "N/A")
            self.logger.error(
                f"CLOSE FAIL: ticket={pos.ticket} {pos.symbol} magic={pos.magic} "
                f"reason={reason} err='{err}' code={code}"
            )
        return ok

    def _close_all_positions(self, reason="GlobalLimit"):
        """
        Liquidate every open position regardless of magic/symbol.
        Used when a global daily profit/loss cap is reached.
        Returns the number of positions successfully closed.
        """
        positions = mt5.positions_get()
        if not positions:
            self.logger.info("LIQUIDATE: No active positions to close.")
            return 0

        closed = 0
        for pos in positions:
            if self._close_position(pos, reason=reason):
                closed += 1

        self.logger.warning(
            f"LIQUIDATE: {closed}/{len(positions)} positions closed (reason={reason})."
        )
        return closed

    def get_atr(self, symbol, timeframe):
        rates = mt5.copy_rates_from_pos(symbol, timeframe, 0, 42)
        if rates is None: return None
        df = pd.DataFrame(rates)
        df['tr'] = pd.concat([df['high']-df['low'], (df['high']-df['close'].shift()).abs(), (df['low']-df['close'].shift()).abs()], axis=1).max(axis=1)
        return df['tr'].ewm(alpha=1/14, adjust=False).mean().iloc[-1]

    def _setup_logging(self):
        log_dir = os.path.join(self.base_path, "Logs")
        if not os.path.exists(log_dir): os.makedirs(log_dir)
        # FileHandler MUST specify utf-8 — on Windows the default is cp1252,
        # which raises UnicodeEncodeError on chars like '≥', '≤', '🛑', etc.,
        # causing log lines to be silently dropped from the .txt file.
        lh = logging.FileHandler(
            os.path.join(log_dir, f"{datetime.now().strftime('%Y-%m-%d')}.txt"),
            encoding='utf-8'
        )
        # Bind StreamHandler to stdout explicitly so it interleaves correctly
        # with subprocess output captured by the orchestrator.
        sh = logging.StreamHandler(sys.stdout)
        fmt = logging.Formatter('%(asctime)s [%(levelname)s] %(message)s', '%H:%M:%S')
        lh.setFormatter(fmt); sh.setFormatter(fmt)
        self.logger = logging.getLogger("Manager"); self.logger.setLevel(logging.INFO)
        self.logger.handlers = [lh, sh]
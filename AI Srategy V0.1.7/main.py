import glob
import json
import os
import sys
import time
from datetime import datetime

import pandas as pd

from synthesis_engine import SynthesisEngine


class LoggerTee:
    def __init__(self, filename):
        self.terminal = sys.stdout
        self.log = open(filename, "a", encoding="utf-8")

    def write(self, message):
        self.terminal.write(message)
        self.log.write(message)
        self.log.flush()

    def flush(self):
        self.terminal.flush()


class TradingProject:
    def __init__(self):
        self.root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        self.config_dir = os.path.join(self.root, "Data", "Config")
        self.market_root = os.path.join(self.root, "Data", "Market Data")
        self.ai_root = os.path.join(self.root, "Data", "Data Result AI Analysis")
        self.ops_root = os.path.join(self.root, "Data", "Operations")
        self.log_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "Logs")
        os.makedirs(self.log_dir, exist_ok=True)
        sys.stdout = LoggerTee(os.path.join(self.log_dir, f"{datetime.now().strftime('%Y-%m-%d')}.txt"))

    def get_config(self, name):
        path = os.path.join(self.config_dir, name)
        with open(path, "r", encoding="utf-8") as file:
            return [line.strip() for line in file if line.strip()]

    def find_file(self, folder, pattern):
        files = glob.glob(os.path.join(folder, pattern))
        return max(files, key=os.path.getctime) if files else None

    def load_symbol_context(self, symbol):
        tf_data = {}
        for timeframe in ["D1", "H4", "H1", "M30", "M15"]:
            csv_file = self.find_file(os.path.join(self.market_root, symbol, timeframe), f"{symbol}_{timeframe}_*.csv")
            ai_file = self.find_file(os.path.join(self.ai_root, symbol, timeframe), f"analysis_{symbol}_{timeframe}_*.txt")

            if not csv_file or not ai_file:
                continue

            with open(ai_file, "r", encoding="utf-8") as file:
                ai_payload = json.load(file)

            tf_data[timeframe] = {
                "df": pd.read_csv(csv_file),
                "ai": ai_payload,
            }
            print(f"  [INFO] Data {timeframe}: {ai_payload.get('suggested_action', 'HOLD')}")

        return tf_data

    def load_strategy_lab(self):
        """
        Read Data/Config/StrategyLab.txt - settings for experimental
        AI-augmented strategy variants (magic 600). Missing file or bad
        values -> feature disabled / defaults.
        """
        cfg = {
            "magic600_enabled": True,
            "magic600_source_magic": 400,
            "magic600_timeframes": ["M15", "H1"],
            "magic600_min_agreement": 1,
        }
        path = os.path.join(self.config_dir, "StrategyLab.txt")
        try:
            with open(path, "r", encoding="utf-8") as file:
                for line in file:
                    line = line.strip()
                    if not line or line.startswith("#") or "=" not in line:
                        continue
                    k, v = line.split("=", 1)
                    k, v = k.strip().lower(), v.strip()
                    if k == "magic600_enabled":
                        cfg["magic600_enabled"] = v.lower() in ("true", "1", "yes", "on")
                    elif k in ("magic600_source_magic", "magic600_min_agreement"):
                        if v.isdigit():
                            cfg[k] = int(v)
                    elif k == "magic600_timeframes":
                        tfs = [t.strip().upper() for t in v.replace(";", ",").split(",") if t.strip()]
                        if tfs:
                            cfg["magic600_timeframes"] = tfs
        except (FileNotFoundError, OSError):
            pass
        return cfg

    @staticmethod
    def ai_agreement(ai_actions, direction, timeframes):
        """Count configured timeframes whose AI suggested_action matches
        the trade direction. Returns (count, votes_string)."""
        count = 0
        votes = []
        for tf in timeframes:
            action = str(ai_actions.get(tf, "n/a")).upper()
            votes.append(f"{tf}={action}")
            if action == direction:
                count += 1
        return count, ", ".join(votes)

    def load_market_context(self):
        """
        Read the context file produced by ScheduleAndTime (Step 1) this cycle.
        Returns the parsed dict, or None when the file is missing/invalid -
        in which case no restriction is applied (fail-open, same discipline
        as the rest of the pipeline's config handling).
        """
        date_folder = datetime.now().strftime("%d_%m_%Y")
        path = os.path.join(
            self.root, "Data", "TimeAndSchedule", date_folder,
            "market_context.json")
        try:
            with open(path, "r", encoding="utf-8") as file:
                return json.load(file)
        except (FileNotFoundError, json.JSONDecodeError, OSError):
            return None

    @staticmethod
    def is_trade_allowed(context, symbol, magic):
        """
        Apply the restrictions list from market_context.json.
        Each restriction: {rule, symbols ("all" | list), allowed_magics,
        reason}. A trade is blocked when any restriction covers the symbol
        and the magic is not in that restriction's allowed list.
        Returns (allowed, reason).
        """
        if not context:
            return True, "no market context - allowed"
        try:
            magic = int(magic)
            for r in context.get("restrictions", []):
                scope = r.get("symbols", "all")
                applies = scope == "all" or symbol in scope
                if applies and magic not in [int(m) for m in r.get("allowed_magics", [])]:
                    return False, f"{r.get('rule', '?')}: {r.get('reason', '')}"
        except (TypeError, ValueError):
            return True, "context malformed - allowed"
        return True, "ok"

    def record_trade(self, symbol, decision, suffix=""):
        date_folder = datetime.now().strftime("%d_%m_%Y")
        target_dir = os.path.join(self.ops_root, date_folder)
        os.makedirs(target_dir, exist_ok=True)

        timestamp = datetime.now().strftime("%H%M")
        file_path = os.path.join(target_dir, f"{symbol}_{timestamp}{suffix}.txt")
        buy_val = "buy" if decision["direction"] == "BUY" else ""
        sell_val = "sell" if decision["direction"] == "SELL" else ""
        temp_path = file_path + ".tmp"
        line = (
            f"{symbol}, {decision['entry']}, {buy_val}, {sell_val}, "
            f"{decision['sl']}, {decision['tp']}, {decision['magic_number']}\n"
        )

        try:
            with open(temp_path, "w", encoding="utf-8") as file:
                file.write(line)
                file.flush()
                os.fsync(file.fileno())
            os.replace(temp_path, file_path)
        except Exception as exc:
            print(f"  [ERROR] Failed to write trade file: {exc}")
            if os.path.exists(temp_path):
                os.remove(temp_path)
            return None

        return os.path.basename(file_path)

    def run(self):
        start_time = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        print(f"\n{'=' * 70}\nSTARTING AI STRATEGY V0.1.4: {start_time}\n{'=' * 70}")

        symbols = self.get_config("Symbols.txt")
        results_cache = {}

        for symbol in symbols:
            print(f"\n[ANALYSIS START] {symbol}")
            tf_data = self.load_symbol_context(symbol)

            if "D1" not in tf_data or "M15" not in tf_data:
                print("  [SKIP] Missing D1 or M15 context.")
                continue

            engine = SynthesisEngine(tf_data)
            result = engine.get_final_decision()
            results_cache[symbol] = {
                "decision": result,
                # Per-timeframe AI verdicts, used by the magic-600 gate.
                "ai_actions": {
                    tf: payload["ai"].get("suggested_action", "HOLD")
                    for tf, payload in tf_data.items()
                },
            }

            print(f"  [SUMMARY] Direction: {result['direction']} | Strength: {result['strength']:.1f}%")
            print(f"  [STRATEGY] {result['strategy']} | Regime: {result['regime']}")
            print(f"  [EXPOSURE] {result.get('exposure', 1.0)}x")
            print(f"  [SETUP] {result['setup_type']} | Order Type: {result['order_type']}")
            if result["direction"] in {"BUY", "SELL"}:
                print(f"  [LEVELS] Entry: {result['entry']} | SL: {result['sl']} | TP: {result['tp']}")
            print(f"  [FOCUS] {result['prompt_focus']}")

        print(f"\n{'=' * 70}\nOPERATIONS START: {datetime.now().strftime('%H:%M:%S')}\n{'=' * 70}")

        # Market context produced by ScheduleAndTime (Step 1) this cycle.
        market_context = self.load_market_context()
        if market_context:
            print(
                f"[CONTEXT] status={market_context.get('market_status')} | "
                f"regime={market_context.get('active_strategy_regime')} | "
                f"news={market_context.get('news_risk_status')} | "
                f"rules={market_context.get('rules_fired') or ['none']}"
            )
        else:
            print("[CONTEXT] No market_context.json found - no restrictions applied.")

        lab = self.load_strategy_lab()

        for symbol, bundle in results_cache.items():
            decision = bundle["decision"]
            ai_actions = bundle["ai_actions"]
            print(f"\n[SYMBOL] {symbol}")
            if decision["direction"] not in {"BUY", "SELL"}:
                print("  [SKIP] No directional edge.")
                continue

            if decision["strength"] < 50.0:
                print(f"  [SKIP] Strength too low ({decision['strength']:.1f}%).")
                continue

            allowed, reason = self.is_trade_allowed(
                market_context, symbol, decision.get("magic_number"))
            if not allowed:
                print(f"  [BLOCKED] {reason}")
                continue

            filename = self.record_trade(symbol, decision)
            if filename:
                print(f"  [SIGNAL] {decision['direction']} | Strength: {decision['strength']:.1f}%")
                print(f"  [FILE] Operation saved to: {filename}")

            # ── Magic 600: AI-confirmed twin of the source strategy ────────
            # Same entry/SL/TP as the engine's decision, written ONLY when
            # the AI analyses agree with the direction. Runs in parallel
            # with the source magic so Performance Review can compare them.
            if (lab["magic600_enabled"]
                    and decision.get("magic_number") == lab["magic600_source_magic"]):
                agree, votes = self.ai_agreement(
                    ai_actions, decision["direction"], lab["magic600_timeframes"])
                if agree >= lab["magic600_min_agreement"]:
                    allowed600, reason600 = self.is_trade_allowed(
                        market_context, symbol, 600)
                    if not allowed600:
                        print(f"  [AI-600 BLOCKED] {reason600}")
                    else:
                        twin = dict(decision)
                        twin["magic_number"] = 600
                        fname600 = self.record_trade(symbol, twin, suffix="_AI600")
                        if fname600:
                            print(
                                f"  [AI-600 SIGNAL] AI agrees "
                                f"({agree}/{len(lab['magic600_timeframes'])}: {votes}) "
                                f"-> twin order with magic 600."
                            )
                            print(f"  [FILE] Operation saved to: {fname600}")
                else:
                    print(
                        f"  [AI-600 SKIP] AI does not agree "
                        f"({agree}/{len(lab['magic600_timeframes'])} needed "
                        f"{lab['magic600_min_agreement']}: {votes})."
                    )

            time.sleep(0.1)

        print(f"\n{'=' * 70}\nFINISH\n{'=' * 70}\n")


if __name__ == "__main__":
    project = TradingProject()
    project.run()

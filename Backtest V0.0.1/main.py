# ─────────────────────────────────────────────
#  Backtest / main.py
#  CLI lab tool (NOT a pipeline step). Replays history through the live
#  strategy engine and reports via the same attribution module the
#  dashboard uses.
#
#  Usage:
#    python main.py                       # all symbols, proxy AI
#    python main.py --symbols US500.a     # one symbol
#    python main.py --ai replay           # use saved real AI analyses
#    python main.py --step 4              # decide every 4th M15 bar (faster)
#
#  Output: Data/Backtest/run_<timestamp>/
#    trades.csv, performance_report.txt, performance_report.json, run_info.txt
# ─────────────────────────────────────────────

import argparse
import json
import sys
from datetime import datetime
from pathlib import Path

import pandas as pd

_HERE = Path(__file__).resolve().parent
_PROJECT_ROOT = _HERE.parent
for extra in (_HERE, _PROJECT_ROOT / "Performance Review V0.0.1"):
    if str(extra) not in sys.path:
        sys.path.insert(0, str(extra))

import attribution                              # noqa: E402  (reused reporter)
from backtester import ProxyAI, ReplayAI, SimBroker, run_symbol   # noqa: E402
from data_loader import load_symbol_history     # noqa: E402

MARKET_DIR = _PROJECT_ROOT / "Data" / "Market Data"
RESULT_DIR = _PROJECT_ROOT / "Data" / "Data Result AI Analysis"
CONFIG_FILE = _PROJECT_ROOT / "Data" / "Config" / "Backtest.txt"
SYMBOLS_FILE = _PROJECT_ROOT / "Data" / "Config" / "Symbols.txt"
OUTPUT_BASE = _PROJECT_ROOT / "Data" / "Backtest"
LOGS_DIR = _HERE / "Logs"


class _Tee:
    """Mirror stdout to Logs/log_YYYY_MM_DD.txt (same convention as the
    other modules) so every backtest run leaves a daily trace."""

    def __init__(self):
        LOGS_DIR.mkdir(parents=True, exist_ok=True)
        self.terminal = sys.stdout
        self.log = open(
            LOGS_DIR / f"log_{datetime.now().strftime('%Y_%m_%d')}.txt",
            "a", encoding="utf-8")
        self.log.write(
            f"\n{'=' * 60}\nRUN {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n")

    def write(self, message):
        self.terminal.write(message)
        self.log.write(message)
        self.log.flush()

    def flush(self):
        self.terminal.flush()


def read_config():
    cfg = {"strength_min": 50.0, "cost_r": 0.05, "step": 1,
           "warmup_bars": 64, "ai_mode": "proxy"}
    try:
        with open(CONFIG_FILE, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                k, v = line.split("=", 1)
                k, v = k.strip().lower(), v.strip()
                if k in ("strength_min", "cost_r"):
                    try:
                        cfg[k] = float(v)
                    except ValueError:
                        pass
                elif k in ("step", "warmup_bars"):
                    if v.isdigit() and int(v) > 0:
                        cfg[k] = int(v)
                elif k == "ai_mode" and v.lower() in ("proxy", "replay"):
                    cfg[k] = v.lower()
    except (FileNotFoundError, OSError):
        pass
    return cfg


def read_symbols():
    try:
        with open(SYMBOLS_FILE, "r", encoding="utf-8") as f:
            return [s.strip() for s in f if s.strip()]
    except (FileNotFoundError, OSError):
        return []


def main():
    parser = argparse.ArgumentParser(description="Strategy backtester (lab tool)")
    parser.add_argument("--symbols", type=str, default="",
                        help="Comma-separated symbols (default: Symbols.txt)")
    parser.add_argument("--ai", choices=["proxy", "replay"], default=None,
                        help="AI vote source (default: Backtest.txt ai_mode)")
    parser.add_argument("--step", type=int, default=None,
                        help="Decide every Nth M15 bar (default from config)")
    args = parser.parse_args()

    sys.stdout = _Tee()
    cfg = read_config()
    if args.ai:
        cfg["ai_mode"] = args.ai
    if args.step:
        cfg["step"] = args.step

    symbols = ([s.strip() for s in args.symbols.split(",") if s.strip()]
               or read_symbols())
    if not symbols:
        print("No symbols configured."); return 1

    ai = ReplayAI(RESULT_DIR) if cfg["ai_mode"] == "replay" else ProxyAI()
    broker = SimBroker(cost_r=cfg["cost_r"])

    print("=" * 62)
    print(f"  BACKTEST  ai={cfg['ai_mode']}  step={cfg['step']}  "
          f"strength>={cfg['strength_min']}  cost={cfg['cost_r']}R")
    print("=" * 62)

    stats = {}
    for sym in symbols:
        history = load_symbol_history(MARKET_DIR, sym)
        if not history:
            print(f"  {sym}: no history found - skipped.")
            continue
        stats[sym] = run_symbol(
            sym, history, ai, broker,
            strength_min=cfg["strength_min"], step=cfg["step"],
            warmup_bars=cfg["warmup_bars"])

    trades = pd.DataFrame(broker.trades)
    run_dir = OUTPUT_BASE / f"run_{datetime.now().strftime('%Y%m%d_%H%M%S')}"
    run_dir.mkdir(parents=True, exist_ok=True)

    if trades.empty:
        print("\nNo simulated trades produced. Nothing to report.")
        (run_dir / "run_info.txt").write_text(
            f"ai={cfg['ai_mode']} step={cfg['step']} symbols={symbols}\n"
            f"result: 0 trades\n", encoding="utf-8")
        return 0

    trades["weekday"] = pd.to_datetime(trades["open_time"]).dt.day_name()
    trades.to_csv(run_dir / "trades.csv", index=False)

    report = attribution.build_report(trades, min_trades_warning=20)
    report["note"] = (
        f"SIMULATED trades. P/L unit = R (1R = entry-to-SL distance), "
        f"cost {cfg['cost_r']}R/trade deducted. ai_mode={cfg['ai_mode']}."
    )
    with open(run_dir / "performance_report.json", "w", encoding="utf-8") as f:
        json.dump(report, f, indent=2, default=str)
    text = attribution.render_text(report)
    (run_dir / "performance_report.txt").write_text(text, encoding="utf-8")
    (run_dir / "run_info.txt").write_text(
        f"ai={cfg['ai_mode']} step={cfg['step']} strength_min={cfg['strength_min']} "
        f"cost_r={cfg['cost_r']} symbols={symbols}\n"
        f"decisions={ {s: v['decisions'] for s, v in stats.items()} }\n",
        encoding="utf-8")

    print()
    print(text)
    print(f"Saved to: {run_dir}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

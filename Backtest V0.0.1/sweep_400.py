# ─────────────────────────────────────────────
#  Backtest / sweep_400.py
#  Experiment harness: SL/TP ATR-multiplier sweep for magic 400
#  (SuperTrend). Patches the class constants per combo and replays the
#  full history through the live engine; appends one stats row per combo
#  to the study CSV so combos can be run one at a time.
#
#  Usage:
#    python sweep_400.py --sl 1.8 --tp 2.4 [--step 4] [--save-trades]
#    python sweep_400.py --summarize
#
#  Output: Data/Backtest/study_400_sltp/
#    sweep_results.csv            one row per (sl, tp) combo
#    trades_sl<sl>_tp<tp>.csv     full trades of a combo (--save-trades)
#    study_report.txt             written by --summarize
# ─────────────────────────────────────────────

import argparse
import sys
from datetime import datetime
from pathlib import Path

import pandas as pd

_HERE = Path(__file__).resolve().parent
_PROJECT_ROOT = _HERE.parent
for extra in (_HERE, _PROJECT_ROOT / "Performance Review V0.0.1"):
    if str(extra) not in sys.path:
        sys.path.insert(0, str(extra))

from backtester import ProxyAI, ReplayAI, SimBroker, run_symbol  # noqa: E402
from data_loader import load_symbol_history                 # noqa: E402
from Strategies.SuperTrendStrategy import SuperTrendStrategy  # noqa: E402

MARKET_DIR = _PROJECT_ROOT / "Data" / "Market Data"
RESULT_DIR = _PROJECT_ROOT / "Data" / "Data Result AI Analysis"
SYMBOLS_FILE = _PROJECT_ROOT / "Data" / "Config" / "Symbols.txt"
STUDY_DIR = _PROJECT_ROOT / "Data" / "Backtest" / "study_400_sltp"
RESULTS_CSV = STUDY_DIR / "sweep_results.csv"
RESULTS_CSV_REPLAY = STUDY_DIR / "sweep_results_replay.csv"


def read_symbols():
    with open(SYMBOLS_FILE, "r", encoding="utf-8") as f:
        return [s.strip() for s in f if s.strip()]


def stats_row(trades: pd.DataFrame) -> dict:
    """Compact stats over the magic-400 subset of one combo's trades."""
    t = trades[trades["magic"] == 400]
    if t.empty:
        return {"trades": 0, "win_rate_pct": 0, "net_r": 0,
                "profit_factor": None, "expectancy": 0, "max_dd": 0}
    wins = t[t["net_profit"] > 0]
    losses = t[t["net_profit"] < 0]
    gross_w = float(wins["net_profit"].sum())
    gross_l = float(losses["net_profit"].sum())
    equity = t.sort_values("close_time")["net_profit"].cumsum()
    return {
        "trades": len(t),
        "win_rate_pct": round(100 * len(wins) / len(t), 1),
        "net_r": round(float(t["net_profit"].sum()), 2),
        "profit_factor": round(gross_w / abs(gross_l), 2) if gross_l < 0 else None,
        "expectancy": round(float(t["net_profit"].mean()), 3),
        "max_dd": round(float((equity.cummax() - equity).max() or 0), 2),
    }


def run_combo(sl: float, tp: float, step: int, save_trades: bool,
              ai_mode: str = "proxy"):
    # Patch the LIVE strategy class for this process only.
    SuperTrendStrategy.SL_ATR_MULTIPLIER = sl
    SuperTrendStrategy.TP_ATR_MULTIPLIER = tp

    broker = SimBroker(cost_r=0.05)
    ai = ReplayAI(RESULT_DIR) if ai_mode == "replay" else ProxyAI()
    quiet = lambda *a, **k: None  # noqa: E731

    for sym in read_symbols():
        history = load_symbol_history(MARKET_DIR, sym)
        if history:
            run_symbol(sym, history, ai, broker, strength_min=50.0,
                       step=step, warmup_bars=64, log=quiet)

    trades = pd.DataFrame(broker.trades)
    if not trades.empty:
        trades["open_time"] = pd.to_datetime(trades["open_time"])
        trades["close_time"] = pd.to_datetime(trades["close_time"])

    row = {"sl_mult": sl, "tp_mult": tp, "step": step,
           "ran_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S")}
    row.update(stats_row(trades))

    STUDY_DIR.mkdir(parents=True, exist_ok=True)
    out_csv = RESULTS_CSV_REPLAY if ai_mode == "replay" else RESULTS_CSV
    header = not out_csv.exists()
    pd.DataFrame([row]).to_csv(out_csv, mode="a", header=header, index=False)

    if save_trades and not trades.empty:
        trades.to_csv(STUDY_DIR / f"trades_sl{sl}_tp{tp}.csv", index=False)

    print(f"[{ai_mode}] sl={sl} tp={tp}: {row['trades']} trades, "
          f"net {row['net_r']}R, PF {row['profit_factor']}, "
          f"win {row['win_rate_pct']}%, maxDD {row['max_dd']}R")


def summarize():
    res = pd.read_csv(RESULTS_CSV).sort_values("net_r", ascending=False)
    lines = [
        "MAGIC 400 SL/TP SWEEP - STUDY REPORT",
        "=" * 50,
        f"Generated: {datetime.now():%Y-%m-%d %H:%M:%S}",
        "All runs: proxy AI, full merged history, cost 0.05R/trade.",
        "Baseline (live values) = sl 1.8 / tp 2.4.",
        "",
        res.to_string(index=False),
        "",
    ]

    # Filter analysis on the baseline combo's saved trades
    base = STUDY_DIR / "trades_sl1.8_tp2.4.csv"
    if base.exists():
        t = pd.read_csv(base, parse_dates=["open_time", "close_time"])
        t = t[t["magic"] == 400].copy()
        t["weekday"] = t["open_time"].dt.day_name()

        def s(sub, label):
            if sub.empty:
                return f"{label:<38} no trades"
            wins = sub[sub["net_profit"] > 0]
            gl = float(sub[sub["net_profit"] < 0]["net_profit"].sum())
            pf = (round(float(wins["net_profit"].sum()) / abs(gl), 2)
                  if gl < 0 else None)
            return (f"{label:<38} {len(sub):>3} trades  "
                    f"net {sub['net_profit'].sum():>7.2f}R  PF {pf}")

        bad_syms = ["EURUSD.a", "XAUUSD.a"]
        lines += [
            "FILTTER ANALYSIS (baseline combo, magic 400 only)",
            "-" * 50,
            s(t, "Baseline (all)"),
            s(t[~t["weekday"].eq("Thursday")], "Excl. Thursday"),
            s(t[~t["symbol"].isin(bad_syms)], "Excl. EURUSD+XAUUSD"),
            s(t[~t["weekday"].eq("Thursday") & ~t["symbol"].isin(bad_syms)],
              "Excl. Thursday + EURUSD/XAUUSD"),
            "",
        ]

    report = "\n".join(lines).replace("FILTTER", "FILTER")
    (STUDY_DIR / "study_report.txt").write_text(report, encoding="utf-8")
    print(report)


def main():
    p = argparse.ArgumentParser(description="Magic-400 SL/TP sweep")
    p.add_argument("--sl", type=float)
    p.add_argument("--tp", type=float)
    p.add_argument("--step", type=int, default=4)
    p.add_argument("--ai", choices=["proxy", "replay"], default="proxy")
    p.add_argument("--save-trades", action="store_true")
    p.add_argument("--summarize", action="store_true")
    args = p.parse_args()

    if args.summarize:
        summarize()
        return 0
    if args.sl is None or args.tp is None:
        p.error("--sl and --tp are required (or use --summarize)")
    run_combo(args.sl, args.tp, args.step, args.save_trades, args.ai)
    return 0


if __name__ == "__main__":
    sys.exit(main())

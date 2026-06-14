# Backtest V0.0.1 — Reference

_Last updated: 2026-06-13_

A **command-line lab tool** (deliberately *not* a pipeline step) that replays
your accumulated market data through the **live, unmodified**
`SynthesisEngine` and strategy classes from `AI Srategy V0.1.7`, with a
simulated broker. Its purpose: make strategy experiments cost minutes and
zero money instead of weeks of live trading.

---

## 1. Files

| Path | Purpose |
|------|---------|
| `Backtest V0.0.1/main.py` | CLI entry point |
| `Backtest V0.0.1/backtester.py` | AI-vote providers, decision loop, simulated broker |
| `Backtest V0.0.1/data_loader.py` | Merges overlapping CSV downloads into continuous history |
| `Backtest V0.0.1/run_backtest.bat` | Double-click launcher (forwards CLI args) |
| `Backtest V0.0.1/Logs/log_YYYY_MM_DD.txt` | Daily run log (mirror of console output) |
| `Data/Config/Backtest.txt` | Defaults for strength filter, cost, step, AI mode |
| `Data/Backtest/run_<timestamp>/` | Per-run output (see §5) |

---

## 2. Running it

```
Backtest V0.0.1\run_backtest.bat                 # all symbols, defaults
Backtest V0.0.1\run_backtest.bat --symbols US500.a
Backtest V0.0.1\run_backtest.bat --ai replay     # use real saved AI analyses
Backtest V0.0.1\run_backtest.bat --step 4        # decide every 4th M15 bar (faster)
```

(or `python main.py …` from inside the folder.)

## 3. Configuration — `Data/Config/Backtest.txt`

| Key | Default | Meaning |
|-----|---------|---------|
| `strength_min` | 50 | Minimum confluence strength to take a signal (mirrors live) |
| `cost_r` | 0.05 | Per-trade cost in R units (spread + commission model) |
| `step` | 1 | Decide every Nth closed M15 bar (4 = hourly decisions, ~4× faster) |
| `warmup_bars` | 64 | M15 bars skipped at the start of the window |
| `ai_mode` | proxy | `proxy` or `replay` (see §4) |

CLI flags `--ai` and `--step` override the file for one run.

## 4. AI-vote sources

The live engine's confluence is driven entirely by per-timeframe AI votes,
so the backtester must supply them:

- **`proxy`** — mechanical stand-in derived from the same indicator columns
  the AI reads: vote BUY when `SuperTrend_Signal == Buy` AND `Close > EMA_50`
  (SELL mirrored), else HOLD; trend bullish/bearish from EMA20/EMA50
  alignment. Covers the **full history window** (~11 weeks of M15).
- **`replay`** — the actual saved DeepSeek analyses from
  `Data/Data Result AI Analysis/` (newest file at or before each decision
  time). Perfect fidelity, but only covers the period since the AI agent
  started saving analyses.

**Comparing the two modes isolates the AI's contribution offline.**

## 5. Output — `Data/Backtest/run_<timestamp>/`

| File | Contents |
|------|----------|
| `trades.csv` | One row per simulated trade: symbol, magic, direction, open/close time, net_profit (R), exit_reason (sl/tp/eod) |
| `performance_report.txt` | Same report format as the live dashboard (per-magic / per-symbol / per-weekday) |
| `performance_report.json` | Machine-readable version |
| `run_info.txt` | The exact settings + decision counts of the run |

**P/L unit is R**: 1R = the entry-to-stop distance of that trade. R-based
results measure strategy quality independent of lot sizing; `cost_r` is
deducted from every trade.

## 6. Fidelity model (honest divergences from live)

| Aspect | Backtest | Live |
|--------|----------|------|
| Decision timing | On **closed** M15 bars only | Every cycle (default 60 s) on the **forming** candle |
| Fill | Next M15 bar's open (no look-ahead) | Market order at decision time |
| Higher-TF data | Completed bars only | Includes the forming HTF candle |
| SL+TP in same bar | SL assumed first (conservative) | Broker order of touch |
| Costs | Flat `cost_r` per trade | Real spread/commission/slippage |
| Intraday lock-in | Not simulated | Operation Check closes at per-magic profit targets |
| Position sizing | 1R per trade | Risk % of balance + margin clamps |

The first row is the important one: the 2026-06-13 study showed magic 400
**profitable under closed-bar discipline** (proxy PF 1.40, replay PF 1.21)
while the same engine lost live (PF 0.70) deciding every 60 s on forming
bars. Aligning live to closed-bar cadence (Clock mode, 15 min) is the
direct actionable conclusion.

## 7. Discipline rules (avoiding self-deception)

- Count every parameter combination you try; the more you try, the higher
  the bar for believing the winner.
- Prefer changes that improve **both** proxy and replay modes.
- A backtest this short (~11 weeks) has not seen a regime change — treat
  positive results as "worth re-testing live carefully", never as proof.
- The window only grows: market-data retention keeps feeding history, so
  re-run monthly for longer windows.

## 8. Limitations / future versions

- Magic 600's AI gate is not simulated (needs per-decision AI agreement —
  replay mode could support it in V0.0.2).
- No forming-HTF-bar synthesis from M15 (fidelity gap vs live).
- No walk-forward parameter optimization harness yet — by design; add only
  with the discipline rules above.

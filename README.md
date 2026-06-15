# AI Trading Agent

A modular, file-driven automated trading pipeline for **MetaTrader 5**, with an
AI analysis layer (DeepSeek), a Tkinter control GUI, a self-hosted technical-
analysis dashboard, performance attribution, and an offline backtester.

> ⚠️ **Risk disclaimer.** This is experimental software for research and
> education Automated trading carries substantial risk of financial loss
> Run it on a demo account first. No warranty of any kind — you are solely
> responsible for any use and any losses. Nothing here is financial advice.
<img width="970" height="796" alt="image" src="https://github.com/user-attachments/assets/fb1873e4-e0c4-42f9-bcd2-8958b846c8d1" />

---

## What it does

A central orchestrator runs a sequence of independent modules every cycle.
Each module reads files produced by the previous one and writes its own —
so modules are decoupled and individually testable.

| Step | Module | Responsibility |
|------|--------|----------------|
| 1 | ScheduleAndTime | Gate the cycle on time window / day / holiday; build market context (incl. economic-calendar news rules) |
| 2 | Gathering Information | Pull OHLC data from MT5 (skips closed markets) |
| 3 | Elaborate CSV | Clean / normalize OHLC |
| 4 | Elaborate Indicator | Compute indicators (SuperTrend, RSI, ADX, ATR, …) |
| 5 | Widget (Self-Hosted) | Flask dashboard at http://127.0.0.1:5000 |
| 6 | AI Agent | DeepSeek multi-timeframe analysis |
| 7 | AI Strategy | Synthesize trade signals across strategies (magic numbers) |
| 8 | Execution | Risk-based position sizing + MT5 order placement |
| 9 | Operation Check | Monitor open positions and daily P&L limits |
| 10 | History Operations | Sync MT5 trade history to consolidated CSVs |
| 11 | Performance Review | Per-strategy attribution (win rate / profit factor / drawdown) |

Plus a **Backtest** lab tool that replays history through the *same* strategy
engine the live pipeline uses.

## Requirements

- **Windows** 10/11 (MetaTrader 5 is Windows-only)
- **Python 3.10–3.12** (3.11 recommended)
- **MetaTrader 5** terminal, installed and logged in to your broker
- A **DeepSeek API key** (only if you run the AI Agent step) — https://platform.deepseek.com/

## Quick start

```bat
setup.bat      :: one-time: installs dependencies
run.bat        :: launches the orchestrator GUI
```

In the GUI: set your symbols / timeframes / risk, enter your DeepSeek key in
the *API Key & Notes* tab, click **Save All Config**, then **Start Pipeline**.

## Configuration

Everything is plain-text under `Data/Config/` and editable from the GUI.
First run: copy `AI AgentV0.1.3/DEEPSEEK_API_KEY.env.example` to
`DEEPSEEK_API_KEY.env` and add your key (or just use the GUI's API tab).

## Documentation

- [`Documentation/ARCHITECTURE.md`](Documentation/ARCHITECTURE.md) — full design, folder layout, data flow, change log
- [`Documentation/USAGE.md`](Documentation/USAGE.md) — running, configuring, migrating
- [`Documentation/GUI_GUIDE.md`](Documentation/GUI_GUIDE.md) — every GUI tab and field
- [`Documentation/TIMEFRAME_GUIDE.md`](Documentation/TIMEFRAME_GUIDE.md) — valid MT5 timeframe codes

## Notes for running

The pipeline generates data under `Data/` (market data, signals, trade
history, reports) and per-module `Logs/` folders. These are **git-ignored** —
a fresh clone contains only code and config templates; the folders are created
on first run.

## License

No license has been specified yet. Until one is added, this is "all rights
reserved" by default — add a `LICENSE` file if you intend others to use it.

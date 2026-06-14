# AI Agent V0.1.12 — Project Architecture

_Last updated: 2026-06-13_

This document describes the layout of the AI Agent trading pipeline. All shared inputs (configuration, market data, signals) and shared outputs (executed/expired operations, daily-limit sentinels) live in a single root `Data/` folder so every module reads and writes from the same location.

For day-to-day instructions on **how to run, configure, and migrate** this project, see [`USAGE.md`](USAGE.md). This file is the engineering reference; `USAGE.md` is the user manual.

---

## 1. High-Level Overview

The project is a multi-stage automated trading pipeline orchestrated by a central script (`Main Orchestrator/mainOrchestrator.py`) that runs each module sequentially on a configurable interval. The orchestrator ships with a **Tkinter GUI** (default) and a **CLI mode** (`--no-gui`) for headless runs.

### Pipeline stages

| Step | Module                        | Responsibility |
|------|-------------------------------|----------------|
| **1**| **ScheduleAndTime V0.0.1**    | **Gate cycle on time window / day / holiday; exit 1 to stop the cycle** |
| 2    | Gathering Information V0.1.3  | Pull raw market data from MT5 (and news feeds) |
| 3    | Elaborate CSV V0.1.3          | Clean and normalize OHLC data into CSV form |
| 4    | Elaborate Indicator V0.0.1    | Compute technical indicators (SuperTrend, RSI, …) |
| 5    | Widget V0.0.1                 | Self-hosted Flask dashboard (http://127.0.0.1:5000) |
| 6    | AI Agent V0.1.3               | Run AI analysis on the prepared data |
| 7    | AI Strategy V0.1.7            | Synthesize trade signals across strategies |
| 8    | Execution V 0.1.6             | Execute approved signals on MT5 |
| 9    | Operation Check V0.1.4        | Monitor open positions and daily P&L limits |
| 10   | History Operations            | Sync MT5 trade history (deals + orders) to consolidated CSVs |
| 11   | Performance Review V0.0.1     | Per-strategy attribution: win rate / profit factor / drawdown per magic, symbol, weekday |

The Main Orchestrator runs these in order and loops on a fixed interval (`RUN_INTERVAL`) or fixed clock minutes (`USE_CLOCK_SCHEDULE`), both editable from the GUI's *Main Orchestrator* tab.

**Note — Step 4 is non-blocking.** The Widget step is a *launcher*: it ensures the Flask dashboard process is running on port 5000 and returns immediately. The dashboard itself lives in a detached background process that survives across orchestrator cycles. See §8.

---

## 2. Final Folder Layout

```
AI Agent V0.1.12/
│
├── Main Orchestrator/
│   ├── mainOrchestrator.py        # Tkinter GUI + scheduler + step runner
│   └── Logs/                      # orchestrator_YYYY-MM-DD.log
│
├── ScheduleAndTime V0.0.1/        # ─── NEW (V0.1.9) ───  Step 1 - cycle gate
│   ├── main.py                    # Pipeline-step entry (exit 0 allow / 1 halt)
│   ├── scheduler.py               # Pure decision logic
│   ├── scheduleandtime.md         # Full file-format reference
│   └── Logs/                      # log_YYYY_MM_DD.txt
│
├── Gathering InformationV0.1.3/
│   ├── main.py
│   ├── mt5_client.py              # MT5 OHLC fetcher (+ retention pruning)
│   ├── news_client.py             # News API client
│   └── Logs/
│
├── Elaborate CSV V0.1.3/
│   ├── main.py
│   ├── elaborateCSV.py
│   ├── CSVProcessor.py
│   └── Logs/
│
├── Elaborate Indicator V0.0.1/
│   ├── main.py
│   ├── elaborate_indicator_super_trend.py
│   └── Logs/
│
├── Widget V0.0.1/                 # ─── NEW (V0.1.9) ───
│   ├── main.py                    # Orchestrator-step launcher (detached spawn + exit)
│   ├── run_dashboard.py           # Foreground Flask entry point
│   ├── run_widget.bat             # Manual launcher (--status / --stop / --foreground)
│   ├── requirements.txt           # Per-module deps (rolled into root requirements.txt)
│   ├── widget_state.json          # Auto-created: {pid, host, port}
│   ├── Indicators/                # RSI, MACD, ADX, Stochastic, pivots, etc.
│   └── webapp/
│       ├── app.py                 # Flask app
│       ├── data.py                # CSV-backed OHLC loader
│       ├── static/style.css
│       └── templates/
│           ├── dashboard.html
│           └── _gauge.svg
│
├── AI AgentV0.1.3/
│   ├── main.py
│   ├── agent.py
│   ├── DEEPSEEK_API_KEY.env       # API credentials (NOT committed)
│   └── Logs/
│
├── AI Srategy V0.1.7/
│   ├── main.py
│   ├── synthesis_engine.py
│   ├── Strategies/
│   │   ├── trend_follower.py      # Magic 100
│   │   ├── mean_reversion.py      # Magic 200
│   │   ├── breakout_hunter.py     # Magic 300
│   │   ├── SuperTrendStrategy.py  # Magic 400
│   │   └── GapFillStrategy.py     # Magic 500
│   └── Logs/
│
├── Execution V 0.1.6/
│   ├── main.py                    # Reads signals + Risk.txt, sends MT5 orders
│   ├── TradeExecutor.py           # Dynamic lot sizing + order_send wrapper
│   ├── DailyLimitChecker.py
│   ├── FileArchiver.py
│   └── Logs/
│
├── Operation Check V0.1.4/
│   ├── main.py
│   ├── OperationsCheck.py
│   ├── DataSyncManager.py
│   └── Logs/
│
├── History Operations/            # ─── Step 10 - MT5 trade-history sync ───
│   ├── main.py
│   ├── history_client.py          # Deals/orders fetch + consolidation
│   └── Logs/
│
├── Performance Review V0.0.1/     # ─── Step 11 - per-strategy attribution ───
│   ├── main.py
│   ├── attribution.py             # Deals -> closed trades -> stat tables
│   └── Logs/
│
├── Backtest V0.0.1/               # ─── LAB TOOL (not a pipeline step) ───
│   ├── main.py                    # CLI entry (run_backtest.bat)
│   ├── backtester.py              # AI providers + sim broker + replay loop
│   ├── data_loader.py             # Merge CSV downloads into history
│   ├── run_backtest.bat
│   ├── backtest.md                # Full reference
│   └── Logs/
│
├── Data/                          # ─── SHARED DATA ROOT ───
│   ├── Config/                    # All configuration files
│   │   ├── Note.txt
│   │   ├── Symbols.txt
│   │   ├── Timeframe.txt
│   │   ├── TimeFrameCount.txt
│   │   ├── TakeStop.txt
│   │   ├── ConfigOperationCheck.txt
│   │   ├── RetentionLimit.txt     # CSV retention per symbol/TF
│   │   ├── Risk.txt               # Position sizing policy
│   │   ├── ScheduleAndTime.txt    # Cycle gate + market-context rules
│   │   ├── ScheduleAndTime.state.txt  # Auto-written by Step 1 each cycle
│   │   ├── MarketStatus.txt       # Closed-market skip (Gathering)
│   │   ├── AIConfig.txt           # AI Agent model/tokens/budget/MTF
│   │   ├── StrategyLab.txt        # Magic-600 AI gate settings
│   │   ├── HistoryOperations.txt  # Trade-history sync settings
│   │   ├── PerformanceReview.txt  # Attribution refresh/threshold
│   │   └── Backtest.txt           # Backtester defaults
│   ├── Data Result AI Analysis/   # Per-symbol/per-timeframe AI outputs
│   │   └── {SYMBOL}/{TF}/analysis_*.txt
│   ├── Market Data/               # Raw OHLC CSVs
│   ├── TimeAndSchedule/           # market_context.json + calendar cache
│   │   ├── calendar_cache.json
│   │   └── DD_MM_YYYY/{market_context.json, context_log.jsonl}
│   ├── History Operations/        # deals_history.csv + orders_history.csv
│   ├── Performance Review/        # performance_report.{json,txt}
│   ├── Backtest/                  # run_<timestamp>/ outputs (lab tool)
│   ├── Operations/                # Pending signals (per dated subfolder)
│   ├── OperationsDone/            # Successfully executed signals
│   ├── OperationsOld/             # Expired / stale signals
│   └── OperationTarget/           # Daily-limit sentinel files
│       └── DD_MM_YYYY/
│           ├── TargetReached_DailyLossLimit_HH_MM_SS.txt
│           ├── TargetReached_DailyProfitLimit_HH_MM_SS.txt
│           └── TargetReached_Super-{MAGIC}_HH_MM_SS.txt
│
├── Logs/                          # Project-level orchestrator logs
├── Documentation/                 # ← this folder
│   ├── ARCHITECTURE.md            # This file
│   ├── TIMEFRAME_GUIDE.md         # Valid MT5 codes, freshness rules, format spec
│   ├── USAGE.md                   # User-facing how-to guide (NEW in V0.1.9)
│   └── GUI_GUIDE.md               # Tab-by-tab GUI manual (NEW in V0.1.9)
│
├── requirements.txt
├── setup.bat                      # NEW (V0.1.9) — one-shot dependency install
├── run.bat                        # NEW (V0.1.9) — launches the orchestrator GUI
└── import module.py
```

---

## 3. Configuration File Specifications

All configuration files live in **`Data/Config/`**. They are plain UTF-8 text and are read by the modules at runtime. Every one of them can be edited from the orchestrator GUI — manual file editing is supported but rarely necessary.

### 3.1 `Symbols.txt`
**Purpose:** Whitelist of tradable instruments. Every module that ingests or executes signals filters by this list.
**Format:** one MT5 symbol per line. Empty lines ignored.
**GUI tab:** *Symbols & Timeframes* → left panel.
**Example:**
```
EURUSD.a
US30.a
XAUUSD.a
USTEC.a
US500.a
```

### 3.2 `Timeframe.txt`
**Purpose:** Active chart periods. The Execution module also derives the *shortest* timeframe from this list as its freshness gate.
**Format:** one MT5 timeframe code per line. Supported codes span `M1`–`M30`, `H1`–`H12`, `D1`, `W1`, `MN`. `H5` is **not** a valid MT5 period — use `H4` or `H6`.
**Full reference:** see [`TIMEFRAME_GUIDE.md`](TIMEFRAME_GUIDE.md).
**GUI tab:** *Symbols & Timeframes* → middle panel (checkboxes).
**Example:**
```
MN
W1
D1
H4
H1
M30
M15
M5
M1
```

### 3.3 `TimeFrameCount.txt`
**Purpose:** Number of historical bars to download per fetch in the Gathering step.
**Format:** single integer on line 1.
**GUI tab:** *Symbols & Timeframes* → middle panel (text field).
**Example:** `5000`

### 3.4 `TakeStop.txt`
**Purpose:** Default Stop Loss / Take Profit toggles for strategies that don't define their own.
**Format:** `key=value` per line. Blank value means *disabled*.
**GUI tab:** *Risk & Operation Check* → top section.
**Example:**
```
StopLoss=
TakeProfit=1
```

### 3.5 `ConfigOperationCheck.txt`
**Purpose:** Drives the position-monitoring logic in `OperationsCheck.py` — which strategies to watch, per-strategy profit targets, and daily P&L caps.
**Format:** `key = value` per line. Comma-separated lists for multi-valued keys.
**GUI tab:** *Risk & Operation Check* → bottom section.

**Recognized keys:**

| Key | Type | Meaning |
|-----|------|---------|
| `active_magic_numbers` | comma-list of ints | Strategies whose positions should be monitored |
| `MAX profit 100` … `MAX profit 500` | float (%) | Per-magic profit target (% of account balance) at which a position is locked in |
| `MAX Profit per Day` | float (%) | Account-wide daily profit cap — writes the global halt sentinel when reached |
| `MAX Loss per Day` | float (%) | Account-wide daily loss cap — writes the global halt sentinel when reached |

**Example:**
```
active_magic_numbers = 100, 200, 300, 400, 500
MAX profit 100 = 6
MAX profit 200 = 6
MAX profit 300 = 6
MAX profit 400 = 6
MAX profit 500 = 6
MAX Profit per Day= 10
MAX Loss per Day= 10
```

### 3.6 `RetentionLimit.txt` (NEW V0.1.9)
**Purpose:** Cap the number of CSV files kept in each `Data/Market Data/<symbol>/<TF>/` folder. After every Gathering cycle, files exceeding this count are deleted oldest-first.
**Format:** single integer on line 1. `0` (or empty) = keep all files.
**GUI tab:** *Symbols & Timeframes* → right panel.
**Implementation:** `Gathering InformationV0.1.3/mt5_client.py::_enforce_retention()` runs on **every** cycle (not just when a new file is written) so long-period CSVs like H4/D1 actually get pruned between candle rollovers.
**Example:** `10`

### 3.7 `Risk.txt` (NEW V0.1.9)
**Purpose:** Position-sizing policy used by `Execution V 0.1.6/TradeExecutor.py`. Replaces the legacy hard-coded `lot = volume_min` behavior with a dynamic, risk-adjusted calculation.
**Format:** three `key=value` lines.
**GUI tab:** *Risk Sizing*.

| Key | Values | Meaning |
|-----|--------|---------|
| `mode` | `percent` \| `money` \| `min` | Sizing strategy |
| `value` | float | % of balance (when mode=percent) or fixed currency amount (when mode=money) |
| `max_lot` | float | Optional cap on the computed lot. `0` = unlimited |

**Sizing formula** (when mode is `percent` or `money`):
```
risk_amount   = balance * value/100      (percent mode)
              = value                    (money mode)
risk_per_lot  = (|entry - sl| / trade_tick_size) * trade_tick_value
lot_raw       = risk_amount / risk_per_lot
lot           = floor(lot_raw / volume_step) * volume_step
lot           = clamp(lot, volume_min, volume_max)
lot           = min(lot, max_lot)        if max_lot > 0
```

**Crucial safety rule:** if the computed `lot` is below the broker's `volume_min` it is **bumped up to `volume_min`** instead of failing — the trade still executes (will risk slightly more than configured on that single trade).

**Fallback:** if `Risk.txt` is missing/invalid, or any required MT5 metadata is missing (no balance, bad tick info, etc.), the executor reverts to `lot = volume_min` and logs a warning. No signal is ever silently dropped.

**Example:**
```
mode=percent
value=2.0
max_lot=0.0
```

### 3.8 `ScheduleAndTime.txt` (NEW V0.1.9)
**Purpose:** Cycle-gating policy consumed by Step 1 (`ScheduleAndTime V0.0.1`). Determines whether the pipeline runs each cycle based on time-of-day window, day of week, and a holiday list.
**Format:** seven `key=value` lines.
**GUI tab:** *Schedule & Time*.
**Companion file:** `ScheduleAndTime.state.txt` — auto-written every cycle with `last_check`, `tz`, `in_window`, `reason`, `action`. Surfaced read-only in the GUI's status panel.

| Key | Type | Default | Meaning |
|-----|------|---------|---------|
| `enabled` | bool | `true` | When false, the step always allows the cycle (no-op). |
| `window_start` / `window_end` | `HH:MM` | `00:00` / `23:59` | Trading window. If start > end, the window wraps midnight. |
| `timezone` | enum | `local` | `local` / `utc` / `broker`. Broker mode reads MT5 server time; falls back to local with a warning if MT5 isn't reachable. |
| `allowed_days` | int list | `0,1,2,3,4,5,6` | Mon=0 … Sun=6. |
| `holidays` | date list | *(empty)* | Comma- or semicolon-separated `YYYY-MM-DD`. |
| `out_of_window_action` | enum | `halt` | `halt` = exit 1 (orchestrator stops the cycle). `note` = exit 0 (advisory; pipeline continues). |

**Fallback discipline:** missing file or any malformed field falls back to defaults silently. A bad config can never lock the pipeline out of trading.

**Full reference:** [`ScheduleAndTime V0.0.1/scheduleandtime.md`](../ScheduleAndTime%20V0.0.1/scheduleandtime.md).

**Example — Mon-Fri, London + NY overlap, halt outside window:**
```
enabled = true
window_start = 13:00
window_end   = 17:00
timezone     = utc
allowed_days = 0,1,2,3,4
holidays     =
out_of_window_action = halt
```

### 3.9 `Note.txt`
**Purpose:** Human-readable cheat-sheet describing the other config files. Not parsed by any module.
**GUI tab:** *API Key & Notes* → bottom panel.

### 3.10 `DEEPSEEK_API_KEY.env` (in `AI AgentV0.1.3/`)
**Purpose:** API credentials for the AI provider. Loaded via `python-dotenv`.
**GUI tab:** *API Key & Notes* → top panel (masked, with show toggle).
**Note:** the project ships an empty placeholder. Never commit a real key to source control.

### 3.11 Newer config files — quick reference

Added incrementally after the V0.1.9 baseline; all follow the same flat
`key = value` convention with silent field-level fallbacks.

| File | Consumed by | Keys (defaults) |
|------|-------------|-----------------|
| `MarketStatus.txt` | Gathering (Step 2) | `skip_closed_markets` (true), `max_stale_minutes` (10) — skip symbols whose last tick lags the freshest tick |
| `AIConfig.txt` | AI Agent (Step 6) | `model` (deepseek-reasoner), `temperature` (0), `max_tokens` (4000), `daily_token_budget` (200000, 0=unlimited), `multi_timeframe` (true), `mtf_timeframes` (D1, H4, H1) |
| `StrategyLab.txt` | AI Strategy (Step 7) | `magic600_enabled` (true), `magic600_source_magic` (400), `magic600_timeframes` (M15, H1), `magic600_min_agreement` (1) |
| `HistoryOperations.txt` | History Operations (Step 10) | `lookback_days` (30), `refresh_minutes` (15), `download_deals` (true), `download_orders` (true) |
| `PerformanceReview.txt` | Performance Review (Step 11) | `refresh_minutes` (60), `min_trades_warning` (20) |
| `Backtest.txt` | Backtester (lab tool) | `strength_min` (50), `cost_r` (0.05), `step` (1), `warmup_bars` (64), `ai_mode` (proxy) |

Full per-module references: [`scheduleandtime.md`](../ScheduleAndTime%20V0.0.1/scheduleandtime.md) and [`backtest.md`](../Backtest%20V0.0.1/backtest.md).

### 3.12 `requirements.txt` (project root)
**Purpose:** Python dependencies for the whole pipeline.
**Contents:** `MetaTrader5`, `pandas`, `numpy`, `requests`, `python-dotenv`, `openai`, `Flask`.
**Heads-up:** the package is `python-dotenv`, **not** `dotenv` (the latter is an unrelated stub that does not provide `from dotenv import load_dotenv`). `setup.bat` evicts the bad stub automatically if present.

---

## 4. Strategy Identifiers (Magic Numbers)

| Magic | Strategy        | File |
|-------|-----------------|------|
| 100   | Trend Follower  | `AI Srategy V0.1.7/Strategies/trend_follower.py` |
| 200   | Mean Reversion  | `AI Srategy V0.1.7/Strategies/mean_reversion.py` |
| 300   | Breakout Hunter | `AI Srategy V0.1.7/Strategies/breakout_hunter.py` |
| 400   | SuperTrend      | `AI Srategy V0.1.7/Strategies/SuperTrendStrategy.py` |
| 500   | Gap Fill        | `AI Srategy V0.1.7/Strategies/GapFillStrategy.py` |

These integers are passed through every layer (signal file → executor → MT5 order) so each open position can be traced back to the strategy that produced it. `Execution V 0.1.6/main.py` filters by `STRATEGY_SELECTION` and `Operation Check V0.1.4` filters by `active_magic_numbers` from `ConfigOperationCheck.txt`.

---

## 5. Data Flow — Signals & Sentinels

### 5.1 Signal flow (a trade)
```
AI Strategy ──writes──▶ Data/Operations/DD_MM_YYYY/*.txt
                              │
                              ▼
Execution V 0.1.6 ──reads──▶ parse + freshness check + limit check
                              │   + risk-based lot sizing (Risk.txt)
                              │
            ┌─────────────────┼─────────────────┐
            ▼                 ▼                 ▼
   Data/OperationsDone/   Data/OperationsOld/  retry sidecar
       (executed)         (stale, expired)    (.retry counter)
```

### 5.2 Sentinel flow (daily limits)
```
Operation Check V0.1.4
  └─ OperationsCheck.py
       │ writes when target/limit hit:
       ▼
Data/OperationTarget/DD_MM_YYYY/
  ├── TargetReached_DailyLossLimit_HH_MM_SS.txt    (global halt)
  ├── TargetReached_DailyProfitLimit_HH_MM_SS.txt  (global halt)
  └── TargetReached_Super-{MAGIC}_HH_MM_SS.txt     (per-strategy halt)
       │
       ▼ read at start of every cycle
Execution V 0.1.6
  └─ DailyLimitChecker.py
       ├─ global sentinel → skip entire cycle
       └─ per-magic sentinel → skip only matching signals
```

The **mere presence** of a file is the signal — content is informational only and the timestamp suffix in the filename is irrelevant to the gate.

---

## 6. The Orchestrator GUI

`Main Orchestrator/mainOrchestrator.py` opens a Tkinter window by default. The GUI is the recommended way to run the project; the legacy CLI mode is preserved via `python mainOrchestrator.py --no-gui`.

### 6.1 Main window — five tabs

| Tab | Edits |
|-----|-------|
| **Symbols & Timeframes** | `Symbols.txt`, `Timeframe.txt`, `TimeFrameCount.txt`, `RetentionLimit.txt` |
| **Risk & Operation Check** | `TakeStop.txt`, `ConfigOperationCheck.txt` (magic numbers + per-magic MAX profit rows + MAX Profit/Loss per Day) |
| **Risk Sizing** | `Risk.txt` (mode radio, value, max-lot cap) |
| **Schedule & Time** | `ScheduleAndTime.txt` (master toggle, trading window, timezone, days, holidays, action) + read-only status panel for `ScheduleAndTime.state.txt` |
| **Main Orchestrator** | Interval-vs-Clock mode, schedule values, per-step checklist (now 11 rows, Steps 1-11) |
| **API Key & Notes** | `DEEPSEEK_API_KEY.env` (masked) + `Note.txt` |

Bottom action bar: **Save All Config**, **Reload from Disk**, **Start Pipeline**, **Stop**, **Clear Log**, **Show Log Window**.

### 6.2 Detached log window (Toplevel)

The execution log lives in its own OS window (`tk.Toplevel`) instead of being embedded in the main window. This means:

- **Movable / resizable**: can be placed on a different monitor without obscuring the control panel.
- **Always-on-top toggle**: pin over MT5 / a chart for live monitoring.
- **Bounded buffer**: 10 000 lines max (rolling), so an all-day session has flat memory use.
- **Batched updates**: at most 500 lines inserted per tick (every 150 ms) to keep the UI snappy during bursts.

**Async streaming model** — the pipeline runs in a background `threading.Thread`; log messages are pushed to a `queue.Queue` via `put_nowait` (non-blocking). The Tk main loop polls the queue every 150 ms and writes to the Toplevel's `ScrolledText`. The runner thread is **never** gated by GUI rendering.

### 6.3 Start / Stop semantics

- **Start**: GUI saves config first (so every sub-module sees current values), then spawns the runner thread. Sub-modules launch as subprocesses; their stdout is line-streamed into the log queue.
- **Stop**: sets a `threading.Event`; the runner finishes the current step (terminating the active subprocess) and exits the loop. The orchestrator status switches `Running → Stopping… → Idle`.
- **Window close**: confirmation prompt if the runner is still alive; pipeline is stopped before the window is destroyed.

---

## 7. Risk-Based Position Sizing (Execution V 0.1.6)

`TradeExecutor.py` no longer hard-codes the minimum lot. On every `execute_market_order`:

1. Reads `Risk.txt` (already loaded into the executor by `main.py`).
2. Pulls `mt5.account_info()` (balance) and `mt5.symbol_info(symbol)` (`trade_tick_value`, `trade_tick_size`, `volume_step`, `volume_min`, `volume_max`).
3. Calls `_compute_lot_size(symbol, entry, sl, info)`.
4. Logs every input and the resulting lot with the `[SIZING]` tag for auditability.

Mode `min` (or any computation error) reproduces the pre-V0.1.9 behavior (`lot = volume_min`). See §3.7 for the formula and safety rules.

---

## 8. Widget V0.0.1 — Self-Hosted Technical Analysis Dashboard

A Flask-served dashboard inspired by the investing.com Technical-Analysis page. Pulls OHLC from the same CSVs the rest of the pipeline reads, computes 12 indicators + 6 MA periods + 5 pivot families, and renders gauges + verdicts (Strong Buy / Buy / Neutral / Sell / Strong Sell) per symbol and timeframe.

### 8.1 Architecture

```
Widget V0.0.1/
├── main.py          ← Orchestrator step 4: launcher (non-blocking)
├── run_dashboard.py ← Foreground Flask entry point (binds 127.0.0.1:5000)
├── webapp/
│   ├── app.py       ← Flask routes (/, /api/analysis, /healthz)
│   ├── data.py      ← Latest-CSV loader; case-insensitive on column names
│   └── templates/   ← dashboard.html, _gauge.svg
└── Indicators/      ← Same package layout as the upstream reference:
    basic / momentum / trend / volatility / pivots / aggregate
```

### 8.2 How step 4 stays non-blocking

The orchestrator runs each step synchronously and waits for the subprocess to exit. A Flask server runs forever, so it can't be invoked directly. Instead, `Widget V0.0.1/main.py`:

1. Checks if `127.0.0.1:5000` is already listening → log `Widget already running…` and exit 0.
2. If not, spawns `run_dashboard.py` with `DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP | CREATE_NO_WINDOW`, using `pythonw.exe` when available. Records `{pid, host, port}` to `widget_state.json`.
3. Waits up to 12 s for the port to respond, logs the URL, and exits 0.

Subsequent cycles are near-instant no-ops. The Flask process survives orchestrator stops/restarts; it dies only on `--stop`, manual taskkill, or PC shutdown.

### 8.3 Data source

`webapp/data.py` reads the **latest** CSV in `Data/Market Data/{symbol}/{TF}/` (alphabetic sort == chronological, since filenames embed `YYYYMMDD_HHMMSS`). The loader is **case-insensitive on column names** to handle both step 1's lowercase output (`time, open, high, low, close, …`) and step 2/3's Title-case output (`time, Open, High, Low, Close, SMA_20, RSI, …`).

### 8.4 Manual control — `run_widget.bat`

| Command | Effect |
|---------|--------|
| `run_widget.bat` | Ensure server up; exit (orchestrator-style) |
| `run_widget.bat --status` | Print whether port 5000 is listening + recorded PID |
| `run_widget.bat --stop` | `taskkill` the recorded PID and clear `widget_state.json` |
| `run_widget.bat --foreground` | Run Flask in this console window — useful for debugging startup |

---

## 9. Migration & Bootstrap — `setup.bat` / `run.bat`

The project root now ships two convenience launchers:

### 9.1 `setup.bat`
Run **once** per machine after copying the folder. It:

1. Verifies Python is on PATH.
2. **Sanitizes the TLS environment** — clears `SSL_CERT_FILE`, `REQUESTS_CA_BUNDLE`, `CURL_CA_BUNDLE`, `PIP_CERT` for the current shell, then re-points `PIP_CERT` at this Python's installed `certifi` bundle. This protects against stale env vars from a deleted virtualenv (a common pip-install-failure cause).
3. Runs every `pip` command with `--isolated` so any rogue `%APPDATA%\pip\pip.ini` is also ignored.
4. **Uninstalls the legacy `dotenv` stub** (PyPI ships two confusingly-named packages; only `python-dotenv` provides `from dotenv import load_dotenv`).
5. Installs `requirements.txt`.
6. **Verifies** `from dotenv import load_dotenv` actually works before exiting — guarantees Step 5 will find the module.

### 9.2 `run.bat`
Launches `Main Orchestrator/mainOrchestrator.py`; forwards any extra args (e.g. `run.bat --no-gui` for headless mode).

### 9.3 Portability notes

- All internal paths are computed via `Path(__file__).resolve().parent` and `find_project_root()`, so the project can be moved to any folder.
- `Data/Config/*.txt`, `Data/Market Data/`, `Data/Operations/`, and `DEEPSEEK_API_KEY.env` are referenced **relatively**, never with absolute paths.
- A new machine receiving a copy of the folder needs only: Python 3.10+ installed, MetaTrader 5 terminal installed, and one run of `setup.bat`.

---

## 10. Logging

Every module writes its own daily log file under its own `Logs/` subfolder:
- `Logs/YYYY-MM-DD.txt` (Operation Check, AI Agent style)
- `Logs/log_YYYY_MM_DD.txt` (Execution style)
- `Logs/orchestrator_YYYY-MM-DD.log` (Main Orchestrator)
- `Widget V0.0.1/Logs/dashboard_YYYY-MM-DD.log` (Flask request log)
- `Widget V0.0.1/Logs/widget_step_YYYY-MM-DD.log` (Step 4 launcher log)

The project-level `Logs/` folder at the root contains a single shared log used by ad-hoc utilities. **Module-local `Logs/` folders are intentional — they were preserved during the data consolidation.**

---

## 11. Architecture Change Log

### 2026-06-13 — Strategy parameters externalized
- **New config — `Data/Config/StrategyParams.txt`**: per-strategy tunables, keys prefixed by magic number. First consumer: SuperTrendStrategy reads `400_sl_atr_multiplier` / `400_tp_atr_multiplier` at process start (falls back to the built-in 1.8/2.4 when the file is missing). Live picks up edits on the next cycle; the backtester reads them per run; `sweep_400.py` still overrides in-memory per combo. Future sweeps → parameter changes are config edits, never code edits. Shipped with current live values (no behavior change); the 2026-06-13 study's candidate values are documented in the file's comments.

### 2026-06-13 — Scheduling persisted (Clock/15 default) + magic-400 SL/TP study
- **New config — `Data/Config/Scheduler.txt`** (`scheduling_mode`, `clock_minutes`, `interval_seconds`): the Main Orchestrator tab's scheduling mode now persists across restarts and is honored by both GUI and `--no-gui` mode (previously GUI-session-only — auto-start after reboot silently reverted to Interval/60s). **Shipped default changed to Clock/15 min** per the closed-bar backtest finding.
- **New lab harness — `Backtest V0.0.1/sweep_400.py`**: SL/TP ATR-multiplier sweep for SuperTrend (patches the live class per combo; one stats row per run; `--ai proxy|replay`; `--summarize` writes `Data/Backtest/study_400_sltp/study_report.txt`).
- **Study result**: live baseline (SL 1.8 / TP 2.4) was the worst cell in the grid in both AI modes (proxy PF 1.40, replay 1.21). Best candidates improved in BOTH modes: SL 1.8/TP 1.8 (proxy PF 1.85, replay 2.30, lowest drawdown) and SL 1.2/TP 3.6 (proxy PF 2.35, replay 2.66, low win rate). Filter analysis: excluding Thursday and EURUSD/XAUUSD lifts baseline PF 1.40 → 1.69. Constants unchanged in live code pending decision; magic 400 remains paused.

### 2026-06-13 — Backtester (lab tool) + magic 400 paused live
- **New module — `Backtest V0.0.1/`** (CLI lab tool, NOT a pipeline step; run via `run_backtest.bat`). Replays merged `Data/Market Data` history through the **live, unmodified** `SynthesisEngine` + strategy classes with a simulated broker: decisions on closed M15 bars, fills at next bar open (no look-ahead), SL-first when SL+TP hit in one bar, P/L in R units with configurable per-trade cost (`Data/Config/Backtest.txt`). Reports through the same `attribution.py` as the dashboard; output under `Data/Backtest/run_<ts>/`.
- **Two AI-vote sources**: `proxy` (mechanical votes from SuperTrend+EMA50 columns; full ~11-week window) and `replay` (the real saved analyses from `Data Result AI Analysis`; window limited to live period). Comparing the two isolates the AI's contribution offline.
- **Magic 400 paused live** (`STRATEGY_SELECTION` in Execution, dated comment explains how to re-enable) pending diagnosis — first backtests show 400 *profitable* under closed-bar discipline (proxy PF 1.40 / 87 trades; replay PF 1.21 / 27 trades) vs PF 0.70 live, pointing at forming-bar/over-trading effects rather than the strategy core.

### 2026-06-12 — Performance Review page in the Widget dashboard
- The Widget (http://127.0.0.1:5000) is now two pages with a shared top nav: **Technical Analysis** (unchanged, at `/`) and **Performance Review** (new, at `/performance`).
- New Flask routes: `/performance` (page) and `/api/performance` (serves `Data/Performance Review/performance_report.json` + file mtime). Friendly empty-state when no report exists yet.
- The page shows summary cards (closed trades, total net P/L colored green/red, trade window) and four tables — by strategy, by symbol, by strategy×symbol, by weekday — with profit-factor/net coloring and LOW SAMPLE badges. Auto-refreshes every 60 s.

### 2026-06-12 — Performance Review (Step 11) + Magic 600 "AI SuperTrend"
- **New module — `Performance Review V0.0.1/`** (Step 11): reads `Data/History Operations/deals_history.csv`, groups deals by `position_id` into closed trades (profit + commission + swap + fee), and writes `Data/Performance Review/performance_report.{json,txt}` with per-magic / per-symbol / per-magic×symbol / per-weekday stats: trades, win rate, net P/L, profit factor, expectancy, max drawdown. Rows under `min_trades_warning` (default 20) are flagged `low_sample`. Freshness-gated (`Data/Config/PerformanceReview.txt`, default 60 min, re-runs when new deals arrive). Always exits 0.
- **New strategy — magic 600 "AI SuperTrend"** (`Data/Config/StrategyLab.txt`): when the synthesis engine selects the source strategy (default 400) and at least `magic600_min_agreement` of the configured AI timeframes (`M15, H1`) agree with the direction, AI Strategy writes a second operation file (`*_AI600.txt`) with magic 600 — same entry/SL/TP. Runs in parallel with 400 so Performance Review measures the AI's contribution as the delta between the two. Note: agreed signals carry double exposure (two positions on the symbol).
- Magic 600 registered downstream: Execution `STRATEGY_SELECTION` + name map; `ConfigOperationCheck.txt` `active_magic_numbers` + `MAX profit 600`. Market-context restrictions apply to 600 like any other magic (it is NOT in `rule_a_gap_magics`, so it's correctly blocked during the Monday gap window).

### 2026-06-11 — Auto-start at Windows logon
- New panel in the *Main Orchestrator* tab: installs/removes `AI_Trading_Agent_AutoStart.bat` in the user's Startup folder (no admin rights). Configurable boot delay (default 60 s) and mode: GUI (`--autostart` — auto-presses Start 5 s after the window opens) or headless (`--no-gui`).
- New CLI flag `--autostart` in `mainOrchestrator.py`. The Startup file itself is the state — the GUI checkbox reflects its existence on Reload.

### 2026-06-11 — History Operations module (Step 10)
- **New module — `History Operations/`**: appended as Step 10 (after Operation Check). Downloads the MT5 account's trade history and maintains two consolidated CSVs in `Data/History Operations/`: `deals_history.csv` (fills with P/L, commission, swap, magic) and `orders_history.csv` (full order lifecycle).
- **Consolidation model**: each run fetches from (newest stored record − 7-day overlap) to now, merges into the existing CSV and dedupes on `ticket` — files only grow with new operations. First run backfills `lookback_days` (default 30).
- **Config — `Data/Config/HistoryOperations.txt`**: `lookback_days`, `refresh_minutes` (skip when synced recently; default 15), `download_deals`, `download_orders`.
- **Discipline**: always exits 0 — history sync is observational and never aborts the cycle; MT5 failures are logged and retried next cycle.
- Tab rename: GUI tab "Scheduling & Steps" → "Main Orchestrator" (label only; contents unchanged).

### 2026-06-11 — AI Agent upgrades + closed-market skip
- **Model switch**: AI Agent default model is now `deepseek-reasoner` (was `deepseek-chat`). Model, temperature, and max_tokens are read from the new `Data/Config/AIConfig.txt` and editable in the GUI's new **AI Agent** tab.
- **Multi-timeframe context**: every per-timeframe analysis prompt now carries a higher-timeframe snapshot block (latest Close/SMA200/EMA20/EMA50/RSI/ADX/ATR/SuperTrend from configurable TFs, default D1+H4+H1) plus an explicit alignment instruction. Output schema unchanged — AI Strategy continues to read per-TF analysis files.
- **Token-budget guard**: `daily_token_budget` in AIConfig.txt (default 200 000; 0 = unlimited). Usage persists across cycles in `AI AgentV0.1.3/token_usage.json`, resets daily, and analysis stops for the day when the budget is hit. Per-call usage is logged; the GUI shows "Tokens used today".
- **Closed-market skip** (`Data/Config/MarketStatus.txt`, GUI: *Symbols & Timeframes* tab): Gathering compares each symbol's last tick against the freshest tick across all symbols (broker-clock-safe). Symbols lagging by more than `max_stale_minutes` are skipped for the whole cycle — e.g. index CFDs overnight while forex/crypto keep trading. No new CSVs means downstream steps (AI Agent etc.) skip them automatically.

### 2026-06-11 — Market Context production (ScheduleAndTime V0.0.1)
- **Step 1 now produces `Data/TimeAndSchedule/<DD_MM_YYYY>/market_context.json`** every cycle (even when the gate halts) — the file-based contract other modules consume. Plus optional per-cycle history (`context_log.jsonl`) and date-folder retention.
- **New `rules.py`**: Rule A (Monday Gap — restricts listed symbols to configured magics from pre-market until open+N min), Rule B (news buffer — blocks signals within configurable minutes before/after high-impact calendar events, currency- and impact-filtered, with optional "magics allowed during news"), Rule C (pre-market assessment flag). All DST-aware via `market_tz` (IANA, default America/New_York).
- **New `calendar_client.py`**: free Forex Factory weekly JSON feed, cached to `Data/TimeAndSchedule/calendar_cache.json`, refresh interval configurable, stale-cache fallback, staleness reported in the context. TLS via `truststore` (Windows cert store) to survive antivirus HTTPS inspection and stale `SSL_CERT_FILE`/`REQUESTS_CA_BUNDLE` env vars.
- **Consumer — AI Strategy V0.1.7**: loads `market_context.json` before writing operation files and applies the `restrictions` list (per-symbol, per-magic). Blocked signals log `[BLOCKED] <rule>: <reason>`. Missing context = fail-open.
- **GUI**: the *Schedule & Time* tab is now three sub-tabs — *Cycle Gate* (previous content), *Market Rules* (session times, Rules A/B/C, output settings), *Live Context* (read-only viewers for the gate state file and today's `market_context.json`).
- **Dependencies**: `tzdata` (IANA zones on Windows) and `truststore` added to requirements.txt.

### 2026-06-09 — ScheduleAndTime V0.0.1
- **New module — `ScheduleAndTime V0.0.1`**: cycle-gating step inserted as the **new Step 1** (all existing steps shift +1; pipeline now has 9 steps).
- `main.py` runs first on every cycle, applies four gates (enabled / day-of-week / holiday / time window) and exits **1** to halt the rest of the cycle when configured to `halt`, or **0** to allow the pipeline through. The orchestrator's `_run_pipeline` already aborts on non-zero exit, so no orchestrator wiring was needed.
- `scheduler.py` carries the pure decision logic: HH:MM / day-set / holiday-list parsers, broker-time fallback to local on MT5 failure, wrap-around window support, decision function.
- New config — `Data/Config/ScheduleAndTime.txt` (key=value, same convention as `Risk.txt`).
- New state file — `Data/Config/ScheduleAndTime.state.txt` — auto-written each cycle with `last_check`, `tz`, `in_window`, `reason`, `action`. Surfaced in the GUI's new tab.
- **New GUI tab — *Schedule & Time*** between *Risk Sizing* and *Scheduling & Steps*. Contains: enabled checkbox, out-of-window action radio, window start/end fields, timezone radio (Local/UTC/Broker), seven day-of-week checkboxes, multi-line holidays field, and a read-only status panel showing the last decision.
- **Existing *Scheduling & Steps* tab unchanged**; its step checklist now shows 9 rows because it's built from `STEP_MAP` at runtime.
- Fallback discipline preserved: missing config or any malformed field defaults silently. A bad config cannot lock the pipeline out of trading.

### 2026-06-07 — V0.1.9 release
- **Folder rename**: `Gathering InformationV0.1.2` → `Gathering InformationV0.1.3`. Orchestrator `STEP_MAP` and `EXPECTED_FOLDERS` updated.
- **New module — `Widget V0.0.1`**: self-hosted Flask dashboard. Inserted as Step 4 in the pipeline (old steps 4–7 shifted to 5–8). Detached subprocess pattern keeps the orchestrator non-blocking.
- **New module — Orchestrator GUI**: full Tkinter UI on top of `mainOrchestrator.py`. Five tabs editing every config file; Start/Stop controls; live log streaming. CLI mode preserved via `--no-gui`.
- **New feature — Detached log window**: `tk.Toplevel` containing the log `ScrolledText`. Bounded buffer (10 k lines), batched updates (500/tick), always-on-top toggle. Async queue from runner thread → GUI loop (never blocks the runner).
- **New feature — CSV retention policy** (`RetentionLimit.txt`): per-folder cap on `Data/Market Data/<sym>/<TF>/*.csv`. Pruning runs every cycle (not only on save) so H4/D1/W1 folders get cleaned between candle rollovers.
- **New feature — Risk-based position sizing** (`Risk.txt`): replaces hardcoded `lot = volume_min` in `TradeExecutor.py`. Modes: `percent` (% of balance), `money` (fixed amount), `min` (legacy). Floor-snaps to `volume_step`, bumps up to `volume_min` if below, clamps to `volume_max` and optional `max_lot`. Falls back to `volume_min` on any error.
- **New launchers — `setup.bat` / `run.bat`**: one-click bootstrap for a fresh machine. `setup.bat` includes TLS-environment sanitization and `dotenv` stub eviction. Verification step ensures `from dotenv import load_dotenv` works before exiting.
- **Dependency fix**: `requirements.txt` now correctly lists `python-dotenv` instead of the unrelated `dotenv` stub. `numpy` and `Flask` added (for the Widget module).
- **Bug fix — Widget loader case-insensitivity**: `webapp/data.py` now lowercases column headers before validation so both raw-OHLC (lowercase) and post-elaboration (Title case + indicator columns) CSVs work.

### 2026-05-30 — Full timeframe support in Gathering module
- Expanded `timeframe_map` in `mt5_client.py` to cover all 22 MT5 periods (M1–M30, H1–H12, D1, W1, MN).
- Rewrote `should_download()` to enforce correct freshness logic for every supported period (was only handling D1/H4/H1/M30/M15).
- Improved `get_historical_data()` error message for unsupported timeframes — now lists all valid codes.
- Removed invalid `H5` from `Data/Config/Timeframe.txt`.
- Added `Documentation/TIMEFRAME_GUIDE.md`.

### 2026-05-06 — Data consolidation
- Moved `Operation Check V0.1.4/Data/Operation Check Conf/ConfigOperationCheck.txt` → `Data/Config/ConfigOperationCheck.txt`
- Moved `Operation Check V0.1.4/Data/OperationTarget/*` → `Data/OperationTarget/`
- Updated `OperationsCheck.py` to write/read from root `Data/`
- Updated `DataSyncManager.py` source and destination to root `Data/OperationTarget/`
- Updated `Execution V 0.1.6/main.py` `OPERATIONS_TARGET_BASE_DIR` to root `Data/OperationTarget/`
- Deleted obsolete `Execution V 0.1.5/` folder

**Outcome:** A single shared `Data/` root for all configs, signals, and sentinels — no more duplicate or stale copies between modules.

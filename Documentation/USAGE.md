# AI Agent V0.1.12 — Usage Guide

_Last updated: 2026-06-13_

This is the hands-on guide for **running and migrating** the AI Trading Agent. For the engineering deep-dive (folder layout, change log, internal data flow) see [`ARCHITECTURE.md`](ARCHITECTURE.md).

---

## 1. Quick Start (already-installed machine)

If `setup.bat` has already been run on this PC at least once:

```
1. Double-click run.bat at the project root.
2. Configure your symbols / timeframes / risk in the GUI tabs.
3. Click "Save All Config", then "Start Pipeline".
```

That's the whole loop. Sub-modules run sequentially every cycle; the dashboard pops up at http://127.0.0.1:5000.

---

## 2. First-Time Setup (or new computer)

### 2.1 Prerequisites

| Requirement | Where to get it | Notes |
|-------------|-----------------|-------|
| Windows 10 / 11 | — | The pipeline is Windows-only (MetaTrader 5 dependency). |
| Python 3.10 – 3.12 | https://www.python.org/downloads/ | **Tick "Add Python to PATH"** in the installer. |
| MetaTrader 5 terminal | Your broker's website | Must be installed *and* logged in to your broker account. |
| A DeepSeek API key (optional) | https://platform.deepseek.com/ | Only needed if you run Step 5 (AI Agent). |

### 2.2 Install the project's Python dependencies

Place the `AI Agent V0.1.12/` folder anywhere outside of OneDrive or any other cloud-sync folder (path length and sync conflicts can corrupt logs). Then double-click:

```
setup.bat
```

You should see:

```
=== AI Trading Agent setup ===
Sanitizing TLS environment for pip ...
Upgrading pip...
Removing legacy 'dotenv' stub package if present...
Installing required packages from requirements.txt ...
Verifying python-dotenv is importable...
  OK: python-dotenv is importable
=== Setup complete ===
```

If you see `[ERROR]` instead, jump to §7 *Troubleshooting* — the most common cause is an old environment variable still pointing at a deleted virtualenv.

### 2.3 Launch the orchestrator

```
run.bat
```

Two windows open:

- **AI Trading Agent — Orchestrator** (main control panel, 980×540)
- **AI Trading Agent — Log** (independent log window, 900×500; draggable to a second monitor)

---

## 3. The GUI, Tab by Tab

### 3.1 *Symbols & Timeframes*

Three side-by-side panels:

| Panel | Edits | How to use |
|-------|-------|------------|
| **Symbols** | `Data/Config/Symbols.txt` | Type a symbol like `EURUSD.a` in the box, click **Add**. Multi-select and **Remove selected** to drop. |
| **Timeframes** | `Data/Config/Timeframe.txt` | Tick the periods you want downloaded each cycle. `H5` is intentionally absent — see TIMEFRAME_GUIDE for why. |
| **Bars to fetch** | `Data/Config/TimeFrameCount.txt` | Integer — typical values 1000–5000. |
| **Data Retention** | `Data/Config/RetentionLimit.txt` | Max CSV files to keep per `<symbol>/<TF>` folder. `0` = keep everything. **10–20 is a good starting point.** |

> **Tip:** retention pruning runs every cycle (not just when a new CSV is saved), so reducing the limit takes effect on the next gather — no manual cleanup needed.

### 3.2 *Risk & Operation Check*

Two sections:

**Stop / Take (`TakeStop.txt`)**
- `StopLoss=` — blank = no default SL (strategies define their own)
- `TakeProfit=` — `1` enables a generic TP fallback

**Operation Check (`ConfigOperationCheck.txt`)**
- `Active magic numbers` — comma-separated list of strategy IDs (100/200/300/400/500). Click **Rebuild MAX-profit rows** after editing this so the per-magic fields below match.
- `MAX Profit per Day` — % of balance; account-wide halt when reached. Writes `Data/OperationTarget/DD_MM_YYYY/TargetReached_DailyProfitLimit_*.txt`.
- `MAX Loss per Day` — same, but for loss.
- `MAX profit 100`, `MAX profit 200`, … — per-strategy profit lock-in % (one row per magic in your active list).

### 3.3a *Schedule & Time* (ScheduleAndTime V0.0.1)

Controls **Step 1** of the pipeline. Edits `Data/Config/ScheduleAndTime.txt`. The tab has **three sub-tabs**:

**Sub-tab 1 — Cycle Gate** (whether the cycle runs at all)

| Field | What it does |
|-------|--------------|
| **ScheduleAndTime enabled** | When unchecked, Step 1 always passes — the gate is muted without removing the step. |
| **Out-of-window action** | *Halt cycle* exits Step 1 non-zero so the orchestrator stops the cycle. *Note only* logs but lets the pipeline through (advisory mode). |
| **Window start / end** (`HH:MM`) | 24-hour. If start > end the window wraps around midnight (e.g. `22:00 → 06:00`). |
| **Timezone** | *Local PC*, *UTC*, or *Broker (MT5)*. Broker mode reads the MT5 server clock; falls back to Local with a warning if MT5 isn't reachable. |
| **Allowed days of week** | Seven checkboxes Mon–Sun. |
| **Holidays** | One `YYYY-MM-DD` per line. |

**Sub-tab 2 — Market Rules** (production of `market_context.json`)

| Section | What it does |
|---------|--------------|
| **Market session** | IANA timezone (default `America/New_York`, DST-aware) + pre-market / open / close times. |
| **Rule A — Monday Gap** | From pre-market start until open + N minutes on Mondays, only the listed magics (default 500 = GapFill) may trade the listed symbols (default the three US indices). |
| **Rule B — News buffer** | Around high-impact calendar events (configurable minutes before/after, impact threshold, currencies), only "magics allowed during news" may trade — empty list blocks all new signals. Calendar comes from the free Forex Factory weekly feed, cached and refreshed on the configured interval. |
| **Rule C — Pre-market flag** | Sets `pre_market_assessment: ACTIVE` N minutes before the open (informational, for the AI Agent). |
| **Output** | Per-cycle history toggle (`context_log.jsonl`) and retention days for old date folders. |

**Sub-tab 3 — Live Context** (read-only, refreshes on *Reload from Disk*)

- *Last gate decision* — contents of `ScheduleAndTime.state.txt`.
- *Market context* — today's `Data/TimeAndSchedule/<date>/market_context.json`: market status, active regime, news risk, next high-impact event with countdown, fired rules, restrictions.

> **How restrictions reach the trades:** AI Strategy reads `market_context.json` before writing operation files and blocks any signal whose symbol/magic combination violates an active restriction (logged as `[BLOCKED] <rule>: <reason>`).

> **Heads-up:** the *Main Orchestrator* tab's step checklist has 11 rows including `Step 1: Schedule And Time` — un-ticking that row disables both the gate and context production entirely.

### 3.3 *Risk Sizing* (new in V0.1.9)

Position-sizing policy for the executor. Three modes:

| Mode | What it does |
|------|--------------|
| **% of account balance** (recommended) | Risks `value`% of the live MT5 balance on each trade. E.g. value=1.0 → 1%. |
| **Fixed monetary amount** | Risks a fixed amount in your account currency (e.g. value=100 → $100 / €100). |
| **Disabled** | Always uses the broker's minimum lot (this is the pre-V0.1.9 behavior). |

**Max lot cap** — optional ceiling; `0` = unlimited.

**Formula** (computed at trade time, per signal):
```
risk_amount  = balance × percent / 100                # (or fixed amount)
risk_per_lot = |entry - SL| / tick_size × tick_value  # money risk for 1 std lot
lot          = floor(risk_amount / risk_per_lot, volume_step)
```

**Safety rule:** if the computed lot is **below** the broker's `volume_min`, the trade still goes through at `volume_min`. The log says `(bumped to broker min …)` so you know it happened — usually only matters for tiny accounts or very tight stops.

Every sizing decision is logged with the `[SIZING]` prefix in the Execution log, e.g.:

```
[SIZING] XAUUSD.a: percent mode -> balance=5000.00 AUD, risk=1.0% -> risk_amount=50.00 AUD
[SIZING] XAUUSD.a: SL distance=14.65, tick_size=0.01, tick_value=0.0152, risk/lot=22.26 -> raw lot=2.5395 -> lot=2.53
```

### 3.4 *Main Orchestrator* (scheduling & steps)

**Scheduling mode** (radio):
- **Interval** — sleep N seconds between cycles. Set the seconds in the field beside it. Good when you want a steady cadence regardless of clock.
- **Clock** — run at fixed minute multiples (e.g. every 15 min on the clock: :00, :15, :30, :45). Set the minutes field. Better for aligning with candle closes.

**Steps to run** — eight checkboxes, one per pipeline step. Uncheck any to skip — useful when iterating on a single stage. The default is all-on.

### 3.5 *API Key & Notes*

- **DEEPSEEK_API_KEY** — masked entry; tick **show** to reveal. Saved to `AI AgentV0.1.3/DEEPSEEK_API_KEY.env`. Needed only if you run Step 5.
- **Notes** — free text (`Data/Config/Note.txt`). For your own reference; the pipeline doesn't read it.

### 3.6 Bottom action bar

| Button | Effect |
|--------|--------|
| **Save All Config** | Write every tab's state to disk. Always do this before **Start Pipeline**. |
| **Reload from Disk** | Drop GUI state and re-read every config file from `Data/Config/`. |
| **Start Pipeline** | Save, then run the selected steps in a loop with the chosen schedule. Status flips to *Running*. |
| **Stop** | Cooperative stop — finishes the current step then exits the loop. |
| **Clear Log** | Empty the log window's buffer. |
| **Show Log Window** | Re-summon the log popup if you closed it. |

The bottom status line shows `Status: Running | Log: N lines (in separate window)`.

---

## 4. The Detached Log Window

The log lives in its own OS window, **not** embedded in the main panel. This means:

- **Drag it to a second monitor** — completely independent.
- **Tick "Always on top"** in the log window's toolbar to pin it over MT5 or a chart.
- **Close it with X** — the window hides; the buffer is preserved. Bring it back with **Show Log Window** in the main panel.
- **Bounded buffer** — at 10 000 lines the oldest line is dropped to make room for the next; memory stays flat.
- **Async** — the pipeline thread never blocks waiting for the GUI; bursts of 1000+ lines spread over a few hundred ms without freezing the UI.

---

## 5. The Widget Dashboard (Step 4)

After the first successful cycle, open a browser to **http://127.0.0.1:5000**.

The dashboard has **two pages**, switchable via the nav buttons in the top bar:

- **Technical Analysis** (`/`) — the indicator gauges/tables described below.
- **Performance Review** (`/performance`) — live view of `Data/Performance Review/performance_report.json` (Step 11): summary cards (closed trades, total net P/L, trade window) and per-strategy / per-symbol / per-weekday tables with win rate, net P/L, profit factor, and LOW SAMPLE warnings. Auto-refreshes every 60 s.

You'll see a TradingView-style technical-analysis page:

- **Symbol dropdown** (top right) — populated from `Symbols.txt`.
- **Timeframe tabs** (top) — M1, M5, M15, M30, H1, H4, D1, W1, MN. Click a tab; the chip below shows that timeframe's overall verdict (Strong Buy → Strong Sell).
- **Three gauges** — *Technical Indicators*, *Summary*, *Moving Averages*. Needles rotate based on the verdict.
- **Tables** — every indicator with its current value and Buy/Sell/Neutral classification; six MA periods (SMA + EMA); five pivot-point families (Classic, Fibonacci, Camarilla, Woodie's, DeMark).

Auto-refreshes every 30 s. Reads from the **latest CSV** in `Data/Market Data/<symbol>/<TF>/` — same data the AI agent is seeing.

### 5.1 Manual control

If you need to restart the dashboard (e.g. after editing `Widget V0.0.1/webapp/*`), open a Command Prompt at the project root and run:

```
"Widget V0.0.1\run_widget.bat" --stop
"Widget V0.0.1\run_widget.bat"
```

To see startup errors live (debugging):

```
"Widget V0.0.1\run_widget.bat" --foreground
```

To check whether it's up:

```
"Widget V0.0.1\run_widget.bat" --status
```

---

## 6. Migrating to a New Computer

The whole project is **self-contained and uses relative paths**, so migration is mostly copy-paste.

1. **On the source machine** — make sure no orchestrator / dashboard / MT5 process is holding files open. Stop everything.
2. **Copy the entire `AI Agent V0.1.12/` folder** to the destination. Recommended destination: a short non-cloud path like `C:\Code\AI Trading\` to avoid OneDrive sync races and Windows MAX_PATH issues.
3. **On the destination** — install Python 3.10+ (tick *Add to PATH*) and MetaTrader 5.
4. **Double-click `setup.bat`** in the copied folder. Wait for `=== Setup complete ===`.
5. **Double-click `run.bat`**. The GUI opens with all your saved configuration intact (because `Data/Config/*.txt` and `DEEPSEEK_API_KEY.env` travelled with the folder).

> **Heads-up on the API key:** if you'd prefer not to ship your DeepSeek key with the copy, delete `AI AgentV0.1.3/DEEPSEEK_API_KEY.env` before migrating. The first launch on the new PC will create a placeholder; re-enter the key in the *API Key & Notes* tab and click **Save All Config**.

---

## 7. Troubleshooting

### 7.1 `ModuleNotFoundError: No module named 'dotenv'` in Step 5

PyPI has two confusingly-named packages: `dotenv` (an unrelated stub) and `python-dotenv` (the real one). The old `dotenv` shadows `python-dotenv`.

**Fix:**
```cmd
python -m pip uninstall -y dotenv
python -m pip install python-dotenv
```

Or just re-run `setup.bat` — it auto-evicts the stub and verifies the import.

### 7.2 pip install fails with `Could not find a suitable TLS CA certificate bundle`

A stale environment variable (`SSL_CERT_FILE`, `REQUESTS_CA_BUNDLE`, `CURL_CA_BUNDLE`, or `PIP_CERT`) is pointing at a `cacert.pem` inside a deleted virtualenv.

**Temporary fix:** `setup.bat` already clears these env vars for its own session and points pip at the Python installation's bundled certifi.

**Permanent fix** (recommended — these vars will keep biting any tool that uses `requests`):

```cmd
setx SSL_CERT_FILE ""
setx REQUESTS_CA_BUNDLE ""
setx CURL_CA_BUNDLE ""
setx PIP_CERT ""
```

Then open a fresh Command Prompt. The previous `setup.bat` run prints `was SSL_CERT_FILE = "…"` lines so you can see which one was actually set.

### 7.2b setup fails with `No matching distribution found for truststore`

The machine is on **Python 3.9** (or older). `truststore` requires Python ≥3.10, so pip can't install it and `setup.bat` aborts.

- **truststore is optional** — `calendar_client.py` falls back to certifi without it, so the pipeline still runs; only the Windows-cert-store TLS helper for the Forex Factory calendar fetch is absent (and is only needed if antivirus HTTPS inspection breaks the fetch).
- `requirements.txt` carries an environment marker (`truststore; python_version >= "3.10"`) so pip **skips it cleanly on 3.9** — re-run `setup.bat` and it will succeed.

**Recommended for a server:** install **Python 3.10–3.12** (the tested range — the dev machine runs 3.11). It restores truststore and removes any doubt about running on an untested interpreter for an unattended, money-handling system. Install 3.11/3.12, tick *Add to PATH*, then re-run `setup.bat`.

### 7.3 Widget shows `CSV X is missing OHLC columns`

The dashboard process is using the old (pre-fix) code in memory. Flask runs with `use_reloader=False` so it doesn't pick up code edits.

**Fix:**
```cmd
"Widget V0.0.1\run_widget.bat" --stop
"Widget V0.0.1\run_widget.bat"
```

If `--stop` reports no PID, find the listener directly:

```cmd
netstat -ano | findstr :5000
taskkill /F /PID <pid_from_above>
"Widget V0.0.1\run_widget.bat"
```

### 7.4 Step 4 (Widget) keeps failing in the orchestrator log

Open the foreground variant to see the actual error:

```cmd
"Widget V0.0.1\run_widget.bat" --foreground
```

The console will show the Flask startup error directly. The most common cause is **port 5000 already in use by another app** — change `PORT = 5000` in both `Widget V0.0.1/main.py` and `run_dashboard.py` to a free port (e.g. 5050) if needed.

### 7.5 The pipeline never advances past Step 1 / Gathering

Open MT5 and confirm:
- The terminal is **logged in** to your broker account.
- The symbols in `Symbols.txt` exactly match what your broker uses (some brokers add `.a`, `.b`, `m`, etc. — case-sensitive).
- Right-click any symbol in MT5 Market Watch and pick **Show** — the script can only fetch data for symbols MT5 has activated.

### 7.6 GUI freezes during a heavy cycle

It shouldn't — the runner thread is fully decoupled from the Tk loop. If you do see hangs, check:

1. The log window's buffer hasn't been disabled (it auto-trims at 10 k lines).
2. No sub-module is printing megabytes of output per cycle. If one is, that's the bug — fix the sub-module's logging.

### 7.7 Trades coming out at minimum lot even with Risk Sizing enabled

`TradeExecutor.py` falls back to `volume_min` on any sizing error. Check the Execution log for `[SIZING]` lines — they print every input. Common causes:

- `Risk.txt` not present or has `mode=min`.
- MT5 returned `None` for `account_info()` (terminal not connected).
- `trade_tick_value` or `trade_tick_size` is `0` for the symbol (rare; some exotic CFDs).
- Computed lot < `volume_min` → bumped up to `volume_min` (this is *expected*, not a bug — see §3.3 safety rule).

---

## 8. Day-to-Day Workflows

### 8.1 Adding a new symbol

1. *Symbols & Timeframes* → type symbol → **Add** → **Save All Config**.
2. Next cycle, Step 1 starts downloading CSVs for it; Step 4 dashboard shows it in the dropdown.

### 8.2 Lowering risk for a quiet day

1. *Risk Sizing* → change `Risk per trade` from `2.0` to `0.5` → **Save All Config**.
2. The change takes effect on the **next signal** the executor processes — no restart needed.

### 8.3 Pausing one strategy without stopping the rest

Edit `Execution V 0.1.6/main.py` directly — `STRATEGY_SELECTION = [100, 200, 300, 400, 500]`. Remove the magic you want to pause and save. Restart the pipeline.

(A GUI control for this is a candidate for V0.2.0.)

### 8.4 Forcing a re-download of all bars

Delete the relevant folders under `Data/Market Data/` and start a new cycle. The `should_download()` freshness check will rebuild them from MT5.

### 8.5 Watching a specific symbol's verdict on a second monitor

1. Drag the dashboard browser tab to monitor #2.
2. Drag the orchestrator log window to monitor #2 as well; tick **Always on top** on the log.
3. Keep MT5 + the main orchestrator on monitor #1.

---

### 8.6 Run a backtest experiment (lab tool)

Test a strategy or config idea offline before risking it live:

```cmd
"Backtest V0.0.1un_backtest.bat" --step 4
```

- Replays your accumulated `Data/Market Data` history (the merged window
  reaches back months) through the **live** strategy engine with simulated
  fills on closed M15 bars.
- `--ai proxy` (default) uses mechanical AI votes over the full window;
  `--ai replay` uses your real saved DeepSeek analyses (shorter window).
  Comparing the two isolates the AI's contribution.
- Results land in `Data/Backtest/run_<timestamp>/` in the same report
  format as the dashboard's Performance Review. P/L is in **R units**
  (1R = entry-to-stop distance) so results are independent of lot sizing.
- Full reference: `Backtest V0.0.1/backtest.md`.

## 9. Where Everything Lives

| Thing | Path |
|-------|------|
| Project root | `AI Agent V0.1.12/` |
| Configuration | `Data/Config/*.txt` |
| Downloaded OHLC | `Data/Market Data/<symbol>/<TF>/*.csv` |
| Pending trade signals | `Data/Operations/DD_MM_YYYY/*.txt` |
| Executed signals | `Data/OperationsDone/DD_MM_YYYY/` |
| Daily-limit sentinels | `Data/OperationTarget/DD_MM_YYYY/` |
| Module logs | `<Module Name>/Logs/*.txt` |
| Orchestrator logs | `Main Orchestrator/Logs/orchestrator_YYYY-MM-DD.log` |
| Widget logs | `Widget V0.0.1/Logs/dashboard_*.log` + `widget_step_*.log` |
| Trade history (consolidated) | `Data/History Operations/deals_history.csv` |
| Performance report | `Data/Performance Review/performance_report.{json,txt}` |
| Market context (Step 1) | `Data/TimeAndSchedule/<date>/market_context.json` |
| Backtest runs | `Data/Backtest/run_<timestamp>/` |
| Dashboard | http://127.0.0.1:5000 (Technical Analysis + Performance Review) |

---

## 10. Where to Go Next

- **GUI manual**: [`GUI_GUIDE.md`](GUI_GUIDE.md) — every tab, field, validation rule, and workflow in the orchestrator interface.
- **Architecture deep-dive**: [`ARCHITECTURE.md`](ARCHITECTURE.md) — folder layout, data flow, change log.
- **Timeframe reference**: [`TIMEFRAME_GUIDE.md`](TIMEFRAME_GUIDE.md) — every valid MT5 period code + freshness rules.
- **ScheduleAndTime module reference**: [`../ScheduleAndTime V0.0.1/scheduleandtime.md`](../ScheduleAndTime%20V0.0.1/scheduleandtime.md) — gate + market-context config keys, JSON contract, calendar source.
- **Source of truth for configs**: `Data/Config/Note.txt` (free-form cheat sheet you can edit from the *API Key & Notes* tab).

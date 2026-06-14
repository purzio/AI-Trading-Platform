# GUI Guide — AI Trading Agent Orchestrator

_Last updated: 2026-06-11 — applies to AI Agent V0.1.12_

This is the complete reference for the orchestrator's graphical interface:
every tab, every field, which config file it writes, what gets validated,
and the common workflows. For the pipeline internals see
[`ARCHITECTURE.md`](ARCHITECTURE.md); for general usage see
[`USAGE.md`](USAGE.md).

---

## 1. Launching

Double-click **`run.bat`** at the project root. Two windows open:

| Window | Size | Purpose |
|--------|------|---------|
| **AI Trading Agent — Orchestrator** | 980×540 | Configuration tabs + pipeline controls |
| **AI Trading Agent — Log** | 900×500 | Live execution log (independent window) |

Headless alternative (no GUI, legacy loop): `run.bat --no-gui`

---

## 2. Main Window Layout

```
┌──────────────────────────────────────────────────────────────┐
│  AI Trading Agent - Configuration & Orchestrator   [root path]│
├──────────────────────────────────────────────────────────────┤
│ [Symbols & Timeframes][Risk & Operation Check][Risk Sizing]   │
│ [Schedule & Time][AI Agent][Main Orchestrator][API Key & Notes]│
│                                                               │
│                    ... active tab content ...                 │
│                                                               │
├──────────────────────────────────────────────────────────────┤
│ [Save All Config][Reload from Disk] | [Start Pipeline][Stop]  │
│                              [Clear Log][Show Log Window]     │
│ Status: Idle | Log: 0 lines (in separate window)              │
└──────────────────────────────────────────────────────────────┘
```

---

## 3. Tab: Symbols & Timeframes

Three side-by-side panels.

### 3.1 Symbols (writes `Data/Config/Symbols.txt`)
- The list shows one MT5 symbol per row.
- **Add**: type the exact broker symbol (e.g. `EURUSD.a` — suffix and case matter) in the entry box, click **Add**. Duplicates are ignored.
- **Remove selected**: select one or more rows (Ctrl+click for multi-select), click the button.

### 3.2 Timeframes (writes `Data/Config/Timeframe.txt`)
- One checkbox per valid MT5 period (M1…M30, H1…H12, D1, W1, MN).
- `H5` is deliberately absent — it does not exist in MT5 (see `TIMEFRAME_GUIDE.md`).
- **Bars to fetch** (writes `Data/Config/TimeFrameCount.txt`): how many historical bars Step 2 downloads per symbol/timeframe. Must be a positive integer. Typical: 1000–5000.

### 3.3 Data Retention (writes `Data/Config/RetentionLimit.txt`)
- **Max CSV files to keep per symbol / timeframe folder**: when a folder under `Data/Market Data/` exceeds this count, the oldest files are deleted automatically (runs every cycle).
- `0` or blank = keep all files. Recommended: 10–20.

### 3.4 Market status (writes `Data/Config/MarketStatus.txt`)
- **Skip closed markets**: when ticked, Gathering compares each symbol's last tick against the freshest tick across all symbols; symbols lagging by more than the threshold are skipped for the whole cycle (no downloads → AI Agent and the rest skip them too). Typical case: US index CFDs overnight while forex/crypto keep ticking.
- **Stale tick threshold (min)**: how far behind the freshest tick a symbol may lag before it counts as closed. Default 10.
- Weekend note: when *everything* is stale the check reports all symbols open — use the *Schedule & Time → Cycle Gate* weekday filter for weekends.

---

## 4. Tab: Risk & Operation Check

### 4.1 Stop / Take (writes `Data/Config/TakeStop.txt`)
- **StopLoss =** / **TakeProfit =** — blank means no default (strategies define their own levels).

### 4.2 Operation Check (writes `Data/Config/ConfigOperationCheck.txt`)
- **Active magic numbers**: comma-separated strategy IDs (100, 200, 300, 400, 500). This list is also the "magic universe" used by the market-context module.
- **Rebuild MAX-profit rows**: click after changing the magic list — regenerates the per-magic rows below to match.
- **MAX Profit per Day / MAX Loss per Day**: account-wide daily caps (%). When hit, Operation Check writes a halt sentinel and Execution stops trading for the day.
- **Per-magic MAX profit**: one row per active magic; the per-strategy profit lock-in %.

---

## 5. Tab: Risk Sizing

Writes `Data/Config/Risk.txt`. Controls the lot size Execution sends to MT5.

| Control | Meaning |
|---------|---------|
| **% of account balance** (radio) | Risk per trade = balance × value ÷ 100. `value=2.0` risks 2 %. |
| **Fixed monetary amount** (radio) | Risk per trade = fixed `value` in account currency. |
| **Disabled** (radio) | Always use the broker's minimum lot (legacy behavior). |
| **Risk per trade =** | The value field for either mode. Must be > 0 unless Disabled. |
| **Max lot cap =** | Hard ceiling on the computed lot. `0` = unlimited. |

The *How it works* panel in the tab shows the exact formula and the safety
rules (bump to broker minimum, clamp to broker maximum, margin behavior).
Watch the Execution log for `[SIZING]` and `[MARGIN]` lines to audit every
lot decision.

---

## 6. Tab: Schedule & Time

Configuration for the ScheduleAndTime module (pipeline Step 1). Writes
`Data/Config/ScheduleAndTime.txt`. Three sub-tabs:

### 6.1 Sub-tab: Cycle Gate

Decides whether each cycle is allowed to run at all.

| Control | Meaning |
|---------|---------|
| **ScheduleAndTime enabled** | Unchecked = gate always passes (mute without removing the step). |
| **Out-of-window action** | *Halt cycle* — Step 1 exits non-zero and the orchestrator skips the remaining steps this cycle. *Note only* — log it, let the pipeline run. |
| **Window start / end** | 24-h `HH:MM`. Start > end wraps midnight (e.g. 22:00→06:00 = overnight session). |
| **Timezone** | *Local PC* / *UTC* / *Broker (MT5)*. Broker reads the MT5 server clock and falls back to Local if MT5 is unreachable. |
| **Allowed days of week** | Mon–Sun checkboxes. At least one must be ticked to save. |
| **Holidays** | One `YYYY-MM-DD` per line. Gate fails on these dates. |

### 6.2 Sub-tab: Market Rules

Produces `Data/TimeAndSchedule/<date>/market_context.json` each cycle —
the file AI Strategy reads to restrict signals.

**Market session** — `Market TZ` is an IANA zone name (default
`America/New_York`, DST handled automatically). Pre-market start, Open,
and Close define the session in that zone, *not* your PC's local time.

**Rule A — Monday Gap**
| Field | Meaning |
|-------|---------|
| Enabled | Rule on/off. |
| Minutes post-open | Restriction lasts from pre-market start until open + N minutes. |
| Allowed magics | Only these strategies may trade during the window (default `500` = GapFill). Required when the rule is enabled. |
| Symbols | Which symbols the restriction covers (default the three US indices). Other symbols trade normally. |

**Rule B — News buffer**
| Field | Meaning |
|-------|---------|
| Enabled | Rule on/off. |
| Min before / Min after | The danger window around each matching calendar event. |
| Min impact | High / Medium / Low — minimum event impact that triggers the rule. |
| Currencies | Only events in these currencies count (e.g. `USD, EUR`). |
| Magics allowed during news | Strategies still allowed to trade inside the window. **Empty = block all new signals.** Add a magic here when you have a news-proof strategy. |
| Calendar refresh (min) | How often the Forex Factory feed cache is refreshed. |

**Rule C — Pre-market flag** — sets `pre_market_assessment: ACTIVE` N
minutes before the open. Informational (consumed by the AI Agent).

**Output** — per-cycle history toggle (`context_log.jsonl`) and retention
days for old `Data/TimeAndSchedule/` date folders.

### 6.3 Sub-tab: Live Context (read-only)

- **Last gate decision** — contents of `ScheduleAndTime.state.txt`: when the gate last ran, in which timezone, the verdict and reason.
- **Market context** — today's `market_context.json` verbatim: market status, regime, news risk, next high-impact event with countdown, restrictions.

Both panels refresh when you click **Reload from Disk**.

---

## 6b. Tab: AI Agent

Writes `Data/Config/AIConfig.txt`. Controls Step 6 (AI analysis).

| Control | Meaning |
|---------|---------|
| **Model** | `deepseek-reasoner` (deeper analysis, more tokens per call) or `deepseek-chat` (faster, cheaper). Free-text — any DeepSeek model ID works. |
| **Temperature** | 0–2. Ignored by deepseek-reasoner; affects deepseek-chat. |
| **Max output tokens** | Per-call output cap. Default 4000. |
| **Daily token budget** | Total tokens (prompt + completion + reasoning) per day across all calls. `0` = unlimited. When reached, the AI Agent logs a warning and stops analyzing until tomorrow. |
| **Tokens used today** | Read-only counter from `AI AgentV0.1.3/token_usage.json`. Refreshes on *Reload from Disk*. |
| **Multi-timeframe context** | When ticked, every analysis prompt includes a snapshot block (Close, SMA200, EMA20/50, RSI, ADX, ATR, SuperTrend) from the listed context timeframes, plus an alignment instruction — so an H1 analysis knows what D1 and H4 look like. |
| **Context timeframes** | Which timeframes feed the snapshot (default `D1, H4, H1`; must be valid MT5 codes). |

Watch the AI Agent log for `🪙 Call used N tokens (X/Y tokens used today)` lines to track spend per call.

## 7. Tab: Main Orchestrator (scheduling & steps)

### 7.1 Scheduling mode
- **Interval** — sleep N seconds between cycles (set *Interval seconds*). Steady cadence regardless of clock.
- **Clock** — run at fixed minute multiples (set *Clock interval (min)*, e.g. 15 → :00/:15/:30/:45). Better for aligning with candle closes.

### 7.1b Auto-start at Windows logon

Installs/removes a launcher in your Windows **Startup folder** (no admin rights needed). Applied on **Save All Config**.

| Control | Meaning |
|---------|---------|
| **Start automatically at Windows logon** | Ticked = a launcher file is written to `%APPDATA%\...\Startup\AI_Trading_Agent_AutoStart.bat`. Unticked = the file is deleted. |
| **With GUI / Headless** | GUI mode opens both windows and auto-presses Start 5 s later (`--autostart`). Headless runs the legacy console loop (`--no-gui`). |
| **Boot delay (sec)** | Wait time after logon before launching (default 60) — gives Windows and MT5 time to come up. |
| **Status** | Whether the Startup launcher is currently installed. |

> **Important:** the pipeline needs the MetaTrader 5 terminal running. Add MT5 to Windows startup too (MT5 has no built-in option — put a shortcut to `terminal64.exe` in the same Startup folder: `Win+R` → `shell:startup`).

### 7.2 Steps to run
One checkbox per pipeline step (11 rows). Unchecked steps are skipped each
cycle. Useful for iterating on a single stage; at least one step must be
ticked to start the pipeline.

| # | Step |
|---|------|
| 1 | Schedule And Time (gate + market context) |
| 2 | Gathering Information |
| 3 | Elaborate CSV |
| 4 | Elaborate Indicator |
| 5 | Widget Self-Hosted |
| 6 | AI Agent |
| 7 | AI Strategy |
| 8 | Execution |
| 9 | Operation Check |
| 10 | History Operations (MT5 trade-history sync) |
| 11 | Performance Review (per-strategy attribution) |

---

## 8. Tab: API Key & Notes

- **DEEPSEEK_API_KEY** — masked entry (tick *show* to reveal). Writes `AI AgentV0.1.3/DEEPSEEK_API_KEY.env`. Only needed for Step 6.
- **Notes** — free text saved to `Data/Config/Note.txt`. Not parsed by any module.

---

## 9. Action Bar & Status Line

| Button | Effect |
|--------|--------|
| **Save All Config** | Validates and writes every tab to its config file. Validation failures pop an error dialog and nothing is written. |
| **Reload from Disk** | Discards unsaved GUI edits and re-reads every config file (also refreshes the Live Context panels). |
| **Start Pipeline** | Saves config first, then starts the cycle loop in a background thread. Status → *Running*. |
| **Stop** | Cooperative stop: the current step finishes (its subprocess is terminated), then the loop exits. Status → *Stopping…* → *Idle*. |
| **Clear Log** | Empties the log window buffer. |
| **Show Log Window** | Re-opens / raises the log window if you hid it. |

Status line: `Status: <Idle|Running|Stopping…>` plus a live counter of log
lines held in the separate log window.

Closing the main window while the pipeline runs asks for confirmation,
stops the runner, and closes the log window with it.

---

## 10. The Log Window

A separate OS window — drag it to another monitor, resize it freely.

| Control | Effect |
|---------|--------|
| **Clear** | Same as Clear Log in the main window. |
| **Always on top** | Pins the window above MT5 / charts. |
| **Hide** (or the X button) | Hides the window; the buffer is preserved. Reopen via **Show Log Window**. |

Implementation notes that matter to you:
- The buffer is capped at **10 000 lines** (oldest dropped) so an all-day session never bloats memory.
- Inserts are batched (max 500 lines per 150 ms tick) so a noisy step can't freeze the UI.
- The pipeline thread never waits on the GUI — log lines flow through a queue.

---

## 11. Validation Reference (what Save will reject)

| Tab | Rule |
|-----|------|
| Symbols & Timeframes | *Bars to fetch* must be a positive integer; *Retention* a non-negative integer. |
| Risk Sizing | Mode must be one of the three radios; value > 0 unless Disabled; max lot ≥ 0. |
| Schedule & Time (gate) | Window times must be `HH:MM`; at least one weekday ticked; holidays must be `YYYY-MM-DD`. |
| Schedule & Time (rules) | Session times `HH:MM`; all minute/day fields non-negative integers; magic lists comma-separated integers; Rule A needs at least one allowed magic when enabled. |
| Main Orchestrator | Interval seconds and clock minutes must be positive integers (checked at Start). At least one step ticked (checked at Start). |

---

## 12. Common Workflows

**Start trading with a 1-minute cadence (default)**
1. *Symbols & Timeframes* → confirm symbols → **Save All Config** → **Start Pipeline**.

**Restrict trading to London/NY hours**
1. *Schedule & Time → Cycle Gate* → window `08:00`–`17:00`, timezone UTC, days Mon–Fri → **Save All Config**.
2. Outside the window, Step 1 logs `HALT - gate failed (outside_window…)` and the cycle stops at Step 1.

**Protect positions around news**
1. *Schedule & Time → Market Rules* → Rule B enabled, before 15 / after 30, impact High, currencies `USD, EUR` → **Save All Config**.
2. During an event window, AI Strategy logs `[BLOCKED] RULE_B_NEWS_BUFFER: USD CPI m/m (in 12 min)` instead of writing a signal.
3. Watch *Live Context* for the next event and its countdown.

**Allow one strategy to trade during news**
1. *Market Rules → Rule B → Magics allowed during news* → enter e.g. `300` → **Save All Config**. Magic 300 signals now pass during news windows; everything else stays blocked.

**Lower risk before a volatile day**
1. *Risk Sizing* → set *Risk per trade* to `0.5` → **Save All Config**. Takes effect on the next signal — no restart needed.

**Check why nothing traded at 9:05 on Monday**
1. *Schedule & Time → Live Context* → **Reload from Disk**. If `active_strategy_regime` is `GAP_STRATEGY_ONLY`, Rule A was active and only magic 500 could trade the US indices.
2. Confirm in the AI Strategy log: `[BLOCKED] RULE_A_MONDAY_GAP: …`.

**Run only the data steps while testing**
1. *Main Orchestrator* → untick steps 6–9 → **Start Pipeline**. Only gathering/elaboration/widget run each cycle.

---

## 13. Troubleshooting the GUI

| Symptom | Cause / fix |
|---------|-------------|
| Save fails with a validation error | The dialog names the exact field. Fix and Save again — nothing was written. |
| Live Context shows "(no market context produced yet today)" | Step 1 hasn't run today. Start the pipeline (or run `ScheduleAndTime V0.0.1/main.py` once) then Reload from Disk. |
| Log window disappeared | Click **Show Log Window** in the main action bar. |
| Edits seem to revert | You clicked **Reload from Disk** with unsaved changes — it re-reads the files. Save before reloading. |
| Stop takes a while | Stop is cooperative: it terminates the running step's subprocess, which can take a few seconds for MT5-heavy steps. |
| Step checklist shows 11 rows but docs mention fewer | Older docs. The pipeline gained Widget, Schedule And Time, and History Operations steps. |

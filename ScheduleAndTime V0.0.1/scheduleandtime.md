# ScheduleAndTime V0.0.1 — Reference

_Last updated: 2026-06-11_

This module is **Step 1 of the pipeline**. It does two jobs on every cycle:

1. **Cycle gate** — decides whether the rest of the cycle should proceed,
   based on time-of-day window, allowed days of week, and a holiday list.
   A failed gate exits non-zero, which causes the orchestrator to stop the
   cycle — no MT5 connection, no API calls, no trades.
2. **Market-context production** — evaluates Rules A/B/C (Monday gap,
   news buffer, pre-market) against the live Forex Factory economic
   calendar and writes `Data/TimeAndSchedule/<DD_MM_YYYY>/market_context.json`.
   Downstream modules (AI Strategy) read that file and self-restrict.
   Context is produced **even when the gate halts**, so the system's view
   of the market is always inspectable.

---

## 1. Files

| Path | Purpose |
|------|---------|
| `ScheduleAndTime V0.0.1/main.py` | Pipeline-step entry point |
| `ScheduleAndTime V0.0.1/scheduler.py` | Gate decision logic (pure helpers) |
| `ScheduleAndTime V0.0.1/rules.py` | Market-context rule engine (Rules A/B/C) |
| `ScheduleAndTime V0.0.1/calendar_client.py` | Forex Factory feed fetch + disk cache |
| `Data/Config/ScheduleAndTime.txt` | User-editable configuration (gate + rules) |
| `Data/Config/ScheduleAndTime.state.txt` | Gate decision; auto-written each cycle |
| `Data/TimeAndSchedule/calendar_cache.json` | Cached weekly economic calendar |
| `Data/TimeAndSchedule/<DD_MM_YYYY>/market_context.json` | **The context contract** — latest snapshot, overwritten each cycle |
| `Data/TimeAndSchedule/<DD_MM_YYYY>/context_log.jsonl` | One line per cycle (history; optional) |
| `ScheduleAndTime V0.0.1/Logs/log_YYYY_MM_DD.txt` | Daily decision log |

### Consumers

**AI Strategy V0.1.7** loads `market_context.json` before writing operation
files and applies the `restrictions` list: for each entry, if the signal's
symbol is covered and its magic number is not in that entry's
`allowed_magics`, the signal is blocked with a `[BLOCKED]` log line.
Missing/invalid context file = no restrictions (fail-open).

Future modules can consume the same file without any changes here — new
rules just append entries to `restrictions`.

## 1b. Market-context rules

All keys live in the same `Data/Config/ScheduleAndTime.txt`, editable from
the GUI's *Schedule & Time → Market Rules* sub-tab.

| Key | Default | Meaning |
|-----|---------|---------|
| `market_tz` | `America/New_York` | IANA zone for session times (DST-aware; needs the `tzdata` package on Windows — installed by setup.bat) |
| `premarket_start` / `market_open` / `market_close` | 09:00 / 09:30 / 16:00 | Session boundaries in `market_tz` |
| `rule_a_enabled` | true | Monday Gap rule on/off |
| `rule_a_restriction_minutes` | 60 | Gap regime lasts until open + N minutes |
| `rule_a_gap_magics` | 500 | Magics allowed during the gap window (500 = GapFillStrategy) |
| `rule_a_symbols` | US30.a, USTEC.a, US500.a | Symbols the gap restriction covers |
| `rule_b_enabled` | true | News buffer rule on/off |
| `rule_b_buffer_before_minutes` | 15 | Block window before a matching event |
| `rule_b_buffer_after_minutes` | 30 | Block window after a matching event |
| `rule_b_min_impact` | High | Minimum impact: High / Medium / Low |
| `rule_b_currencies` | USD, EUR | Currencies that matter (empty = all) |
| `rule_b_allowed_magics` | *(empty)* | Magics still allowed during news (empty = block all). Add a magic here when you find a strategy that works during news. |
| `rule_b_calendar_refresh_minutes` | 60 | How often the FF feed cache is refreshed |
| `rule_c_enabled` | true | Pre-market assessment flag on/off |
| `rule_c_minutes_before_open` | 30 | ACTIVE window before the open |
| `context_history_enabled` | true | Append every cycle's context to context_log.jsonl |
| `context_retention_days` | 14 | Date folders older than this are deleted |

### Calendar source

Free Forex Factory weekly feed (`nfs.faireconomy.media/ff_calendar_thisweek.json`,
no API key). Cached to disk; on fetch failure the stale cache is served and
`calendar_cache_age_minutes` in the context shows how old it is. TLS uses
the Windows certificate store via `truststore` (handles antivirus HTTPS
inspection).

---

## 2. Configuration file format — `ScheduleAndTime.txt`

Plain UTF-8, one `key = value` per line. Lines starting with `#` and blank
lines are ignored. Keys are case-insensitive.

```
# Master toggle. When false, the module always allows the cycle.
enabled = true

# Trading window in 24h HH:MM. Crossing midnight is supported
# (e.g. window_start=22:00 window_end=06:00 -> active overnight).
window_start = 00:00
window_end   = 23:59

# Which clock to evaluate the window against:
#   local  - the PC's local time
#   utc    - UTC
#   broker - the MT5 server's clock (falls back to 'local' if MT5 is unreachable)
timezone = local

# Days the pipeline is allowed to run.
# Mon=0  Tue=1  Wed=2  Thu=3  Fri=4  Sat=5  Sun=6
allowed_days = 0,1,2,3,4,5,6

# Optional calendar holidays. Comma-, semicolon-, or newline-separated.
holidays =

# Action when the gate fails:
#   halt - exits non-zero so the orchestrator stops the rest of the cycle
#   note - logs and exits 0 (advisory: pipeline continues)
out_of_window_action = halt
```

### Field reference

| Key | Type | Default | Notes |
|-----|------|---------|-------|
| `enabled` | bool | `true` | `true`/`false`. When false, the module short-circuits to ALLOWED. |
| `window_start` | `HH:MM` | `00:00` | 24-hour. Invalid values silently fall back to `00:00`. |
| `window_end` | `HH:MM` | `23:59` | Same rules. If start > end, the window wraps around midnight. |
| `timezone` | enum | `local` | `local` / `utc` / `broker`. |
| `allowed_days` | int list | `0,1,2,3,4,5,6` | Mon=0 … Sun=6. Comma- or semicolon-separated. Empty list keeps default. |
| `holidays` | date list | *(empty)* | `YYYY-MM-DD` dates. Comma-, semicolon-, or newline-separated. Invalid entries dropped. |
| `out_of_window_action` | enum | `halt` | `halt` (stop cycle) or `note` (advisory only). |

### Fallback discipline

- **Missing file**: every default applied → cycle always allowed.
- **Missing line**: that single field uses its default; other lines parsed normally.
- **Malformed value**: that single field uses its default. The module never raises on a per-field error.
- **Whole-file read error** (permissions, encoding): logged as a warning; cycle is allowed.

The principle: **a typo in a config file must never lock you out of trading**.

---

## 3. State file — `ScheduleAndTime.state.txt`

Written every time `main.py` runs, regardless of the decision. Used by the
GUI's *Schedule & Time* tab to surface the last gate verdict without
having to open the logs.

```
last_check = 2026-06-09 09:15:00
tz         = local
in_window  = true
reason     = ok
action     = continue
```

| Key | Meaning |
|-----|---------|
| `last_check` | When the module ran. |
| `tz` | Timezone used. Includes `broker_fallback_local` if MT5 was unreachable. |
| `in_window` | `true` if the cycle was allowed. |
| `reason` | Short machine token: `ok` / `module_disabled` / `day_not_allowed_<day>` / `holiday_<date>` / `outside_window_<HH:MM>-<HH:MM>[_wrap]`. |
| `action` | `continue` or `halt`. `continue` is logged for both successful gates AND for `out_of_window_action=note`. |

---

## 4. Behaviour

On every cycle, **Step 1** runs `main.py`:

1. Load `ScheduleAndTime.txt`.
2. Resolve "now" in the configured timezone. If `broker` was requested and MT5 isn't reachable, fall back to local time with a warning.
3. Apply gates in order:
   - `enabled = false` → always allow.
   - Weekday not in `allowed_days` → reject.
   - Date in `holidays` → reject.
   - Time outside `[window_start, window_end]` → reject. Wrap-around supported.
4. Write the state file.
5. Exit:
   - **0** if the gate passed, or if it failed but `out_of_window_action = note`.
   - **1** only when the gate failed AND `out_of_window_action = halt`.

A `1` exit stops the orchestrator's current cycle at Step 1; the
remaining 8 steps are skipped. The next cycle re-runs from Step 1.

---

## 5. Common configurations

### 24/7 (default — module is effectively off)

```
enabled = true
window_start = 00:00
window_end   = 23:59
allowed_days = 0,1,2,3,4,5,6
```

### Weekdays only, 09:00–17:00 local

```
window_start = 09:00
window_end   = 17:00
allowed_days = 0,1,2,3,4
out_of_window_action = halt
```

### London + New York overlap (13:00–17:00 UTC), Mon–Fri

```
timezone     = utc
window_start = 13:00
window_end   = 17:00
allowed_days = 0,1,2,3,4
```

### Asian session that wraps midnight (broker time)

```
timezone     = broker
window_start = 22:00
window_end   = 06:00
allowed_days = 0,1,2,3,4
```

### Skip Christmas + New Year's Day

```
holidays = 2026-12-25, 2027-01-01
```

### Advisory only (don't actually stop cycles, just log)

```
out_of_window_action = note
```

---

## 6. Disabling the module without removing it

Two ways:

- **Uncheck "Step 1: Schedule And Time"** in the orchestrator's *Main Orchestrator* tab. The orchestrator skips the step entirely; the gate is never evaluated.
- **Set `enabled = false`** in `ScheduleAndTime.txt`. The step still runs but always exits 0. Useful when you want the state file kept up-to-date but no gating.

---

## 7. Integration notes

- The module is **pure Python + `MetaTrader5` (optional)**. No new dependencies on top of what the project already installs.
- `MetaTrader5` is only imported inside `_broker_time()` when `timezone = broker`. If the package isn't installed, the broker branch silently falls back to `local`.
- Subprocess-friendly: launched by the orchestrator the same way as every other step. Inherits its own `Logs/` folder.
- No state is kept in memory between cycles; every cycle is a fresh read of the config.
- The orchestrator GUI's *Schedule & Time* tab is the recommended way to edit the config. Manual editing of `ScheduleAndTime.txt` is also supported.

---

## 8. Future versions (out of scope for V0.0.1)

- **Per-step overrides** — e.g. `step_5_max_minutes_between_runs = 15` so AI Agent only runs every 15 min while Gathering runs every cycle.
- **Trading-session presets** — one-click "London" / "New York" / "Tokyo" templates.
- **Holiday import** — pick a country code, auto-populate holidays from a public calendar.
- **Status panel auto-refresh** — the GUI currently shows the state file on Reload from Disk; future versions could poll.

# Timeframe Configuration Guide

_Last updated: 2026-05-30 — applies to AI Agent V0.1.12_

---

## 1. What Is `Timeframe.txt`?

`Data/Config/Timeframe.txt` controls **which chart periods** the
`Gathering InformationV0.1.3` module downloads from MetaTrader 5.

The Gathering module reads this file at startup and loops through
every symbol × every timeframe, saving one CSV file per combination
under `Data/Market Data/{SYMBOL}/{TF}/`.

---

## 2. Valid MT5 Timeframe Codes

MetaTrader 5 only supports the following period identifiers.
**Only use codes from this table** — any other value is silently skipped
with an error logged.

### Minute timeframes

| Code  | Period        |
|-------|---------------|
| `M1`  | 1 minute      |
| `M2`  | 2 minutes     |
| `M3`  | 3 minutes     |
| `M4`  | 4 minutes     |
| `M5`  | 5 minutes     |
| `M6`  | 6 minutes     |
| `M10` | 10 minutes    |
| `M12` | 12 minutes    |
| `M15` | 15 minutes    |
| `M20` | 20 minutes    |
| `M30` | 30 minutes    |

### Hour timeframes

| Code  | Period   |
|-------|----------|
| `H1`  | 1 hour   |
| `H2`  | 2 hours  |
| `H3`  | 3 hours  |
| `H4`  | 4 hours  |
| `H6`  | 6 hours  |
| `H8`  | 8 hours  |
| `H12` | 12 hours |

> ⚠️ **`H5` does not exist in MT5.** There is no 5-hour candle.
> Use `H4` (4 h) or `H6` (6 h) as the closest alternatives.

### Daily / Weekly / Monthly

| Code       | Period  |
|------------|---------|
| `D1`       | 1 day   |
| `W1`       | 1 week  |
| `MN`       | 1 month |

---

## 3. File Format Rules

- One timeframe code per line.
- Codes are **case-insensitive** (the script normalises to upper-case).
- Blank lines and trailing spaces are ignored automatically.
- No commas, no quotes — plain text only.

**Example `Timeframe.txt`:**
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

---

## 4. Re-Download Frequency (Freshness Rules)

The module never re-downloads data that is already current for the
current candle period. The table below shows the rule applied by
`should_download()` in `mt5_client.py`:

| Timeframe     | Downloads once per …                  |
|---------------|---------------------------------------|
| `MN` / `MN1`  | Calendar month                        |
| `W1`          | ISO calendar week                     |
| `D1`          | Calendar day                          |
| `H12`         | 12-hour block (00–12, 12–24)         |
| `H8`          | 8-hour block  (00–08, 08–16, 16–24) |
| `H6`          | 6-hour block  (00–06, 06–12, …)     |
| `H4`          | 4-hour block  (00–04, 04–08, …)     |
| `H3`          | 3-hour block                          |
| `H2`          | 2-hour block                          |
| `H1`          | Hour                                  |
| `M30`         | 30-minute block                       |
| `M20`         | 20-minute block                       |
| `M15`         | 15-minute block                       |
| `M12`         | 12-minute block                       |
| `M10`         | 10-minute block                       |
| `M6`          | 6-minute block                        |
| `M5`          | 5-minute block                        |
| `M4`          | 4-minute block                        |
| `M3`          | 3-minute block                        |
| `M2`          | 2-minute block                        |
| `M1`          | Minute                                |

If a matching file already exists for the current period the download
is **SKIPPED** (no API call, no overwrite). This protects against
re-running the Gathering module multiple times within the same candle.

---

## 5. Output File Naming

Every downloaded CSV is saved as:

```
Data/Market Data/{SYMBOL}/{TF}/{SYMBOL}_{TF}_{YYYYMMDD}_{HHMMSS}.csv
```

**Example:**
```
Data/Market Data/EURUSD.a/H4/EURUSD.a_H4_20260530_083012.csv
```

The `should_download` freshness check reads the `{YYYYMMDD}_{HHMMSS}`
portion of the filename to determine whether the file belongs to the
current candle period.

---

## 6. How to Add or Remove a Timeframe

1. Open `Data/Config/Timeframe.txt`.
2. Add or remove a line with the desired code (see §2 for valid codes).
3. Save the file — no code changes required.
4. Re-run `Gathering InformationV0.1.3/main.py`.

The module reads the file fresh on every execution, so the change takes
effect immediately on the next run.

---

## 7. Common Mistakes

| Mistake | Symptom | Fix |
|---------|---------|-----|
| Using `H5` | `❌ 'H5' is not a valid MT5 timeframe` in the log | Replace with `H4` or `H6` |
| Trailing spaces in the file | None — stripped automatically | — |
| Mixing commas and newlines | Works — commas are converted to newlines by the parser | Prefer one code per line for clarity |
| Duplicate codes | Downloads once, second pass is SKIPPED | Remove the duplicate |

---

## 8. Relationship to Other Modules

| Module | How it uses `Timeframe.txt` |
|--------|-----------------------------|
| **Gathering InformationV0.1.3** | Reads the list and downloads one CSV per symbol × TF |
| **Elaborate CSV V0.1.3** | Processes whatever CSVs Gathering wrote — no direct read |
| **Elaborate Indicator V0.0.1** | Same as above |
| **AI AgentV0.1.3** | Reads the processed CSVs; no direct read of `Timeframe.txt` |
| **Execution V 0.1.6** | Derives the *shortest* active TF as the signal freshness gate |

# ─────────────────────────────────────────────
#  Performance Review / attribution.py
#  Pure analytics over Data/History Operations/deals_history.csv.
#
#  Pipeline: raw MT5 deals -> closed trades (grouped by position_id) ->
#  stat tables per magic / symbol / magic+symbol / weekday.
#  No I/O besides reading the CSV; everything testable with synthetic data.
# ─────────────────────────────────────────────

import math
from typing import Dict, List, Optional

import pandas as pd

# MT5 constants (numeric values, avoids importing MetaTrader5 here)
DEAL_TYPE_BUY = 0
DEAL_TYPE_SELL = 1
DEAL_ENTRY_IN = 0
DEAL_ENTRY_OUT = 1

STRATEGY_NAMES = {
    100: "Trend Follower",
    200: "Mean Reversion",
    300: "Breakout Hunter",
    400: "SuperTrend",
    500: "Gap Fill",
    600: "AI SuperTrend",
}


def load_deals(csv_path) -> Optional[pd.DataFrame]:
    """Read the consolidated deals CSV; None when missing/empty/unusable."""
    try:
        df = pd.read_csv(csv_path)
    except (FileNotFoundError, OSError, pd.errors.EmptyDataError):
        return None
    required = {"position_id", "type", "entry", "profit", "time"}
    if df.empty or not required.issubset(df.columns):
        return None
    df["time"] = pd.to_datetime(df["time"], errors="coerce")
    return df


def build_trades(deals: pd.DataFrame) -> pd.DataFrame:
    """
    Collapse raw deals into one row per CLOSED position.

    A position is closed when it has at least one OUT deal. Profit is the
    sum of profit + commission + swap + fee across ALL the position's deals
    (commission usually sits on the IN deal, profit on the OUT deal).
    """
    df = deals[deals["type"].isin([DEAL_TYPE_BUY, DEAL_TYPE_SELL])].copy()
    if df.empty:
        return pd.DataFrame()

    for col in ("commission", "swap", "fee"):
        if col not in df.columns:
            df[col] = 0.0
        df[col] = pd.to_numeric(df[col], errors="coerce").fillna(0.0)
    df["profit"] = pd.to_numeric(df["profit"], errors="coerce").fillna(0.0)
    df["net"] = df["profit"] + df["commission"] + df["swap"] + df["fee"]

    rows: List[dict] = []
    for pos_id, grp in df.groupby("position_id"):
        outs = grp[grp["entry"] == DEAL_ENTRY_OUT]
        if outs.empty:
            continue        # still open - not attributable yet
        ins = grp[grp["entry"] == DEAL_ENTRY_IN]
        first = ins.iloc[0] if not ins.empty else grp.iloc[0]

        magics = [int(m) for m in grp.get("magic", pd.Series()).fillna(0) if int(m) != 0]
        magic = magics[0] if magics else 0

        rows.append({
            "position_id": pos_id,
            "symbol": str(first.get("symbol", "?")),
            "magic": magic,
            "direction": "BUY" if int(first["type"]) == DEAL_TYPE_BUY else "SELL",
            "volume": float(ins["volume"].sum()) if not ins.empty else 0.0,
            "open_time": (ins["time"].min() if not ins.empty else grp["time"].min()),
            "close_time": outs["time"].max(),
            "net_profit": float(grp["net"].sum()),
        })

    trades = pd.DataFrame(rows)
    if not trades.empty:
        trades = trades.sort_values("close_time").reset_index(drop=True)
        trades["weekday"] = trades["open_time"].dt.day_name()
    return trades


def _max_drawdown(net_series: pd.Series) -> float:
    """Max peak-to-trough drop of the cumulative P/L curve."""
    equity = net_series.cumsum()
    peak = equity.cummax()
    return float((peak - equity).max() or 0.0)


def stats_for(trades: pd.DataFrame, group_cols: List[str]) -> pd.DataFrame:
    """One stats row per group (e.g. per magic, per symbol)."""
    out = []
    for keys, grp in trades.groupby(group_cols):
        if not isinstance(keys, tuple):
            keys = (keys,)
        wins = grp[grp["net_profit"] > 0]
        losses = grp[grp["net_profit"] < 0]
        gross_win = float(wins["net_profit"].sum())
        gross_loss = float(losses["net_profit"].sum())   # negative
        n = len(grp)
        row = dict(zip(group_cols, keys))
        row.update({
            "trades": n,
            "wins": len(wins),
            "losses": len(losses),
            "win_rate_pct": round(100.0 * len(wins) / n, 1) if n else 0.0,
            "net_profit": round(float(grp["net_profit"].sum()), 2),
            "gross_profit": round(gross_win, 2),
            "gross_loss": round(gross_loss, 2),
            "profit_factor": (round(gross_win / abs(gross_loss), 2)
                              if gross_loss < 0 else None),
            "avg_win": round(float(wins["net_profit"].mean()), 2) if len(wins) else 0.0,
            "avg_loss": round(float(losses["net_profit"].mean()), 2) if len(losses) else 0.0,
            "expectancy": round(float(grp["net_profit"].mean()), 2) if n else 0.0,
            "largest_win": round(float(grp["net_profit"].max()), 2) if n else 0.0,
            "largest_loss": round(float(grp["net_profit"].min()), 2) if n else 0.0,
            "max_drawdown": round(_max_drawdown(grp["net_profit"]), 2),
        })
        out.append(row)
    result = pd.DataFrame(out)
    if not result.empty:
        result = result.sort_values("net_profit", ascending=False).reset_index(drop=True)
    return result


def _clean_records(df: pd.DataFrame) -> List[dict]:
    """
    DataFrame -> list of dicts with NaN/inf converted to None.
    pandas coerces None to NaN inside float columns; json.dump would then
    emit the literal `NaN`, which browsers reject as invalid JSON.
    """
    records = df.to_dict(orient="records")
    for rec in records:
        for k, v in rec.items():
            if isinstance(v, float) and (math.isnan(v) or math.isinf(v)):
                rec[k] = None
    return records


def build_report(trades: pd.DataFrame, min_trades_warning: int = 20) -> Dict:
    """Full report dict - serialized verbatim to performance_report.json."""
    if trades.empty:
        return {"status": "no_closed_trades", "tables": {}}

    by_magic = stats_for(trades, ["magic"])
    by_magic["strategy"] = by_magic["magic"].map(
        lambda m: STRATEGY_NAMES.get(int(m), f"Magic {m}"))
    by_magic["low_sample"] = by_magic["trades"] < min_trades_warning

    report = {
        "status": "ok",
        "generated_at": pd.Timestamp.now().isoformat(),
        "window": {
            "first_trade": str(trades["open_time"].min()),
            "last_trade": str(trades["close_time"].max()),
            "closed_trades": int(len(trades)),
            "total_net_profit": round(float(trades["net_profit"].sum()), 2),
        },
        "min_trades_warning": min_trades_warning,
        "tables": {
            "by_magic": _clean_records(by_magic),
            "by_symbol": _clean_records(stats_for(trades, ["symbol"])),
            "by_magic_symbol": _clean_records(stats_for(trades, ["magic", "symbol"])),
            "by_weekday": _clean_records(stats_for(trades, ["weekday"])),
        },
    }
    return report


def render_text(report: Dict) -> str:
    """Human-readable version of the report for performance_report.txt."""
    if report.get("status") != "ok":
        return ("PERFORMANCE REVIEW\n==================\n"
                "No closed trades found yet. The report will populate once\n"
                "History Operations has synced completed trades.\n")

    w = report["window"]
    lines = [
        "PERFORMANCE REVIEW",
        "==================",
        f"Generated:    {report['generated_at']}",
        f"Trade window: {w['first_trade']}  ->  {w['last_trade']}",
        f"Closed trades: {w['closed_trades']}   Total net P/L: {w['total_net_profit']}",
        "",
        "NOTE: rows with fewer than "
        f"{report['min_trades_warning']} trades are statistically weak - "
        "treat their numbers as provisional.",
    ]

    def table(title, rows, cols):
        lines.append("")
        lines.append(title)
        lines.append("-" * len(title))
        if not rows:
            lines.append("(empty)")
            return
        header = " | ".join(f"{c:>12}" for c in cols)
        lines.append(header)
        for r in rows:
            lines.append(" | ".join(f"{str(r.get(c, '')):>12}" for c in cols))

    table(
        "BY STRATEGY (magic)",
        report["tables"]["by_magic"],
        ["magic", "strategy", "trades", "win_rate_pct", "net_profit",
         "profit_factor", "expectancy", "max_drawdown", "low_sample"],
    )
    table(
        "BY SYMBOL",
        report["tables"]["by_symbol"],
        ["symbol", "trades", "win_rate_pct", "net_profit", "profit_factor",
         "expectancy"],
    )
    table(
        "BY STRATEGY x SYMBOL",
        report["tables"]["by_magic_symbol"],
        ["magic", "symbol", "trades", "win_rate_pct", "net_profit",
         "profit_factor"],
    )
    table(
        "BY WEEKDAY (open time)",
        report["tables"]["by_weekday"],
        ["weekday", "trades", "win_rate_pct", "net_profit", "profit_factor"],
    )
    lines.append("")
    return "\n".join(lines)

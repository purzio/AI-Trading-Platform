# ─────────────────────────────────────────────
#  ScheduleAndTime V0.0.1 / scheduler.py
#  Pure decision logic. No subprocess, no Tk, no orchestrator imports.
#
#  Public surface:
#      load_config(path)                 -> ScheduleConfig
#      current_time(tz_mode, symbols)    -> (datetime, tz_label)
#      decide_gate(cfg, now)             -> (allow: bool, reason: str)
#      write_state(path, state_dict)     -> None
#
#  Discipline:
#      Missing or malformed config NEVER halts a cycle.  Field-level fallbacks
#      are applied silently; whole-file errors raise so the caller can log and
#      allow the cycle.
# ─────────────────────────────────────────────

from dataclasses import dataclass, field
from datetime import datetime, time
from pathlib import Path
from typing import List, Optional, Set, Tuple


@dataclass
class ScheduleConfig:
    """In-memory representation of Data/Config/ScheduleAndTime.txt."""
    enabled: bool = True
    window_start: time = time(0, 0)
    window_end: time = time(23, 59)
    timezone: str = "local"        # local | utc | broker
    allowed_days: Set[int] = field(default_factory=lambda: {0, 1, 2, 3, 4, 5, 6})
    holidays: List[str] = field(default_factory=list)   # "YYYY-MM-DD" strings
    out_of_window_action: str = "halt"   # halt | note


# ── Field parsers (each isolated so one bad field can't blow up the rest) ──
def _parse_hhmm(s: str, default: time) -> time:
    try:
        h_s, m_s = s.strip().split(":")
        h, m = int(h_s), int(m_s)
        if 0 <= h <= 23 and 0 <= m <= 59:
            return time(h, m)
    except (ValueError, AttributeError):
        pass
    return default


def _parse_bool(s: str, default: bool) -> bool:
    s = str(s).strip().lower()
    if s in ("true", "1", "yes", "on", "enabled"):
        return True
    if s in ("false", "0", "no", "off", "disabled"):
        return False
    return default


def _parse_day_set(s: str) -> Set[int]:
    out: Set[int] = set()
    for part in str(s).replace(";", ",").split(","):
        part = part.strip()
        if not part:
            continue
        try:
            n = int(part)
            if 0 <= n <= 6:
                out.add(n)
        except ValueError:
            continue
    return out


def _parse_holidays(s: str) -> List[str]:
    """Accept comma-, semicolon-, or newline-separated YYYY-MM-DD."""
    out: List[str] = []
    seen: Set[str] = set()
    raw = str(s).replace(";", ",").replace("\n", ",")
    for part in raw.split(","):
        part = part.strip()
        if not part:
            continue
        try:
            datetime.strptime(part, "%Y-%m-%d")
        except ValueError:
            continue
        if part not in seen:
            seen.add(part)
            out.append(part)
    return out


# ── Config loader ──
def load_config(path: Path) -> ScheduleConfig:
    """
    Read Data/Config/ScheduleAndTime.txt.

    Missing file -> all defaults (always-allow). Field-level errors fall back
    silently to the corresponding default; the cycle never aborts because of
    a malformed line.
    """
    cfg = ScheduleConfig()
    if not path.exists():
        return cfg

    raw = {}
    with open(path, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            raw[k.strip().lower()] = v.strip()

    if "enabled" in raw:
        cfg.enabled = _parse_bool(raw["enabled"], cfg.enabled)
    if "window_start" in raw:
        cfg.window_start = _parse_hhmm(raw["window_start"], cfg.window_start)
    if "window_end" in raw:
        cfg.window_end = _parse_hhmm(raw["window_end"], cfg.window_end)
    if "timezone" in raw:
        tz = raw["timezone"].lower()
        if tz in ("local", "utc", "broker"):
            cfg.timezone = tz
    if "allowed_days" in raw:
        days = _parse_day_set(raw["allowed_days"])
        if days:
            cfg.allowed_days = days
    if "holidays" in raw:
        cfg.holidays = _parse_holidays(raw["holidays"])
    if "out_of_window_action" in raw:
        action = raw["out_of_window_action"].lower()
        if action in ("halt", "note"):
            cfg.out_of_window_action = action

    return cfg


# ── Time resolution ──
def _broker_time(symbols_file: Optional[Path]) -> Optional[datetime]:
    """
    Return the broker server's clock by reading the most recent tick time for
    any configured symbol. Returns None if MetaTrader5 isn't importable, the
    terminal isn't reachable, or no symbol returns a usable tick.
    """
    try:
        import MetaTrader5 as mt5  # local import - module is optional here
    except ImportError:
        return None

    if not mt5.initialize():
        return None

    try:
        candidates: List[str] = []
        if symbols_file and symbols_file.exists():
            with open(symbols_file, "r", encoding="utf-8") as f:
                candidates = [s.strip() for s in f if s.strip()]
        # Common fallbacks in case Symbols.txt is empty.
        candidates += ["EURUSD", "EURUSD.a", "BTCUSD", "XAUUSD", "USTEC"]

        for sym in candidates:
            tick = mt5.symbol_info_tick(sym)
            if tick is not None and getattr(tick, "time", 0):
                return datetime.fromtimestamp(int(tick.time))
    finally:
        mt5.shutdown()

    return None


def current_time(tz_mode: str,
                 symbols_file: Optional[Path] = None) -> Tuple[datetime, str]:
    """
    Resolve "now" in the requested timezone.

    Returns (datetime, tz_label). The label diverges from `tz_mode` only when
    we had to fall back, e.g. "broker_fallback_local" if MT5 was unreachable.
    """
    tz_mode = (tz_mode or "local").lower()
    if tz_mode == "utc":
        return datetime.utcnow(), "utc"
    if tz_mode == "broker":
        bt = _broker_time(symbols_file)
        if bt is not None:
            return bt, "broker"
        return datetime.now(), "broker_fallback_local"
    return datetime.now(), "local"


# ── Gate decision ──
def decide_gate(cfg: ScheduleConfig, now: datetime) -> Tuple[bool, str]:
    """
    Evaluate the gates in order and return (allow, machine_reason).

    Order:
        1. enabled       -> if False, always allow (module is a no-op).
        2. day-of-week   -> reject if weekday() not in allowed_days.
        3. holiday       -> reject if date matches.
        4. time window   -> reject if outside [window_start, window_end].
                            Wrap-around windows (start > end) are supported.
    """
    if not cfg.enabled:
        return True, "module_disabled"

    if now.weekday() not in cfg.allowed_days:
        return False, f"day_not_allowed_{now.strftime('%A').lower()}"

    date_str = now.strftime("%Y-%m-%d")
    if date_str in cfg.holidays:
        return False, f"holiday_{date_str}"

    cur = now.time()
    start, end = cfg.window_start, cfg.window_end

    if start <= end:
        # Non-wrapping window
        if not (start <= cur <= end):
            return False, f"outside_window_{start.strftime('%H:%M')}-{end.strftime('%H:%M')}"
    else:
        # Wraps midnight (e.g. start=22:00, end=06:00 -> active across midnight)
        if not (cur >= start or cur <= end):
            return False, (
                f"outside_window_{start.strftime('%H:%M')}-{end.strftime('%H:%M')}_wrap"
            )

    return True, "ok"


# ── State writer ──
def write_state(path: Path, state: dict) -> None:
    """Persist the last-decision dict as flat key=value lines."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        for k, v in state.items():
            f.write(f"{k} = {v}\n")

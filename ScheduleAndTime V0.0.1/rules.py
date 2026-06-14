# ─────────────────────────────────────────────
#  ScheduleAndTime V0.0.1 / rules.py
#  Market-context rule engine: Rule A (Monday gap), Rule B (news buffer),
#  Rule C (pre-market assessment). Pure functions - no I/O except config
#  loading, so everything is unit-testable with synthetic clocks/events.
#
#  Output contract: build_context() returns the dict that is serialized
#  verbatim to Data/TimeAndSchedule/<DD_MM_YYYY>/market_context.json.
#  Consumers (AI Strategy, future modules) read the `restrictions` list:
#  each entry says which symbols it covers, which magics stay allowed,
#  and when it expires. New rules = new entries; consumers need no code
#  change to honor them.
# ─────────────────────────────────────────────

from dataclasses import dataclass, field
from datetime import datetime, time, timedelta, timezone
from pathlib import Path
from typing import List, Optional, Tuple

IMPACT_RANK = {"HOLIDAY": 0, "LOW": 1, "MEDIUM": 2, "HIGH": 3}


# ── Config ──
@dataclass
class RulesConfig:
    # Market session (anchored to market_tz, NOT the local PC clock)
    market_tz: str = "America/New_York"
    premarket_start: time = time(9, 0)
    market_open: time = time(9, 30)
    market_close: time = time(16, 0)

    # Rule A - Monday gap
    rule_a_enabled: bool = True
    rule_a_restriction_minutes: int = 60
    rule_a_gap_magics: List[int] = field(default_factory=lambda: [500])
    rule_a_symbols: List[str] = field(
        default_factory=lambda: ["US30.a", "USTEC.a", "US500.a"])

    # Rule B - news buffer
    rule_b_enabled: bool = True
    rule_b_buffer_before_minutes: int = 15
    rule_b_buffer_after_minutes: int = 30
    rule_b_min_impact: str = "High"
    rule_b_currencies: List[str] = field(default_factory=lambda: ["USD", "EUR"])
    rule_b_allowed_magics: List[int] = field(default_factory=list)
    rule_b_calendar_refresh_minutes: int = 60

    # Rule C - pre-market assessment
    rule_c_enabled: bool = True
    rule_c_minutes_before_open: int = 30

    # Output
    context_history_enabled: bool = True
    context_retention_days: int = 14


def _to_bool(s, default):
    s = str(s).strip().lower()
    if s in ("true", "1", "yes", "on"):
        return True
    if s in ("false", "0", "no", "off"):
        return False
    return default


def _to_int(s, default):
    try:
        return int(str(s).strip())
    except (ValueError, TypeError):
        return default


def _to_hhmm(s, default):
    try:
        h, m = str(s).strip().split(":")
        h, m = int(h), int(m)
        if 0 <= h <= 23 and 0 <= m <= 59:
            return time(h, m)
    except (ValueError, AttributeError):
        pass
    return default


def _to_int_list(s):
    out = []
    for part in str(s).replace(";", ",").split(","):
        part = part.strip()
        if part.isdigit():
            out.append(int(part))
    return out


def _to_str_list(s):
    return [p.strip() for p in str(s).replace(";", ",").split(",") if p.strip()]


def load_rules_config(path: Path) -> RulesConfig:
    """Parse the rule_* keys out of Data/Config/ScheduleAndTime.txt.
    Field-level fallbacks; never raises on malformed lines."""
    cfg = RulesConfig()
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

    cfg.market_tz = raw.get("market_tz", cfg.market_tz) or cfg.market_tz
    cfg.premarket_start = _to_hhmm(raw.get("premarket_start"), cfg.premarket_start)
    cfg.market_open = _to_hhmm(raw.get("market_open"), cfg.market_open)
    cfg.market_close = _to_hhmm(raw.get("market_close"), cfg.market_close)

    cfg.rule_a_enabled = _to_bool(raw.get("rule_a_enabled"), cfg.rule_a_enabled)
    cfg.rule_a_restriction_minutes = _to_int(
        raw.get("rule_a_restriction_minutes"), cfg.rule_a_restriction_minutes)
    if "rule_a_gap_magics" in raw:
        magics = _to_int_list(raw["rule_a_gap_magics"])
        if magics:
            cfg.rule_a_gap_magics = magics
    if "rule_a_symbols" in raw:
        syms = _to_str_list(raw["rule_a_symbols"])
        if syms:
            cfg.rule_a_symbols = syms

    cfg.rule_b_enabled = _to_bool(raw.get("rule_b_enabled"), cfg.rule_b_enabled)
    cfg.rule_b_buffer_before_minutes = _to_int(
        raw.get("rule_b_buffer_before_minutes"), cfg.rule_b_buffer_before_minutes)
    cfg.rule_b_buffer_after_minutes = _to_int(
        raw.get("rule_b_buffer_after_minutes"), cfg.rule_b_buffer_after_minutes)
    if "rule_b_min_impact" in raw:
        imp = raw["rule_b_min_impact"].strip().capitalize()
        if imp.upper() in IMPACT_RANK:
            cfg.rule_b_min_impact = imp
    if "rule_b_currencies" in raw:
        cfg.rule_b_currencies = [c.upper() for c in _to_str_list(raw["rule_b_currencies"])]
    if "rule_b_allowed_magics" in raw:
        cfg.rule_b_allowed_magics = _to_int_list(raw["rule_b_allowed_magics"])
    cfg.rule_b_calendar_refresh_minutes = _to_int(
        raw.get("rule_b_calendar_refresh_minutes"), cfg.rule_b_calendar_refresh_minutes)

    cfg.rule_c_enabled = _to_bool(raw.get("rule_c_enabled"), cfg.rule_c_enabled)
    cfg.rule_c_minutes_before_open = _to_int(
        raw.get("rule_c_minutes_before_open"), cfg.rule_c_minutes_before_open)

    cfg.context_history_enabled = _to_bool(
        raw.get("context_history_enabled"), cfg.context_history_enabled)
    cfg.context_retention_days = _to_int(
        raw.get("context_retention_days"), cfg.context_retention_days)
    return cfg


# ── Timezone resolution ──
def get_market_zone(tz_name: str) -> Tuple[timezone, bool]:
    """
    Resolve an IANA zone (DST-aware). Returns (tzinfo, is_exact).
    On Windows the IANA database comes from the `tzdata` pip package;
    if it's missing we fall back to fixed UTC-5 (EST) and flag is_exact
    False so the context file shows the approximation.
    """
    try:
        from zoneinfo import ZoneInfo
        return ZoneInfo(tz_name), True
    except Exception:
        return timezone(timedelta(hours=-5), "EST_fixed"), False


# ── Market status ──
def market_status(now_market: datetime, cfg: RulesConfig) -> str:
    if now_market.weekday() >= 5:          # Sat/Sun
        return "CLOSED"
    cur = now_market.time()
    if cfg.premarket_start <= cur < cfg.market_open:
        return "PRE_MARKET"
    if cfg.market_open <= cur < cfg.market_close:
        return "OPEN"
    return "CLOSED"


# ── Rules ──
def rule_a_monday_gap(now_market: datetime, cfg: RulesConfig) -> Optional[dict]:
    """Monday [premarket_start, open + restriction_minutes) -> gap regime."""
    if not cfg.rule_a_enabled or now_market.weekday() != 0:
        return None
    start = now_market.replace(
        hour=cfg.premarket_start.hour, minute=cfg.premarket_start.minute,
        second=0, microsecond=0)
    open_dt = now_market.replace(
        hour=cfg.market_open.hour, minute=cfg.market_open.minute,
        second=0, microsecond=0)
    end = open_dt + timedelta(minutes=cfg.rule_a_restriction_minutes)
    if not (start <= now_market < end):
        return None
    return {
        "rule": "RULE_A_MONDAY_GAP",
        "symbols": list(cfg.rule_a_symbols),
        "allowed_magics": list(cfg.rule_a_gap_magics),
        "active_until_market": end.isoformat(),
        "reason": (
            f"Monday gap window {cfg.premarket_start.strftime('%H:%M')}-"
            f"open+{cfg.rule_a_restriction_minutes}min"
        ),
    }


def _matching_events(events: List[dict], cfg: RulesConfig) -> List[dict]:
    min_rank = IMPACT_RANK.get(cfg.rule_b_min_impact.upper(), 3)
    out = []
    for ev in events:
        if IMPACT_RANK.get(ev.get("impact", "").upper(), -1) < min_rank:
            continue
        if cfg.rule_b_currencies and ev.get("currency") not in cfg.rule_b_currencies:
            continue
        out.append(ev)
    return out


def rule_b_news_buffer(now_utc: datetime, events: List[dict],
                       cfg: RulesConfig) -> Tuple[Optional[dict], Optional[dict]]:
    """
    Returns (restriction_or_None, next_event_info_or_None).

    Restriction fires when a matching event falls inside
    [now - buffer_after, now + buffer_before] - i.e. we are within the
    danger window before OR after a release.
    """
    if not cfg.rule_b_enabled:
        return None, None

    matching = _matching_events(events, cfg)

    # Next upcoming matching event (info field, fires regardless of buffer)
    next_info = None
    for ev in matching:
        if ev["time_utc"] >= now_utc:
            next_info = {
                "name": ev["title"],
                "currency": ev["currency"],
                "impact": ev["impact"],
                "time_utc": ev["time_utc"].isoformat(),
                "countdown_minutes": round(
                    (ev["time_utc"] - now_utc).total_seconds() / 60.0, 1),
            }
            break

    window_start = now_utc - timedelta(minutes=cfg.rule_b_buffer_after_minutes)
    window_end = now_utc + timedelta(minutes=cfg.rule_b_buffer_before_minutes)
    in_window = [
        ev for ev in matching if window_start <= ev["time_utc"] <= window_end
    ]
    if not in_window:
        return None, next_info

    nearest = min(in_window, key=lambda ev: abs(ev["time_utc"] - now_utc))
    delta_min = (nearest["time_utc"] - now_utc).total_seconds() / 60.0
    timing = (f"in {delta_min:.0f} min" if delta_min >= 0
              else f"{-delta_min:.0f} min ago")
    expires = max(ev["time_utc"] for ev in in_window) + timedelta(
        minutes=cfg.rule_b_buffer_after_minutes)
    return {
        "rule": "RULE_B_NEWS_BUFFER",
        "symbols": "all",
        "allowed_magics": list(cfg.rule_b_allowed_magics),
        "active_until_market": expires.isoformat(),
        "reason": f"{nearest['currency']} {nearest['title']} ({timing})",
    }, next_info


def rule_c_premarket(now_market: datetime, cfg: RulesConfig) -> bool:
    """ACTIVE when within rule_c_minutes_before_open of the open (weekdays)."""
    if not cfg.rule_c_enabled or now_market.weekday() >= 5:
        return False
    open_dt = now_market.replace(
        hour=cfg.market_open.hour, minute=cfg.market_open.minute,
        second=0, microsecond=0)
    start = open_dt - timedelta(minutes=cfg.rule_c_minutes_before_open)
    return start <= now_market < open_dt


# ── Context assembly ──
def build_context(now_utc: datetime, cfg: RulesConfig, events: List[dict],
                  magic_universe: List[int],
                  calendar_age_minutes: Optional[float]) -> dict:
    zone, tz_exact = get_market_zone(cfg.market_tz)
    now_market = now_utc.astimezone(zone)

    status = market_status(now_market, cfg)
    restrictions = []
    rules_fired = []

    gap = rule_a_monday_gap(now_market, cfg)
    if gap:
        restrictions.append(gap)
        rules_fired.append("RULE_A_MONDAY_GAP")

    news_restriction, next_event = rule_b_news_buffer(now_utc, events, cfg)
    if news_restriction:
        restrictions.append(news_restriction)
        rules_fired.append("RULE_B_NEWS_BUFFER")

    premarket_active = rule_c_premarket(now_market, cfg)
    if premarket_active:
        rules_fired.append("RULE_C_PRE_MARKET")

    # Flat convenience fields (approved schema). `allowed_magics` reflects
    # GLOBAL restrictions only (news); the per-symbol gap restriction lives
    # in the restrictions list.
    block = news_restriction is not None and not cfg.rule_b_allowed_magics
    allowed_global = (list(cfg.rule_b_allowed_magics) if news_restriction
                      else list(magic_universe))

    return {
        "generated_at_local": datetime.now().astimezone().isoformat(),
        "generated_at_market": now_market.isoformat(),
        "market_tz": cfg.market_tz if tz_exact else f"{cfg.market_tz} (FALLBACK fixed UTC-5 - install 'tzdata')",
        "market_status": status,
        "active_strategy_regime": "GAP_STRATEGY_ONLY" if gap else "NORMAL",
        "restrict_other_strategies": gap is not None,
        "restriction_expires_at": gap["active_until_market"] if gap else None,
        "allowed_magics": allowed_global,
        "news_risk_status": "HIGH_WARNING" if news_restriction else "CLEAR",
        "block_new_executions": block,
        "next_high_impact_event": next_event,
        "pre_market_assessment": "ACTIVE" if premarket_active else "INACTIVE",
        "calendar_cache_age_minutes": (
            round(calendar_age_minutes, 1) if calendar_age_minutes is not None else None),
        "rules_fired": rules_fired,
        "restrictions": restrictions,
    }

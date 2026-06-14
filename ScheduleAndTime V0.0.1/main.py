# ─────────────────────────────────────────────
#  ScheduleAndTime V0.0.1 / main.py
#  Pipeline step entry: gate the current cycle on time/day/holiday filters.
#
#  Exit codes (consumed by Main Orchestrator/mainOrchestrator.py):
#       0  -> orchestrator continues with the next step
#       1  -> orchestrator stops the cycle (only when action=halt AND gate fails)
#
#  Reads:   Data/Config/ScheduleAndTime.txt
#  Writes:  Data/Config/ScheduleAndTime.state.txt   (for the GUI status panel)
#  Logs:    ScheduleAndTime V0.0.1/Logs/log_YYYY_MM_DD.txt
# ─────────────────────────────────────────────

import logging
import sys
from datetime import datetime
from pathlib import Path

# Allow `from scheduler import ...` when launched via subprocess from anywhere.
_HERE = Path(__file__).resolve().parent
if str(_HERE) not in sys.path:
    sys.path.insert(0, str(_HERE))

from scheduler import (        # noqa: E402  (after sys.path tweak)
    current_time,
    decide_gate,
    load_config,
    write_state,
)
import json                     # noqa: E402
import shutil                   # noqa: E402
from datetime import timezone   # noqa: E402

import calendar_client          # noqa: E402
import rules                    # noqa: E402


# ── Path setup (mirrors the other modules' conventions) ──
script_dir   = _HERE
project_root = script_dir.parent
CONFIG_DIR   = project_root / "Data" / "Config"
LOGS_DIR     = script_dir / "Logs"

CONFIG_FILE  = CONFIG_DIR / "ScheduleAndTime.txt"
STATE_FILE   = CONFIG_DIR / "ScheduleAndTime.state.txt"
SYMBOLS_FILE = CONFIG_DIR / "Symbols.txt"
OPCHECK_FILE = CONFIG_DIR / "ConfigOperationCheck.txt"

TIMEANDSCHEDULE_DIR = project_root / "Data" / "TimeAndSchedule"
CALENDAR_CACHE      = TIMEANDSCHEDULE_DIR / "calendar_cache.json"

LOGS_DIR.mkdir(parents=True, exist_ok=True)


def setup_logger() -> logging.Logger:
    log_path = LOGS_DIR / f"log_{datetime.now().strftime('%Y_%m_%d')}.txt"
    logger = logging.getLogger("ScheduleAndTime")
    if logger.handlers:
        return logger
    logger.setLevel(logging.INFO)
    fmt = logging.Formatter("%(asctime)s [%(levelname)s] %(message)s")
    fh = logging.FileHandler(log_path, encoding="utf-8")
    fh.setFormatter(fmt)
    sh = logging.StreamHandler(sys.stdout)
    sh.setFormatter(fmt)
    logger.addHandler(fh)
    logger.addHandler(sh)
    return logger


def _magic_universe() -> list:
    """All configured strategy magics, from ConfigOperationCheck.txt's
    active_magic_numbers line. Falls back to the five built-ins."""
    fallback = [100, 200, 300, 400, 500]
    try:
        with open(OPCHECK_FILE, "r", encoding="utf-8") as f:
            for line in f:
                if "=" not in line:
                    continue
                k, v = line.split("=", 1)
                if k.strip().lower().replace(" ", "_") == "active_magic_numbers":
                    magics = [
                        int(p.strip()) for p in v.replace(";", ",").split(",")
                        if p.strip().isdigit()
                    ]
                    return magics or fallback
    except OSError:
        pass
    return fallback


def _prune_context_folders(retention_days: int, logger) -> None:
    """Delete Data/TimeAndSchedule/DD_MM_YYYY folders older than retention."""
    if retention_days <= 0 or not TIMEANDSCHEDULE_DIR.exists():
        return
    cutoff = datetime.now().timestamp() - retention_days * 86400
    for child in TIMEANDSCHEDULE_DIR.iterdir():
        if not child.is_dir():
            continue
        try:
            datetime.strptime(child.name, "%d_%m_%Y")   # only date folders
        except ValueError:
            continue
        try:
            if child.stat().st_mtime < cutoff:
                shutil.rmtree(child)
                logger.info(f"Retention: removed old context folder {child.name}")
        except OSError as e:
            logger.warning(f"Retention: could not remove {child.name}: {e}")


def produce_market_context(logger) -> None:
    """
    Build and persist market_context.json for the current cycle.
    Runs regardless of the gate outcome so 'what does the system believe
    right now' is always inspectable. Failures are logged, never raised:
    context production must not affect the gate's exit code.
    """
    rules_cfg = rules.load_rules_config(CONFIG_FILE)

    events, cal_age = calendar_client.get_events(
        CALENDAR_CACHE, rules_cfg.rule_b_calendar_refresh_minutes, logger)
    if not events:
        logger.warning(
            "No calendar events available (feed unreachable and no cache). "
            "Rule B will report CLEAR this cycle."
        )

    now_utc = datetime.now(timezone.utc)
    context = rules.build_context(
        now_utc, rules_cfg, events, _magic_universe(), cal_age)

    date_folder = TIMEANDSCHEDULE_DIR / datetime.now().strftime("%d_%m_%Y")
    date_folder.mkdir(parents=True, exist_ok=True)

    out_path = date_folder / "market_context.json"
    tmp = out_path.with_suffix(".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(context, f, indent=2)
    tmp.replace(out_path)

    if rules_cfg.context_history_enabled:
        with open(date_folder / "context_log.jsonl", "a", encoding="utf-8") as f:
            f.write(json.dumps(context) + "\n")

    _prune_context_folders(rules_cfg.context_retention_days, logger)

    logger.info(
        f"Market context written: status={context['market_status']}  "
        f"regime={context['active_strategy_regime']}  "
        f"news={context['news_risk_status']}  "
        f"rules_fired={context['rules_fired'] or ['none']}"
    )
    nxt = context.get("next_high_impact_event")
    if nxt:
        logger.info(
            f"Next high-impact event: {nxt['currency']} {nxt['name']} "
            f"in {nxt['countdown_minutes']:.0f} min"
        )


def main() -> int:
    logger = setup_logger()
    print("=" * 60)
    print(f"  ScheduleAndTime V0.0.1 - {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    print("=" * 60)

    # ── Market-context production (always runs, even when the gate halts) ──
    try:
        produce_market_context(logger)
    except Exception as e:
        logger.warning(f"Market-context production failed ({e}). Gate continues.")

    # 1. Load config (resilient: whole-file errors fall through and the cycle
    #    is allowed; field-level errors are silently defaulted).
    try:
        cfg = load_config(CONFIG_FILE)
        logger.info(
            f"Loaded config: enabled={cfg.enabled}  "
            f"window={cfg.window_start.strftime('%H:%M')}-{cfg.window_end.strftime('%H:%M')}  "
            f"tz={cfg.timezone}  days={sorted(cfg.allowed_days)}  "
            f"holidays={len(cfg.holidays)}  action={cfg.out_of_window_action}"
        )
    except Exception as e:
        logger.warning(f"Could not load config ({e}). Allowing cycle to proceed.")
        return 0

    # 2. Resolve current time in the chosen timezone (with broker fallback).
    try:
        now, tz_used = current_time(cfg.timezone, SYMBOLS_FILE)
        logger.info(f"Current time ({tz_used}): {now.strftime('%Y-%m-%d %H:%M:%S')}")
        if tz_used == "broker_fallback_local":
            logger.warning(
                "Requested timezone=broker but MT5 was unreachable. "
                "Falling back to local PC time for this check."
            )
    except Exception as e:
        logger.warning(f"Time resolution failed ({e}). Allowing cycle to proceed.")
        return 0

    # 3. Apply gates.
    allowed, reason = decide_gate(cfg, now)
    logger.info(f"Gate decision: allow={allowed}  reason={reason}")

    # 4. Persist last-decision state for the GUI status panel.
    try:
        will_halt = (not allowed) and (cfg.out_of_window_action == "halt")
        write_state(STATE_FILE, {
            "last_check": now.strftime("%Y-%m-%d %H:%M:%S"),
            "tz":         tz_used,
            "in_window":  "true" if allowed else "false",
            "reason":     reason,
            "action":     "halt" if will_halt else "continue",
        })
    except Exception as e:
        logger.warning(f"Could not write state file ({e}).")

    # 5. Decide exit code.
    if allowed:
        logger.info("ALLOWED - pipeline cycle may continue.")
        return 0

    if cfg.out_of_window_action == "note":
        logger.info(
            f"NOTE - gate failed ({reason}) but action=note; pipeline continues."
        )
        return 0

    logger.warning(
        f"HALT - gate failed ({reason}). "
        f"Exiting non-zero so the orchestrator stops the rest of the cycle."
    )
    return 1


if __name__ == "__main__":
    sys.exit(main())

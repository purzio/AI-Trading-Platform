# ─────────────────────────────────────────────
#  Performance Review / main.py
#  Pipeline step: turn Data/History Operations/deals_history.csv into
#  per-strategy / per-symbol performance attribution.
#
#  Output:
#      Data/Performance Review/performance_report.json  (machine-readable)
#      Data/Performance Review/performance_report.txt   (human-readable)
#
#  Config: Data/Config/PerformanceReview.txt
#  Exit code: always 0 - reporting must never abort the cycle.
# ─────────────────────────────────────────────

import json
import logging
import sys
from datetime import datetime
from pathlib import Path

_HERE = Path(__file__).resolve().parent
if str(_HERE) not in sys.path:
    sys.path.insert(0, str(_HERE))

import attribution   # noqa: E402

project_root = _HERE.parent
CONFIG_FILE = project_root / "Data" / "Config" / "PerformanceReview.txt"
DEALS_CSV = project_root / "Data" / "History Operations" / "deals_history.csv"
OUTPUT_DIR = project_root / "Data" / "Performance Review"
LOGS_DIR = _HERE / "Logs"

LOGS_DIR.mkdir(parents=True, exist_ok=True)


def setup_logger() -> logging.Logger:
    logger = logging.getLogger("PerformanceReview")
    if logger.handlers:
        return logger
    logger.setLevel(logging.INFO)
    fmt = logging.Formatter("%(asctime)s [%(levelname)s] %(message)s")
    fh = logging.FileHandler(
        LOGS_DIR / f"log_{datetime.now().strftime('%Y_%m_%d')}.txt",
        encoding="utf-8")
    fh.setFormatter(fmt)
    sh = logging.StreamHandler(sys.stdout)
    sh.setFormatter(fmt)
    logger.addHandler(fh)
    logger.addHandler(sh)
    return logger


def read_config() -> dict:
    cfg = {"refresh_minutes": 60, "min_trades_warning": 20}
    try:
        with open(CONFIG_FILE, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                k, v = line.split("=", 1)
                k, v = k.strip().lower(), v.strip()
                if k in cfg and v.isdigit():
                    cfg[k] = int(v)
    except (FileNotFoundError, OSError):
        pass
    return cfg


def report_is_fresh(refresh_minutes: int) -> bool:
    """Skip when the report is newer than the deals CSV and inside the
    refresh window - nothing new to attribute."""
    report = OUTPUT_DIR / "performance_report.json"
    if not report.exists():
        return False
    try:
        report_m = report.stat().st_mtime
        if DEALS_CSV.exists() and DEALS_CSV.stat().st_mtime > report_m:
            return False    # new deals arrived since the last report
        age_min = (datetime.now().timestamp() - report_m) / 60.0
        return age_min < max(1, refresh_minutes)
    except OSError:
        return False


def main() -> int:
    logger = setup_logger()
    print("=" * 60)
    print(f"  Performance Review - {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    print("=" * 60)

    cfg = read_config()

    if report_is_fresh(cfg["refresh_minutes"]):
        logger.info(
            f"Report is current (refresh window {cfg['refresh_minutes']} min, "
            f"no new deals). Skipping."
        )
        return 0

    deals = attribution.load_deals(DEALS_CSV)
    if deals is None:
        logger.info(
            "No usable deals history yet (Data/History Operations/"
            "deals_history.csv missing or empty). Will retry next cycle."
        )
        return 0

    trades = attribution.build_trades(deals)
    logger.info(
        f"Deals: {len(deals)} rows -> {len(trades)} closed trades attributed."
    )

    report = attribution.build_report(trades, cfg["min_trades_warning"])

    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    json_path = OUTPUT_DIR / "performance_report.json"
    tmp = json_path.with_suffix(".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(report, f, indent=2, default=str)
    tmp.replace(json_path)

    text = attribution.render_text(report)
    with open(OUTPUT_DIR / "performance_report.txt", "w", encoding="utf-8") as f:
        f.write(text)

    # Top-line summary into the orchestrator log
    if report.get("status") == "ok":
        logger.info(
            f"Report written: {report['window']['closed_trades']} trades, "
            f"net {report['window']['total_net_profit']}."
        )
        for row in report["tables"]["by_magic"]:
            logger.info(
                f"  magic {row['magic']} ({row['strategy']}): "
                f"{row['trades']} trades, win {row['win_rate_pct']}%, "
                f"net {row['net_profit']}, PF {row['profit_factor']}"
                f"{'  [LOW SAMPLE]' if row['low_sample'] else ''}"
            )
    else:
        logger.info("Report written: no closed trades yet.")
    return 0


if __name__ == "__main__":
    sys.exit(main())

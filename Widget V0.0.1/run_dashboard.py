# ─────────────────────────────────────────────
#  Widget V0.0.1 / run_dashboard.py
#  Foreground entry point - launches the Flask dashboard at
#  http://127.0.0.1:5000 and blocks. This is what `main.py`
#  spawns as a detached background process from the orchestrator.
# ─────────────────────────────────────────────
import logging
import sys
from datetime import datetime
from pathlib import Path

# Make sure both 'Indicators' and 'webapp' are importable when this
# script is launched from anywhere.
_HERE = Path(__file__).resolve().parent
if str(_HERE) not in sys.path:
    sys.path.insert(0, str(_HERE))

# ── Log to Widget V0.0.1/Logs/ so the background process leaves a trace ──
LOG_DIR = _HERE / "Logs"
LOG_DIR.mkdir(parents=True, exist_ok=True)
log_file = LOG_DIR / f"dashboard_{datetime.now().strftime('%Y-%m-%d')}.log"

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s  %(levelname)-8s  %(name)s  %(message)s",
    handlers=[
        logging.FileHandler(log_file, encoding="utf-8"),
        logging.StreamHandler(sys.stdout),
    ],
)

from webapp.app import create_app  # noqa: E402  (after sys.path tweak)


HOST = "127.0.0.1"
PORT = 5000


def main():
    log = logging.getLogger("widget")
    log.info("Starting widget dashboard on http://%s:%s", HOST, PORT)
    app = create_app()
    # debug=False / use_reloader=False so this process owns the port
    # cleanly and the detached-launch PID stays valid.
    app.run(host=HOST, port=PORT, debug=False, use_reloader=False)


if __name__ == "__main__":
    main()

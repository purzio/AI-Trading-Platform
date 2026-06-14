# ─────────────────────────────────────────────
#  Widget V0.0.1 / main.py
#  Orchestrator-friendly entry point (Step 4 of the pipeline).
#
#  Behavior:
#    * If a dashboard is already listening on 127.0.0.1:5000  -> just log
#      "already running" and exit 0.  The orchestrator continues to Step 5.
#    * Otherwise, spawn run_dashboard.py as a DETACHED background process
#      (no console window), wait briefly until the port is reachable, then
#      exit 0.  The Flask server keeps running independently across
#      pipeline cycles.
#
#  Optional CLI:
#    python main.py --status   show whether the dashboard is up
#    python main.py --stop     stop the running dashboard process
# ─────────────────────────────────────────────
import argparse
import json
import logging
import os
import socket
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

HOST = "127.0.0.1"
PORT = 5000
STARTUP_TIMEOUT_SECONDS = 12   # how long Step 4 will wait for the server


_HERE = Path(__file__).resolve().parent
LOG_DIR = _HERE / "Logs"
STATE_FILE = _HERE / "widget_state.json"
DASHBOARD_SCRIPT = _HERE / "run_dashboard.py"


# ── Logging ──────────────────────────────────────────────
def _setup_logging() -> logging.Logger:
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    log_file = LOG_DIR / f"widget_step_{datetime.now().strftime('%Y-%m-%d')}.log"
    logger = logging.getLogger("widget.step")
    if logger.handlers:
        return logger
    logger.setLevel(logging.INFO)
    fmt = logging.Formatter("%(asctime)s  %(levelname)-8s  %(message)s")
    fh = logging.FileHandler(log_file, encoding="utf-8")
    fh.setFormatter(fmt)
    sh = logging.StreamHandler(sys.stdout)
    sh.setFormatter(fmt)
    logger.addHandler(fh)
    logger.addHandler(sh)
    return logger


# ── Port / state helpers ─────────────────────────────────
def _is_listening(host: str, port: int, timeout: float = 0.5) -> bool:
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except (OSError, ConnectionRefusedError):
        return False


def _wait_until_listening(host: str, port: int, timeout: float) -> bool:
    end = time.time() + timeout
    while time.time() < end:
        if _is_listening(host, port, timeout=0.5):
            return True
        time.sleep(0.4)
    return False


def _load_state() -> dict:
    try:
        with STATE_FILE.open("r", encoding="utf-8") as f:
            return json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        return {}


def _save_state(state: dict) -> None:
    try:
        with STATE_FILE.open("w", encoding="utf-8") as f:
            json.dump(state, f)
    except OSError:
        pass


def _clear_state() -> None:
    try:
        STATE_FILE.unlink()
    except FileNotFoundError:
        pass


def _pid_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    if os.name == "nt":
        # tasklist filtered by PID; the row for a dead PID is absent.
        try:
            out = subprocess.check_output(
                ["tasklist", "/FI", f"PID eq {pid}"],
                stderr=subprocess.STDOUT,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            ).decode(errors="ignore")
        except (subprocess.SubprocessError, FileNotFoundError):
            return False
        return str(pid) in out
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


# ── Launch ───────────────────────────────────────────────
def _python_for_background() -> str:
    """Prefer pythonw.exe on Windows so no console window appears."""
    if os.name == "nt":
        candidate = Path(sys.executable).with_name("pythonw.exe")
        if candidate.exists():
            return str(candidate)
    return sys.executable


def _spawn_dashboard(logger: logging.Logger) -> subprocess.Popen:
    python_exe = _python_for_background()
    creationflags = 0
    if os.name == "nt":
        creationflags = (
            subprocess.DETACHED_PROCESS
            | subprocess.CREATE_NEW_PROCESS_GROUP
            | getattr(subprocess, "CREATE_NO_WINDOW", 0)
        )

    logger.info("Spawning dashboard: %s %s", python_exe, DASHBOARD_SCRIPT.name)
    proc = subprocess.Popen(
        [python_exe, str(DASHBOARD_SCRIPT)],
        cwd=str(_HERE),
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        creationflags=creationflags,
        close_fds=True,
    )
    _save_state({"pid": proc.pid, "host": HOST, "port": PORT})
    return proc


# ── Public commands ──────────────────────────────────────
def cmd_status(logger: logging.Logger) -> int:
    state = _load_state()
    listening = _is_listening(HOST, PORT)
    pid = state.get("pid")
    alive = _pid_alive(pid) if pid else False
    logger.info(
        "Widget status: listening=%s, recorded_pid=%s, pid_alive=%s, url=http://%s:%s",
        listening, pid, alive, HOST, PORT,
    )
    return 0 if listening else 1


def cmd_stop(logger: logging.Logger) -> int:
    state = _load_state()
    pid = state.get("pid")
    if not pid:
        logger.info("No recorded widget PID; nothing to stop.")
        _clear_state()
        return 0
    if not _pid_alive(pid):
        logger.info("Recorded PID %s is no longer alive; clearing state.", pid)
        _clear_state()
        return 0
    try:
        if os.name == "nt":
            subprocess.run(
                ["taskkill", "/PID", str(pid), "/F", "/T"],
                check=False,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        else:
            os.kill(pid, 15)
        logger.info("Stopped widget PID %s.", pid)
    except Exception as e:
        logger.warning("Failed to stop PID %s: %s", pid, e)
    _clear_state()
    return 0


def cmd_default(logger: logging.Logger) -> int:
    """The default behavior used by the orchestrator step."""
    if _is_listening(HOST, PORT):
        # Already up - either we launched it on a previous cycle, or the
        # user started it manually. Either way: nothing to do, exit fast.
        state = _load_state()
        logger.info(
            "Widget already running at http://%s:%s (pid=%s). Skipping launch.",
            HOST, PORT, state.get("pid", "?"),
        )
        return 0

    # Port is free. If we have a stale state file, clear it and relaunch.
    state = _load_state()
    if state.get("pid") and not _pid_alive(state["pid"]):
        logger.info("Clearing stale widget_state.json (pid %s is dead).", state["pid"])
        _clear_state()

    if not DASHBOARD_SCRIPT.exists():
        logger.error("Cannot find %s", DASHBOARD_SCRIPT)
        return 2

    proc = _spawn_dashboard(logger)
    if _wait_until_listening(HOST, PORT, STARTUP_TIMEOUT_SECONDS):
        logger.info(
            "Widget ready at http://%s:%s (pid=%s). "
            "Pipeline can continue to Step 5.",
            HOST, PORT, proc.pid,
        )
        return 0

    logger.warning(
        "Widget spawned (pid=%s) but did not respond on http://%s:%s within %ss. "
        "Continuing anyway; check Logs/dashboard_*.log for startup errors.",
        proc.pid, HOST, PORT, STARTUP_TIMEOUT_SECONDS,
    )
    return 0  # don't fail the pipeline just because health-check timed out


# ── Entrypoint ───────────────────────────────────────────
def main() -> int:
    parser = argparse.ArgumentParser(description="Widget V0.0.1 launcher")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--status", action="store_true",
                       help="Report whether the dashboard is up and exit.")
    group.add_argument("--stop", action="store_true",
                       help="Stop the dashboard process recorded in widget_state.json.")
    args = parser.parse_args()

    logger = _setup_logging()
    if args.status:
        return cmd_status(logger)
    if args.stop:
        return cmd_stop(logger)
    return cmd_default(logger)


if __name__ == "__main__":
    sys.exit(main())

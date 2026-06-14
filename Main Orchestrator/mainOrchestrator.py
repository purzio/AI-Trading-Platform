# Main Orchestrator/mainOrchestrator.py
#
# Single entry point for the AI Trading Agent pipeline.
#   * GUI mode (default)  -> edit every Data/Config file and start/stop the loop visually.
#   * CLI mode (--no-gui) -> identical scheduling behavior as the previous version.
#
# All sub-modules are launched as subprocesses and are NOT modified.

import argparse
import logging
import os
import queue
import subprocess
import sys
import threading
import time
import tkinter as tk
from datetime import datetime, timedelta
from pathlib import Path
from tkinter import messagebox, scrolledtext, ttk

# ==================== SCHEDULING DEFAULTS ====================
DEFAULT_USE_CLOCK_SCHEDULE = False
DEFAULT_SCHEDULE_MINUTES = 15
DEFAULT_RUN_INTERVAL_SECONDS = 60
# =============================================================

# Mapping of step numbers to (display name, relative path from project root).
STEP_MAP = {
    1: ("Step 1: Schedule And Time",     "ScheduleAndTime V0.0.1/main.py"),
    2: ("Step 2: Gathering Information", "Gathering InformationV0.1.3/main.py"),
    3: ("Step 3: Elaborate CSV",         "Elaborate CSV V0.1.3/main.py"),
    4: ("Step 4: Elaborate Indicator",   "Elaborate Indicator V0.0.1/main.py"),
    5: ("Step 5: Widget Self-Hosted",    "Widget V0.0.1/main.py"),
    6: ("Step 6: AI Agent",              "AI AgentV0.1.3/main.py"),
    7: ("Step 7: AI Strategy",           "AI Srategy V0.1.7/main.py"),
    8: ("Step 8: Execution",             "Execution V 0.1.6/main.py"),
    9: ("Step 9: Operation Check",       "Operation Check V0.1.4/main.py"),
    10: ("Step 10: History Operations",  "History Operations/main.py"),
    11: ("Step 11: Performance Review",  "Performance Review V0.0.1/main.py"),
}

EXPECTED_FOLDERS = {
    "ScheduleAndTime V0.0.1",
    "History Operations",
    "Performance Review V0.0.1",
    "Gathering InformationV0.1.3",
    "Elaborate CSV V0.1.3",
    "Elaborate Indicator V0.0.1",
    "Widget V0.0.1",
    "AI AgentV0.1.3",
    "AI Srategy V0.1.7",
    "Execution V 0.1.6",
    "Operation Check V0.1.4",
}

VALID_TIMEFRAMES = [
    "M1", "M2", "M3", "M4", "M5", "M6", "M10", "M12", "M15", "M20", "M30",
    "H1", "H2", "H3", "H4", "H6", "H8", "H12",
    "D1", "W1", "MN",
]


# ============================================================
# Project root + config paths
# ============================================================
def find_project_root(script_path: Path) -> Path:
    current = script_path.parent
    while current != current.parent:
        if any((current / folder).exists() for folder in EXPECTED_FOLDERS):
            return current
        current = current.parent
    return script_path.parent


def config_dir(project_root: Path) -> Path:
    return project_root / "Data" / "Config"


def env_file_path(project_root: Path) -> Path:
    return project_root / "AI AgentV0.1.3" / "DEEPSEEK_API_KEY.env"


# ============================================================
# Config file helpers
# ============================================================
def read_lines(path: Path):
    if not path.exists():
        return []
    with open(path, "r", encoding="utf-8") as f:
        return [line.strip() for line in f if line.strip()]


def write_lines(path: Path, lines):
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + ("\n" if lines else ""))


def read_text(path: Path, default: str = "") -> str:
    if not path.exists():
        return default
    with open(path, "r", encoding="utf-8") as f:
        return f.read()


def write_text(path: Path, content: str):
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(content)


def read_scheduler_config(project_root: Path) -> dict:
    """
    Read Data/Config/Scheduler.txt -> {use_clock, clock_minutes,
    interval_seconds}. Missing file/fields fall back to the module
    defaults so old installs behave as before.
    """
    cfg = {
        "use_clock": DEFAULT_USE_CLOCK_SCHEDULE,
        "clock_minutes": DEFAULT_SCHEDULE_MINUTES,
        "interval_seconds": DEFAULT_RUN_INTERVAL_SECONDS,
    }
    raw = read_kv_dict(config_dir(project_root) / "Scheduler.txt")
    mode = (raw.get("scheduling_mode") or "").lower()
    if mode in ("clock", "interval"):
        cfg["use_clock"] = mode == "clock"
    for key, src in (("clock_minutes", "clock_minutes"),
                     ("interval_seconds", "interval_seconds")):
        v = (raw.get(src) or "").strip()
        if v.isdigit() and int(v) > 0:
            cfg[key] = int(v)
    return cfg


def read_kv_dict(path: Path):
    """Parse a 'key = value' file into a dict, preserving insertion order."""
    result = {}
    if not path.exists():
        return result
    with open(path, "r", encoding="utf-8") as f:
        for raw in f:
            line = raw.strip()
            if not line or "=" not in line:
                continue
            k, v = line.split("=", 1)
            result[k.strip()] = v.strip()
    return result


# ============================================================
# Scheduling helper (unchanged behavior)
# ============================================================
def next_run_time(interval_minutes: int) -> datetime:
    now = datetime.now()
    minute = now.minute
    next_minute = ((minute // interval_minutes) + 1) * interval_minutes
    if next_minute >= 60:
        next_hour = now.hour + 1
        next_minute = 0
        if next_hour == 24:
            next_day = now + timedelta(days=1)
            return next_day.replace(hour=0, minute=0, second=0, microsecond=0)
        return now.replace(hour=next_hour, minute=next_minute, second=0, microsecond=0)
    return now.replace(minute=next_minute, second=0, microsecond=0)


# ============================================================
# Logging (CLI mode)
# ============================================================
def setup_cli_logging(log_dir: Path) -> logging.Logger:
    log_dir.mkdir(parents=True, exist_ok=True)
    log_file = log_dir / f"orchestrator_{datetime.now().strftime('%Y-%m-%d')}.log"
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s - %(levelname)s - %(message)s",
        handlers=[
            logging.FileHandler(log_file, encoding="utf-8"),
            logging.StreamHandler(sys.stdout),
        ],
    )
    return logging.getLogger(__name__)


# ============================================================
# Runner: executes the pipeline loop with stop support
# ============================================================
class OrchestratorRunner:
    """Runs the pipeline loop in a background thread, with cooperative stop."""

    def __init__(self, project_root: Path, log_callback=None):
        self.project_root = project_root
        self.log_callback = log_callback or (lambda msg: print(msg))
        self.stop_event = threading.Event()
        self.current_process = None
        self.thread = None

    def _log(self, msg: str):
        try:
            self.log_callback(msg)
        except Exception:
            pass

    def is_running(self) -> bool:
        return self.thread is not None and self.thread.is_alive()

    def start(self, step_numbers, use_clock, schedule_minutes, interval_seconds):
        if self.is_running():
            return False
        self.stop_event.clear()
        self.thread = threading.Thread(
            target=self._run_loop,
            args=(step_numbers, use_clock, schedule_minutes, interval_seconds),
            daemon=True,
        )
        self.thread.start()
        return True

    def stop(self):
        self.stop_event.set()
        proc = self.current_process
        if proc is not None and proc.poll() is None:
            try:
                proc.terminate()
            except Exception:
                pass

    # -------- internal --------
    def _run_step(self, step_name: str, script_path: Path) -> bool:
        self._log("")
        self._log("=" * 50)
        self._log(f"Starting {step_name}")
        self._log("=" * 50)

        cmd = [sys.executable, str(script_path)]
        env = os.environ.copy()
        env["PYTHONIOENCODING"] = "utf-8"

        try:
            self.current_process = subprocess.Popen(
                cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                bufsize=1,
                universal_newlines=True,
                encoding="utf-8",
                env=env,
                cwd=str(script_path.parent),
            )
            for line in self.current_process.stdout:
                if self.stop_event.is_set():
                    try:
                        self.current_process.terminate()
                    except Exception:
                        pass
                    break
                self._log(f"[{step_name}] {line.rstrip()}")
            return_code = self.current_process.wait()
            self.current_process = None

            if self.stop_event.is_set():
                self._log(f"{step_name} interrupted.")
                return False
            if return_code != 0:
                self._log(f"{step_name} failed with return code {return_code}")
                return False
            self._log(f"{step_name} completed successfully.")
            return True
        except Exception as e:
            self.current_process = None
            self._log(f"{step_name} encountered an error: {e}")
            return False

    def _run_pipeline(self, step_numbers) -> bool:
        for num in step_numbers:
            if self.stop_event.is_set():
                return False
            if num not in STEP_MAP:
                self._log(f"Invalid step number: {num}. Valid: {list(STEP_MAP.keys())}")
                return False
            name, rel_path = STEP_MAP[num]
            full_path = self.project_root / rel_path
            if not full_path.exists():
                self._log(f"Script not found: {full_path}")
                return False
            if not self._run_step(name, full_path):
                return False
        return True

    def _interruptible_sleep(self, seconds: float):
        end = time.time() + seconds
        while time.time() < end:
            if self.stop_event.is_set():
                return
            time.sleep(0.5)

    def _run_loop(self, step_numbers, use_clock, schedule_minutes, interval_seconds):
        if use_clock:
            self._log(
                f"Orchestrator started using CLOCK-BASED scheduling "
                f"(every {schedule_minutes} minutes on the clock)"
            )
        else:
            self._log(
                f"Orchestrator started using INTERVAL-BASED scheduling "
                f"(every {interval_seconds} seconds after each cycle)"
            )
        self._log(f"Selected steps: {step_numbers}")
        self._log(f"Project root: {self.project_root}")

        cycle_count = 0
        while not self.stop_event.is_set():
            cycle_count += 1
            self._log("")
            self._log("#" * 60)
            self._log(
                f"Cycle #{cycle_count} - {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}"
            )
            self._log("#" * 60)

            ok = self._run_pipeline(step_numbers)
            if self.stop_event.is_set():
                break
            self._log(
                f"Cycle #{cycle_count} {'completed successfully' if ok else 'completed with errors'}"
            )

            if use_clock:
                nr = next_run_time(schedule_minutes)
                sleep_s = max(0.0, (nr - datetime.now()).total_seconds())
                self._log(f"Sleeping until {nr.strftime('%Y-%m-%d %H:%M:%S')}")
            else:
                sleep_s = float(interval_seconds)
                self._log(f"Sleeping for {int(sleep_s)} seconds...")

            self._interruptible_sleep(sleep_s)

        self._log("Orchestrator stopped.")


# ============================================================
# GUI
# ============================================================
class OrchestratorGUI:
    def __init__(self, project_root: Path, autostart: bool = False):
        self.project_root = project_root
        self.cfg_dir = config_dir(project_root)
        self.env_path = env_file_path(project_root)

        self.log_queue: queue.Queue = queue.Queue()
        self.runner = OrchestratorRunner(
            project_root, log_callback=self.log_queue.put_nowait
        )

        self.root = tk.Tk()
        self.root.title("AI Trading Agent - Orchestrator")
        # Smaller default - the log lives in its own window now.
        self.root.geometry("980x540")
        try:
            ttk.Style().theme_use("vista")
        except Exception:
            pass

        self.tf_vars = {}  # name -> BooleanVar
        self.step_vars = {}  # step_num -> BooleanVar

        # Log window (Toplevel) state
        self.log_window = None
        self.log_widget = None
        self.log_topmost_var = tk.BooleanVar(value=False)
        self.log_lines_count = 0
        self.log_max_lines = 10_000   # bounded history
        self.log_drain_batch = 500    # cap inserts per tick to keep UI snappy

        self._build_ui()
        self._build_log_window()      # create (visible) but independent
        self._load_all_configs()
        self.root.after(150, self._drain_log_queue)
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)

        # Launched by the Windows-logon shortcut: start the pipeline after a
        # short settle delay (the shortcut already waited the boot delay).
        if autostart:
            self._append_log("Auto-start: pipeline will start in 5 seconds...")
            self.root.after(5000, self._autostart_kick)

    # ---------- UI construction ----------
    def _build_ui(self):
        header = ttk.Frame(self.root, padding=(10, 8))
        header.pack(fill="x")
        ttk.Label(
            header,
            text="AI Trading Agent - Configuration & Orchestrator",
            font=("Segoe UI", 13, "bold"),
        ).pack(side="left")
        ttk.Label(
            header, text=f"Project root: {self.project_root}", foreground="gray"
        ).pack(side="right")

        nb = ttk.Notebook(self.root)
        nb.pack(fill="both", expand=False, padx=10, pady=4)

        nb.add(self._build_symbols_tab(nb), text="Symbols & Timeframes")
        nb.add(self._build_risk_tab(nb), text="Risk & Operation Check")
        nb.add(self._build_risk_sizing_tab(nb), text="Risk Sizing")
        nb.add(self._build_schedule_time_tab(nb), text="Schedule & Time")
        nb.add(self._build_ai_agent_tab(nb), text="AI Agent")
        nb.add(self._build_sched_tab(nb), text="Main Orchestrator")
        nb.add(self._build_api_tab(nb), text="API Key & Notes")

        bar = ttk.Frame(self.root, padding=(10, 6))
        bar.pack(fill="x")
        ttk.Button(bar, text="Save All Config", command=self._save_all).pack(
            side="left", padx=4
        )
        ttk.Button(bar, text="Reload from Disk", command=self._load_all_configs).pack(
            side="left", padx=4
        )
        ttk.Separator(bar, orient="vertical").pack(side="left", fill="y", padx=10)
        self.start_btn = ttk.Button(bar, text="Start Pipeline", command=self._on_start)
        self.start_btn.pack(side="left", padx=4)
        self.stop_btn = ttk.Button(
            bar, text="Stop", command=self._on_stop, state="disabled"
        )
        self.stop_btn.pack(side="left", padx=4)

        # ── Detached log window controls (right side) ──
        ttk.Button(bar, text="Show Log Window", command=self._show_log_window).pack(
            side="right", padx=4
        )
        ttk.Button(bar, text="Clear Log", command=self._clear_log).pack(
            side="right", padx=4
        )

        self.status_var = tk.StringVar(value="Idle")
        self.log_count_var = tk.StringVar(value="Log: 0 lines (in separate window)")
        status = ttk.Frame(self.root, padding=(10, 4))
        status.pack(fill="x")
        ttk.Label(status, text="Status:").pack(side="left")
        ttk.Label(status, textvariable=self.status_var, foreground="blue").pack(
            side="left", padx=4
        )
        ttk.Separator(status, orient="vertical").pack(side="left", fill="y", padx=10)
        ttk.Label(status, textvariable=self.log_count_var, foreground="gray").pack(
            side="left"
        )

    # --- tab 1: Symbols + Timeframes ---
    def _build_symbols_tab(self, parent):
        tab = ttk.Frame(parent, padding=10)

        # Symbols on the left
        left = ttk.LabelFrame(tab, text="Symbols (Data/Config/Symbols.txt)", padding=8)
        left.pack(side="left", fill="both", expand=True, padx=(0, 6))

        self.symbols_list = tk.Listbox(left, height=14, selectmode="extended")
        self.symbols_list.pack(fill="both", expand=True)

        entry_row = ttk.Frame(left)
        entry_row.pack(fill="x", pady=(6, 0))
        self.new_symbol_var = tk.StringVar()
        ttk.Entry(entry_row, textvariable=self.new_symbol_var).pack(
            side="left", fill="x", expand=True
        )
        ttk.Button(entry_row, text="Add", command=self._add_symbol).pack(
            side="left", padx=4
        )
        ttk.Button(entry_row, text="Remove selected", command=self._remove_symbols).pack(
            side="left"
        )

        # Timeframes in the middle
        right = ttk.LabelFrame(
            tab, text="Timeframes (Data/Config/Timeframe.txt)", padding=8
        )
        right.pack(side="left", fill="both", expand=True, padx=6)

        grid = ttk.Frame(right)
        grid.pack(fill="both", expand=True)
        for i, tf in enumerate(VALID_TIMEFRAMES):
            var = tk.BooleanVar(value=False)
            self.tf_vars[tf] = var
            ttk.Checkbutton(grid, text=tf, variable=var).grid(
                row=i // 4, column=i % 4, sticky="w", padx=6, pady=2
            )

        bottom = ttk.Frame(right)
        bottom.pack(fill="x", pady=(8, 0))
        ttk.Label(bottom, text="Bars to fetch (TimeFrameCount.txt):").pack(side="left")
        self.tfcount_var = tk.StringVar(value="5000")
        ttk.Entry(bottom, textvariable=self.tfcount_var, width=10).pack(
            side="left", padx=6
        )

        # Data retention on the far right
        retention = ttk.LabelFrame(
            tab,
            text="Data Retention (Data/Config/RetentionLimit.txt)",
            padding=8,
        )
        retention.pack(side="left", fill="both", expand=True, padx=(6, 0))

        ttk.Label(
            retention,
            text="Max CSV files to keep per\nsymbol / timeframe folder:",
            justify="left",
        ).pack(anchor="w")
        self.retention_var = tk.StringVar(value="0")
        ttk.Entry(retention, textvariable=self.retention_var, width=10).pack(
            anchor="w", pady=4
        )
        ttk.Label(
            retention,
            text="(0 or blank = keep all files)",
            foreground="gray",
        ).pack(anchor="w")
        ttk.Label(
            retention,
            text=(
                "When a new CSV is saved under\n"
                "Data/Market Data/<symbol>/<TF>/,\n"
                "older files beyond this limit are\n"
                "deleted automatically (oldest first)."
            ),
            foreground="gray",
            justify="left",
        ).pack(anchor="w", pady=(10, 0))

        ttk.Separator(retention, orient="horizontal").pack(fill="x", pady=8)

        # Market-closed skip (Data/Config/MarketStatus.txt)
        self.skip_closed_var = tk.BooleanVar(value=True)
        ttk.Checkbutton(
            retention,
            text="Skip closed markets",
            variable=self.skip_closed_var,
        ).pack(anchor="w")
        stale_row = ttk.Frame(retention)
        stale_row.pack(anchor="w", pady=2)
        ttk.Label(stale_row, text="Stale tick threshold (min):").pack(side="left")
        self.stale_minutes_var = tk.StringVar(value="10")
        ttk.Entry(stale_row, textvariable=self.stale_minutes_var, width=6).pack(
            side="left", padx=4)
        ttk.Label(
            retention,
            text=(
                "Symbols whose last tick lags the freshest\n"
                "tick by more than this are skipped for the\n"
                "cycle (e.g. index CFDs overnight)."
            ),
            foreground="gray",
            justify="left",
        ).pack(anchor="w")

        return tab

    # --- tab 2: Risk + Operation Check ---
    def _build_risk_tab(self, parent):
        tab = ttk.Frame(parent, padding=10)

        risk = ttk.LabelFrame(tab, text="Stop / Take (Data/Config/TakeStop.txt)", padding=8)
        risk.pack(fill="x")

        self.stoploss_var = tk.StringVar()
        self.takeprofit_var = tk.StringVar()
        ttk.Label(risk, text="StopLoss =").grid(row=0, column=0, sticky="w", padx=4, pady=4)
        ttk.Entry(risk, textvariable=self.stoploss_var, width=12).grid(
            row=0, column=1, sticky="w", padx=4, pady=4
        )
        ttk.Label(risk, text="TakeProfit =").grid(row=0, column=2, sticky="w", padx=4, pady=4)
        ttk.Entry(risk, textvariable=self.takeprofit_var, width=12).grid(
            row=0, column=3, sticky="w", padx=4, pady=4
        )
        ttk.Label(
            risk,
            text="(leave blank for no limit)",
            foreground="gray",
        ).grid(row=0, column=4, sticky="w", padx=8)

        opcheck = ttk.LabelFrame(
            tab,
            text="Operation Check (Data/Config/ConfigOperationCheck.txt)",
            padding=8,
        )
        opcheck.pack(fill="both", expand=True, pady=(10, 0))

        ttk.Label(opcheck, text="Active magic numbers (comma-separated):").grid(
            row=0, column=0, sticky="w"
        )
        self.magics_var = tk.StringVar(value="100, 200, 300, 400, 500")
        ttk.Entry(opcheck, textvariable=self.magics_var, width=40).grid(
            row=0, column=1, sticky="we", padx=6, pady=4
        )
        ttk.Button(
            opcheck, text="Rebuild MAX-profit rows", command=self._rebuild_max_rows
        ).grid(row=0, column=2, padx=6)

        ttk.Label(opcheck, text="MAX Profit per Day =").grid(
            row=1, column=0, sticky="w", pady=(8, 4)
        )
        self.max_profit_day_var = tk.StringVar(value="5")
        ttk.Entry(opcheck, textvariable=self.max_profit_day_var, width=10).grid(
            row=1, column=1, sticky="w", pady=(8, 4)
        )

        ttk.Label(opcheck, text="MAX Loss per Day =").grid(
            row=2, column=0, sticky="w", pady=4
        )
        self.max_loss_day_var = tk.StringVar(value="10")
        ttk.Entry(opcheck, textvariable=self.max_loss_day_var, width=10).grid(
            row=2, column=1, sticky="w", pady=4
        )

        ttk.Label(
            opcheck, text="Per-magic MAX profit:", font=("Segoe UI", 9, "bold")
        ).grid(row=3, column=0, sticky="w", pady=(12, 4))

        self.max_rows_frame = ttk.Frame(opcheck)
        self.max_rows_frame.grid(row=4, column=0, columnspan=3, sticky="we")
        self.max_profit_per_magic = {}  # magic (str) -> StringVar

        opcheck.columnconfigure(1, weight=1)
        return tab

    # --- tab: Risk Sizing (position sizing config) ---
    def _build_risk_sizing_tab(self, parent):
        tab = ttk.Frame(parent, padding=10)

        panel = ttk.LabelFrame(
            tab,
            text="Position sizing (Data/Config/Risk.txt)",
            padding=8,
        )
        panel.pack(fill="x")

        self.risk_mode_var = tk.StringVar(value="percent")
        ttk.Radiobutton(
            panel,
            text="% of account balance (recommended)",
            variable=self.risk_mode_var,
            value="percent",
            command=self._update_risk_unit_label,
        ).grid(row=0, column=0, columnspan=3, sticky="w", pady=2)
        ttk.Radiobutton(
            panel,
            text="Fixed monetary amount (account currency)",
            variable=self.risk_mode_var,
            value="money",
            command=self._update_risk_unit_label,
        ).grid(row=1, column=0, columnspan=3, sticky="w", pady=2)
        ttk.Radiobutton(
            panel,
            text="Disabled - always use broker minimum lot",
            variable=self.risk_mode_var,
            value="min",
            command=self._update_risk_unit_label,
        ).grid(row=2, column=0, columnspan=3, sticky="w", pady=2)

        ttk.Separator(panel, orient="horizontal").grid(
            row=3, column=0, columnspan=4, sticky="we", pady=8
        )

        ttk.Label(panel, text="Risk per trade =").grid(
            row=4, column=0, sticky="w", padx=4, pady=4
        )
        self.risk_value_var = tk.StringVar(value="1.0")
        ttk.Entry(panel, textvariable=self.risk_value_var, width=12).grid(
            row=4, column=1, sticky="w", padx=4
        )
        self.risk_value_unit_var = tk.StringVar(
            value="% of balance  (e.g. 1.0 = risk 1% of balance per trade)"
        )
        ttk.Label(
            panel, textvariable=self.risk_value_unit_var, foreground="gray"
        ).grid(row=4, column=2, sticky="w", padx=4)

        ttk.Label(panel, text="Max lot cap =").grid(
            row=5, column=0, sticky="w", padx=4, pady=4
        )
        self.max_lot_var = tk.StringVar(value="0")
        ttk.Entry(panel, textvariable=self.max_lot_var, width=12).grid(
            row=5, column=1, sticky="w", padx=4
        )
        ttk.Label(
            panel,
            text="(0 or blank = unlimited; otherwise computed lot is clamped to this)",
            foreground="gray",
        ).grid(row=5, column=2, sticky="w", padx=4)

        info = ttk.LabelFrame(tab, text="How it works", padding=8)
        info.pack(fill="both", expand=True, pady=(10, 0))
        explanation = (
            "On every trade, Execution V 0.1.6 reads:\n"
            "    - balance from MT5 account_info()\n"
            "    - the symbol's trade_tick_value, trade_tick_size,\n"
            "      volume_step, volume_min, volume_max\n\n"
            "Formula:\n"
            "    risk_amount  = balance * percent / 100      (or fixed amount)\n"
            "    risk_per_lot = (|entry - SL| / tick_size) * tick_value\n"
            "    lot          = floor(risk_amount / risk_per_lot, volume_step)\n\n"
            "Safety rules:\n"
            "    - lot < volume_min  -> trade still executes at volume_min\n"
            "      (will risk slightly more than configured on that single trade;\n"
            "      chosen over silently skipping the signal).\n"
            "    - lot > volume_max  -> clamped to broker maximum.\n"
            "    - lot > max_lot     -> clamped to the user cap above.\n\n"
            "If anything is missing or fails (no balance, bad tick metadata,\n"
            "SL == entry, etc.) the executor falls back to broker minimum lot\n"
            "and logs a warning - no trade is ever silently dropped."
        )
        ttk.Label(info, text=explanation, justify="left").pack(anchor="w")

        return tab

    def _update_risk_unit_label(self):
        mode = self.risk_mode_var.get()
        if mode == "percent":
            self.risk_value_unit_var.set(
                "% of balance  (e.g. 1.0 = risk 1% of balance per trade)"
            )
        elif mode == "money":
            self.risk_value_unit_var.set(
                "account-currency amount per trade  (e.g. 100 = risk $100 / EUR100)"
            )
        else:
            self.risk_value_unit_var.set("(ignored when 'Disabled' is selected)")

    # --- tab: Schedule & Time (ScheduleAndTime V0.0.1 module configuration) ---
    def _build_schedule_time_tab(self, parent):
        tab = ttk.Frame(parent, padding=6)
        sub = ttk.Notebook(tab)
        sub.pack(fill="both", expand=True)
        sub.add(self._build_st_gate_subtab(sub), text="Cycle Gate")
        sub.add(self._build_st_rules_subtab(sub), text="Market Rules")
        sub.add(self._build_st_context_subtab(sub), text="Live Context")
        return tab

    def _build_st_gate_subtab(self, parent):
        tab = ttk.Frame(parent, padding=10)

        # Row 1: Master toggle (left) + Out-of-window action (right)
        top = ttk.Frame(tab)
        top.pack(fill="x")

        enable_panel = ttk.LabelFrame(top, text="Master", padding=8)
        enable_panel.pack(side="left", fill="both", expand=True, padx=(0, 6))
        self.st_enabled_var = tk.BooleanVar(value=True)
        ttk.Checkbutton(
            enable_panel,
            text="ScheduleAndTime enabled",
            variable=self.st_enabled_var,
        ).pack(anchor="w")
        ttk.Label(
            enable_panel,
            text=(
                "When unchecked, this step always allows the cycle.\n"
                "Use it to mute the gate without removing the step from\n"
                "the Main Orchestrator checklist."
            ),
            foreground="gray",
            justify="left",
        ).pack(anchor="w", pady=(4, 0))

        action_panel = ttk.LabelFrame(top, text="Out-of-window action", padding=8)
        action_panel.pack(side="left", fill="both", expand=True, padx=(6, 0))
        self.st_action_var = tk.StringVar(value="halt")
        ttk.Radiobutton(
            action_panel,
            text="Halt cycle (exit non-zero - pipeline stops at Step 1)",
            variable=self.st_action_var,
            value="halt",
        ).pack(anchor="w")
        ttk.Radiobutton(
            action_panel,
            text="Note only (log + exit 0 - pipeline continues)",
            variable=self.st_action_var,
            value="note",
        ).pack(anchor="w")

        # Row 2: Trading window + timezone
        win = ttk.LabelFrame(
            tab,
            text="Trading window  (24h HH:MM - wraps midnight if start > end)",
            padding=8,
        )
        win.pack(fill="x", pady=(10, 0))

        ttk.Label(win, text="Window start =").grid(
            row=0, column=0, sticky="w", padx=4, pady=4
        )
        self.st_window_start_var = tk.StringVar(value="00:00")
        ttk.Entry(win, textvariable=self.st_window_start_var, width=8).grid(
            row=0, column=1, sticky="w", padx=4
        )
        ttk.Label(win, text="Window end =").grid(
            row=0, column=2, sticky="w", padx=(20, 4), pady=4
        )
        self.st_window_end_var = tk.StringVar(value="23:59")
        ttk.Entry(win, textvariable=self.st_window_end_var, width=8).grid(
            row=0, column=3, sticky="w", padx=4
        )

        ttk.Label(win, text="Timezone:").grid(
            row=1, column=0, sticky="w", padx=4, pady=(8, 4)
        )
        tz_box = ttk.Frame(win)
        tz_box.grid(row=1, column=1, columnspan=3, sticky="w", padx=4)
        self.st_timezone_var = tk.StringVar(value="local")
        ttk.Radiobutton(
            tz_box, text="Local PC", variable=self.st_timezone_var, value="local"
        ).pack(side="left", padx=2)
        ttk.Radiobutton(
            tz_box, text="UTC", variable=self.st_timezone_var, value="utc"
        ).pack(side="left", padx=10)
        ttk.Radiobutton(
            tz_box,
            text="Broker (MT5)",
            variable=self.st_timezone_var,
            value="broker",
        ).pack(side="left", padx=2)
        ttk.Label(
            win,
            text="(Broker mode falls back to Local if MT5 is unreachable.)",
            foreground="gray",
        ).grid(row=2, column=0, columnspan=4, sticky="w", padx=4)

        # Row 3: Days of week
        days = ttk.LabelFrame(tab, text="Allowed days of week", padding=8)
        days.pack(fill="x", pady=(10, 0))
        self.st_day_vars = {}
        day_names = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
        for i, name in enumerate(day_names):
            var = tk.BooleanVar(value=True)
            self.st_day_vars[i] = var
            ttk.Checkbutton(days, text=name, variable=var).grid(
                row=0, column=i, sticky="w", padx=10, pady=2
            )

        # Row 4: Holidays
        holiday_panel = ttk.LabelFrame(
            tab,
            text="Holidays  (one YYYY-MM-DD per line)",
            padding=8,
        )
        holiday_panel.pack(fill="both", expand=True, pady=(10, 0))
        self.st_holidays_text = scrolledtext.ScrolledText(
            holiday_panel, height=6, wrap="word", font=("Consolas", 9)
        )
        self.st_holidays_text.pack(fill="both", expand=True)

        return tab

    def _build_st_rules_subtab(self, parent):
        tab = ttk.Frame(parent, padding=10)

        # Market session
        sess = ttk.LabelFrame(
            tab,
            text="Market session  (times in market timezone, DST-aware)",
            padding=8,
        )
        sess.pack(fill="x")
        ttk.Label(sess, text="Market TZ (IANA):").grid(row=0, column=0, sticky="w", padx=4, pady=2)
        self.st_market_tz_var = tk.StringVar(value="America/New_York")
        ttk.Entry(sess, textvariable=self.st_market_tz_var, width=22).grid(
            row=0, column=1, sticky="w", padx=4)
        ttk.Label(sess, text="Pre-market start:").grid(row=0, column=2, sticky="w", padx=(16, 4))
        self.st_premarket_var = tk.StringVar(value="09:00")
        ttk.Entry(sess, textvariable=self.st_premarket_var, width=7).grid(row=0, column=3, sticky="w")
        ttk.Label(sess, text="Open:").grid(row=0, column=4, sticky="w", padx=(16, 4))
        self.st_open_var = tk.StringVar(value="09:30")
        ttk.Entry(sess, textvariable=self.st_open_var, width=7).grid(row=0, column=5, sticky="w")
        ttk.Label(sess, text="Close:").grid(row=0, column=6, sticky="w", padx=(16, 4))
        self.st_close_var = tk.StringVar(value="16:00")
        ttk.Entry(sess, textvariable=self.st_close_var, width=7).grid(row=0, column=7, sticky="w")

        # Rule A
        ra = ttk.LabelFrame(
            tab, text="Rule A - Monday Gap (per-symbol regime restriction)", padding=8)
        ra.pack(fill="x", pady=(8, 0))
        self.st_ra_enabled_var = tk.BooleanVar(value=True)
        ttk.Checkbutton(ra, text="Enabled", variable=self.st_ra_enabled_var).grid(
            row=0, column=0, sticky="w", padx=4)
        ttk.Label(ra, text="Minutes post-open:").grid(row=0, column=1, sticky="w", padx=(16, 4))
        self.st_ra_minutes_var = tk.StringVar(value="60")
        ttk.Entry(ra, textvariable=self.st_ra_minutes_var, width=7).grid(row=0, column=2, sticky="w")
        ttk.Label(ra, text="Allowed magics:").grid(row=1, column=0, sticky="w", padx=4, pady=(6, 2))
        self.st_ra_magics_var = tk.StringVar(value="500")
        ttk.Entry(ra, textvariable=self.st_ra_magics_var, width=24).grid(
            row=1, column=1, columnspan=2, sticky="w", pady=(6, 2))
        ttk.Label(ra, text="Symbols:").grid(row=2, column=0, sticky="w", padx=4, pady=2)
        self.st_ra_symbols_var = tk.StringVar(value="US30.a, USTEC.a, US500.a")
        ttk.Entry(ra, textvariable=self.st_ra_symbols_var, width=44).grid(
            row=2, column=1, columnspan=3, sticky="w", pady=2)

        # Rule B
        rb = ttk.LabelFrame(
            tab, text="Rule B - News buffer (global block around high-impact events)",
            padding=8)
        rb.pack(fill="x", pady=(8, 0))
        self.st_rb_enabled_var = tk.BooleanVar(value=True)
        ttk.Checkbutton(rb, text="Enabled", variable=self.st_rb_enabled_var).grid(
            row=0, column=0, sticky="w", padx=4)
        ttk.Label(rb, text="Min before:").grid(row=0, column=1, sticky="w", padx=(16, 4))
        self.st_rb_before_var = tk.StringVar(value="15")
        ttk.Entry(rb, textvariable=self.st_rb_before_var, width=6).grid(row=0, column=2, sticky="w")
        ttk.Label(rb, text="Min after:").grid(row=0, column=3, sticky="w", padx=(16, 4))
        self.st_rb_after_var = tk.StringVar(value="30")
        ttk.Entry(rb, textvariable=self.st_rb_after_var, width=6).grid(row=0, column=4, sticky="w")
        ttk.Label(rb, text="Min impact:").grid(row=0, column=5, sticky="w", padx=(16, 4))
        self.st_rb_impact_var = tk.StringVar(value="High")
        ttk.Combobox(
            rb, textvariable=self.st_rb_impact_var,
            values=["High", "Medium", "Low"], width=8, state="readonly",
        ).grid(row=0, column=6, sticky="w")
        ttk.Label(rb, text="Currencies:").grid(row=1, column=0, sticky="w", padx=4, pady=(6, 2))
        self.st_rb_currencies_var = tk.StringVar(value="USD, EUR")
        ttk.Entry(rb, textvariable=self.st_rb_currencies_var, width=24).grid(
            row=1, column=1, columnspan=3, sticky="w", pady=(6, 2))
        ttk.Label(rb, text="Magics allowed during news:").grid(
            row=1, column=4, columnspan=2, sticky="w", padx=(16, 4), pady=(6, 2))
        self.st_rb_magics_var = tk.StringVar(value="")
        ttk.Entry(rb, textvariable=self.st_rb_magics_var, width=14).grid(
            row=1, column=6, sticky="w", pady=(6, 2))
        ttk.Label(rb, text="Calendar refresh (min):").grid(row=2, column=0, sticky="w", padx=4, pady=2)
        self.st_rb_refresh_var = tk.StringVar(value="60")
        ttk.Entry(rb, textvariable=self.st_rb_refresh_var, width=6).grid(row=2, column=1, sticky="w", pady=2)
        ttk.Label(
            rb,
            text="(empty magics = block all new signals during the news window)",
            foreground="gray",
        ).grid(row=2, column=2, columnspan=5, sticky="w", padx=(16, 0))

        # Rule C + output
        bottom = ttk.Frame(tab)
        bottom.pack(fill="x", pady=(8, 0))
        rc = ttk.LabelFrame(bottom, text="Rule C - Pre-market flag", padding=8)
        rc.pack(side="left", fill="both", expand=True, padx=(0, 6))
        self.st_rc_enabled_var = tk.BooleanVar(value=True)
        ttk.Checkbutton(rc, text="Enabled", variable=self.st_rc_enabled_var).grid(
            row=0, column=0, sticky="w", padx=4)
        ttk.Label(rc, text="Minutes before open:").grid(row=0, column=1, sticky="w", padx=(16, 4))
        self.st_rc_minutes_var = tk.StringVar(value="30")
        ttk.Entry(rc, textvariable=self.st_rc_minutes_var, width=6).grid(row=0, column=2, sticky="w")

        out = ttk.LabelFrame(bottom, text="Output", padding=8)
        out.pack(side="left", fill="both", expand=True, padx=(6, 0))
        self.st_hist_var = tk.BooleanVar(value=True)
        ttk.Checkbutton(
            out, text="Keep per-cycle history (context_log.jsonl)",
            variable=self.st_hist_var,
        ).grid(row=0, column=0, sticky="w", padx=4)
        ttk.Label(out, text="Retention (days):").grid(row=0, column=1, sticky="w", padx=(16, 4))
        self.st_ctx_retention_var = tk.StringVar(value="14")
        ttk.Entry(out, textvariable=self.st_ctx_retention_var, width=6).grid(
            row=0, column=2, sticky="w")

        return tab

    def _build_st_context_subtab(self, parent):
        tab = ttk.Frame(parent, padding=10)

        status_panel = ttk.LabelFrame(
            tab,
            text="Last gate decision  (Data/Config/ScheduleAndTime.state.txt)",
            padding=8,
        )
        status_panel.pack(fill="x")
        self.st_status_text = scrolledtext.ScrolledText(
            status_panel, height=6, wrap="word", font=("Consolas", 9)
        )
        self.st_status_text.pack(fill="both", expand=True)
        self.st_status_text.configure(state="disabled")

        ctx_panel = ttk.LabelFrame(
            tab,
            text="Market context  (Data/TimeAndSchedule/<today>/market_context.json)",
            padding=8,
        )
        ctx_panel.pack(fill="both", expand=True, pady=(8, 0))
        self.st_context_text = scrolledtext.ScrolledText(
            ctx_panel, height=14, wrap="word", font=("Consolas", 9)
        )
        self.st_context_text.pack(fill="both", expand=True)
        self.st_context_text.configure(state="disabled")
        ttk.Label(
            ctx_panel,
            text="Both panels refresh when you click 'Reload from Disk'.",
            foreground="gray",
        ).pack(anchor="w", pady=(4, 0))

        return tab

    # --- tab: AI Agent (Data/Config/AIConfig.txt) ---
    def _build_ai_agent_tab(self, parent):
        tab = ttk.Frame(parent, padding=10)

        model_panel = ttk.LabelFrame(
            tab, text="Model (Data/Config/AIConfig.txt)", padding=8)
        model_panel.pack(fill="x")

        ttk.Label(model_panel, text="Model:").grid(row=0, column=0, sticky="w", padx=4, pady=4)
        self.ai_model_var = tk.StringVar(value="deepseek-reasoner")
        ttk.Combobox(
            model_panel, textvariable=self.ai_model_var,
            values=["deepseek-reasoner", "deepseek-chat"], width=22,
        ).grid(row=0, column=1, sticky="w", padx=4)
        ttk.Label(
            model_panel,
            text="reasoner = deeper analysis, more tokens; chat = faster/cheaper",
            foreground="gray",
        ).grid(row=0, column=2, sticky="w", padx=8)

        ttk.Label(model_panel, text="Temperature:").grid(row=1, column=0, sticky="w", padx=4, pady=4)
        self.ai_temp_var = tk.StringVar(value="0")
        ttk.Entry(model_panel, textvariable=self.ai_temp_var, width=8).grid(
            row=1, column=1, sticky="w", padx=4)
        ttk.Label(
            model_panel,
            text="0-2 (ignored by deepseek-reasoner)",
            foreground="gray",
        ).grid(row=1, column=2, sticky="w", padx=8)

        ttk.Label(model_panel, text="Max output tokens:").grid(row=2, column=0, sticky="w", padx=4, pady=4)
        self.ai_max_tokens_var = tk.StringVar(value="4000")
        ttk.Entry(model_panel, textvariable=self.ai_max_tokens_var, width=8).grid(
            row=2, column=1, sticky="w", padx=4)

        budget_panel = ttk.LabelFrame(tab, text="Token budget", padding=8)
        budget_panel.pack(fill="x", pady=(8, 0))
        ttk.Label(budget_panel, text="Daily token budget:").grid(
            row=0, column=0, sticky="w", padx=4, pady=4)
        self.ai_budget_var = tk.StringVar(value="200000")
        ttk.Entry(budget_panel, textvariable=self.ai_budget_var, width=12).grid(
            row=0, column=1, sticky="w", padx=4)
        ttk.Label(
            budget_panel,
            text="(0 = unlimited; analysis stops for the day when reached)",
            foreground="gray",
        ).grid(row=0, column=2, sticky="w", padx=8)
        self.ai_usage_var = tk.StringVar(value="Tokens used today: (unknown)")
        ttk.Label(budget_panel, textvariable=self.ai_usage_var, foreground="blue").grid(
            row=1, column=0, columnspan=3, sticky="w", padx=4, pady=(4, 0))

        mtf_panel = ttk.LabelFrame(tab, text="Multi-timeframe context", padding=8)
        mtf_panel.pack(fill="x", pady=(8, 0))
        self.ai_mtf_var = tk.BooleanVar(value=True)
        ttk.Checkbutton(
            mtf_panel,
            text="Inject higher-timeframe snapshot into every analysis prompt",
            variable=self.ai_mtf_var,
        ).grid(row=0, column=0, columnspan=2, sticky="w", padx=4)
        ttk.Label(mtf_panel, text="Context timeframes:").grid(
            row=1, column=0, sticky="w", padx=4, pady=4)
        self.ai_mtf_tfs_var = tk.StringVar(value="D1, H4, H1")
        ttk.Entry(mtf_panel, textvariable=self.ai_mtf_tfs_var, width=20).grid(
            row=1, column=1, sticky="w", padx=4)
        ttk.Label(
            mtf_panel,
            text=(
                "The latest values (Close, SMA200, EMA20/50, RSI, ADX, ATR, "
                "SuperTrend)\nfrom these timeframes are added to every prompt "
                "so each analysis sees the\nbigger picture instead of one "
                "timeframe in isolation."
            ),
            foreground="gray",
            justify="left",
        ).grid(row=2, column=0, columnspan=3, sticky="w", padx=4, pady=(4, 0))

        return tab

    # --- tab 3: Scheduling + Steps ---
    def _build_sched_tab(self, parent):
        tab = ttk.Frame(parent, padding=10)

        top_row = ttk.Frame(tab)
        top_row.pack(fill="x")

        sched = ttk.LabelFrame(top_row, text="Scheduling mode", padding=8)
        sched.pack(side="left", fill="both", expand=True, padx=(0, 6))

        self.use_clock_var = tk.BooleanVar(value=DEFAULT_USE_CLOCK_SCHEDULE)
        ttk.Radiobutton(
            sched,
            text="Interval (sleep N seconds between cycles)",
            variable=self.use_clock_var,
            value=False,
        ).grid(row=0, column=0, sticky="w", pady=2)
        ttk.Radiobutton(
            sched,
            text="Clock (run at fixed minutes on the clock)",
            variable=self.use_clock_var,
            value=True,
        ).grid(row=1, column=0, sticky="w", pady=2)

        ttk.Label(sched, text="Interval seconds:").grid(
            row=0, column=1, sticky="e", padx=(20, 4)
        )
        self.interval_seconds_var = tk.StringVar(value=str(DEFAULT_RUN_INTERVAL_SECONDS))
        ttk.Entry(sched, textvariable=self.interval_seconds_var, width=10).grid(
            row=0, column=2, sticky="w"
        )

        ttk.Label(sched, text="Clock interval (min):").grid(
            row=1, column=1, sticky="e", padx=(20, 4)
        )
        self.schedule_minutes_var = tk.StringVar(value=str(DEFAULT_SCHEDULE_MINUTES))
        ttk.Entry(sched, textvariable=self.schedule_minutes_var, width=10).grid(
            row=1, column=2, sticky="w"
        )

        # ── Auto-start at Windows logon (the panel beside Scheduling mode) ──
        autostart = ttk.LabelFrame(
            top_row, text="Auto-start at Windows logon", padding=8)
        autostart.pack(side="left", fill="both", expand=True, padx=(6, 0))

        self.autostart_var = tk.BooleanVar(value=False)
        ttk.Checkbutton(
            autostart,
            text="Start automatically at Windows logon",
            variable=self.autostart_var,
        ).grid(row=0, column=0, columnspan=3, sticky="w")

        self.autostart_mode_var = tk.StringVar(value="gui")
        ttk.Radiobutton(
            autostart, text="With GUI (auto-presses Start)",
            variable=self.autostart_mode_var, value="gui",
        ).grid(row=1, column=0, sticky="w", padx=(16, 2))
        ttk.Radiobutton(
            autostart, text="Headless (no GUI)",
            variable=self.autostart_mode_var, value="headless",
        ).grid(row=1, column=1, sticky="w", padx=(8, 0))

        ttk.Label(autostart, text="Boot delay (sec):").grid(
            row=2, column=0, sticky="w", padx=(16, 2), pady=2)
        self.autostart_delay_var = tk.StringVar(value="60")
        ttk.Entry(autostart, textvariable=self.autostart_delay_var, width=6).grid(
            row=2, column=1, sticky="w")

        self.autostart_status_var = tk.StringVar(value="Status: not installed")
        ttk.Label(
            autostart, textvariable=self.autostart_status_var, foreground="blue",
        ).grid(row=3, column=0, columnspan=3, sticky="w", pady=(4, 0))
        ttk.Label(
            autostart,
            text=(
                "Applied on 'Save All Config' - installs/removes a shortcut\n"
                "in the Windows Startup folder. Tip: also add the MetaTrader 5\n"
                "terminal to Windows startup so MT5 is up before the pipeline."
            ),
            foreground="gray",
            justify="left",
        ).grid(row=4, column=0, columnspan=3, sticky="w", pady=(4, 0))

        steps = ttk.LabelFrame(tab, text="Steps to run", padding=8)
        steps.pack(fill="x", pady=(10, 0))
        for num, (name, _) in STEP_MAP.items():
            v = tk.BooleanVar(value=True)
            self.step_vars[num] = v
            ttk.Checkbutton(steps, text=name, variable=v).pack(anchor="w")

        return tab

    # ── Auto-start helpers (Windows Startup folder shortcut) ──
    AUTOSTART_BAT_NAME = "AI_Trading_Agent_AutoStart.bat"

    def _startup_bat_path(self) -> Path:
        appdata = os.environ.get("APPDATA", "")
        return (
            Path(appdata) / "Microsoft" / "Windows" / "Start Menu"
            / "Programs" / "Startup" / self.AUTOSTART_BAT_NAME
        )

    def _autostart_bat_content(self, mode: str, delay_seconds: int) -> str:
        run_bat = self.project_root / "run.bat"
        args_str = "--no-gui" if mode == "headless" else "--autostart"
        lines = [
            "@echo off",
            "REM Auto-generated by the AI Trading Agent orchestrator",
            "REM (Main Orchestrator tab). Untick 'Start automatically at",
            "REM Windows logon' in the GUI to remove this file.",
        ]
        if delay_seconds > 0:
            lines.append(f"timeout /t {delay_seconds} /nobreak >nul")
        lines.append(f'start "" /min "{run_bat}" {args_str}')
        return "\n".join(lines) + "\n"

    def _autostart_kick(self):
        """Called via root.after() when launched with --autostart."""
        self._append_log("Auto-start: launched at Windows logon - starting pipeline.")
        try:
            self._on_start()
        except Exception as e:
            self._append_log(f"Auto-start failed: {e}")

    # --- tab 4: API + Notes ---
    def _build_api_tab(self, parent):
        tab = ttk.Frame(parent, padding=10)

        api = ttk.LabelFrame(
            tab,
            text=f"DeepSeek API key  ({self.env_path.relative_to(self.project_root)})",
            padding=8,
        )
        api.pack(fill="x")
        ttk.Label(api, text="DEEPSEEK_API_KEY =").pack(side="left")
        self.api_key_var = tk.StringVar()
        self.api_entry = ttk.Entry(
            api, textvariable=self.api_key_var, show="*", width=60
        )
        self.api_entry.pack(side="left", padx=6, fill="x", expand=True)
        self.show_key_var = tk.BooleanVar(value=False)
        ttk.Checkbutton(
            api,
            text="show",
            variable=self.show_key_var,
            command=lambda: self.api_entry.config(
                show="" if self.show_key_var.get() else "*"
            ),
        ).pack(side="left")

        notes = ttk.LabelFrame(
            tab, text="Notes (Data/Config/Note.txt)", padding=8
        )
        notes.pack(fill="both", expand=True, pady=(10, 0))
        self.notes_text = scrolledtext.ScrolledText(notes, height=14, wrap="word")
        self.notes_text.pack(fill="both", expand=True)

        return tab

    # ---------- Load configs ----------
    def _load_all_configs(self):
        # Symbols
        self.symbols_list.delete(0, "end")
        for s in read_lines(self.cfg_dir / "Symbols.txt"):
            self.symbols_list.insert("end", s)

        # Timeframes
        tf_content = read_text(self.cfg_dir / "Timeframe.txt")
        active = {
            t.strip().upper()
            for t in tf_content.replace(",", "\n").split("\n")
            if t.strip()
        }
        for tf, var in self.tf_vars.items():
            var.set(tf in active)

        # TimeFrameCount
        try:
            self.tfcount_var.set(
                read_text(self.cfg_dir / "TimeFrameCount.txt").strip() or "5000"
            )
        except Exception:
            self.tfcount_var.set("5000")

        # Retention limit
        try:
            rl = read_text(self.cfg_dir / "RetentionLimit.txt").strip()
            self.retention_var.set(rl if rl else "0")
        except Exception:
            self.retention_var.set("0")

        # Risk sizing
        risk_cfg = read_kv_dict(self.cfg_dir / "Risk.txt")
        mode = (risk_cfg.get("mode") or "percent").lower()
        if mode not in ("percent", "money", "min"):
            mode = "percent"
        self.risk_mode_var.set(mode)
        self.risk_value_var.set(risk_cfg.get("value", "1.0") or "1.0")
        self.max_lot_var.set(risk_cfg.get("max_lot", "0") or "0")
        self._update_risk_unit_label()

        # Schedule & Time
        st_cfg = read_kv_dict(self.cfg_dir / "ScheduleAndTime.txt")
        en_raw = (st_cfg.get("enabled", "true") or "true").lower()
        self.st_enabled_var.set(en_raw in ("true", "1", "yes", "on", "enabled"))
        self.st_window_start_var.set(st_cfg.get("window_start", "00:00") or "00:00")
        self.st_window_end_var.set(st_cfg.get("window_end", "23:59") or "23:59")
        tz_raw = (st_cfg.get("timezone", "local") or "local").lower()
        self.st_timezone_var.set(
            tz_raw if tz_raw in ("local", "utc", "broker") else "local"
        )
        days_raw = st_cfg.get("allowed_days", "0,1,2,3,4,5,6") or "0,1,2,3,4,5,6"
        active_days = set()
        for part in days_raw.replace(";", ",").split(","):
            part = part.strip()
            if part.isdigit():
                n = int(part)
                if 0 <= n <= 6:
                    active_days.add(n)
        if not active_days:
            active_days = {0, 1, 2, 3, 4, 5, 6}
        for i, var in self.st_day_vars.items():
            var.set(i in active_days)
        self.st_holidays_text.delete("1.0", "end")
        holidays_raw = (st_cfg.get("holidays", "") or "").strip()
        if holidays_raw:
            holidays_lines = "\n".join(
                h.strip()
                for h in holidays_raw.replace(";", ",").replace("\n", ",").split(",")
                if h.strip()
            )
            self.st_holidays_text.insert("1.0", holidays_lines)
        action_raw = (st_cfg.get("out_of_window_action", "halt") or "halt").lower()
        self.st_action_var.set(action_raw if action_raw in ("halt", "note") else "halt")

        # Market context rules
        self.st_market_tz_var.set(st_cfg.get("market_tz", "America/New_York") or "America/New_York")
        self.st_premarket_var.set(st_cfg.get("premarket_start", "09:00") or "09:00")
        self.st_open_var.set(st_cfg.get("market_open", "09:30") or "09:30")
        self.st_close_var.set(st_cfg.get("market_close", "16:00") or "16:00")

        def _truthy(v, default="true"):
            return (v or default).strip().lower() in ("true", "1", "yes", "on")

        self.st_ra_enabled_var.set(_truthy(st_cfg.get("rule_a_enabled", "true")))
        self.st_ra_minutes_var.set(st_cfg.get("rule_a_restriction_minutes", "60") or "60")
        self.st_ra_magics_var.set(st_cfg.get("rule_a_gap_magics", "500") or "500")
        self.st_ra_symbols_var.set(
            st_cfg.get("rule_a_symbols", "US30.a, USTEC.a, US500.a")
            or "US30.a, USTEC.a, US500.a")

        self.st_rb_enabled_var.set(_truthy(st_cfg.get("rule_b_enabled", "true")))
        self.st_rb_before_var.set(st_cfg.get("rule_b_buffer_before_minutes", "15") or "15")
        self.st_rb_after_var.set(st_cfg.get("rule_b_buffer_after_minutes", "30") or "30")
        impact_raw = (st_cfg.get("rule_b_min_impact", "High") or "High").capitalize()
        self.st_rb_impact_var.set(
            impact_raw if impact_raw in ("High", "Medium", "Low") else "High")
        self.st_rb_currencies_var.set(st_cfg.get("rule_b_currencies", "USD, EUR") or "USD, EUR")
        self.st_rb_magics_var.set(st_cfg.get("rule_b_allowed_magics", "") or "")
        self.st_rb_refresh_var.set(
            st_cfg.get("rule_b_calendar_refresh_minutes", "60") or "60")

        self.st_rc_enabled_var.set(_truthy(st_cfg.get("rule_c_enabled", "true")))
        self.st_rc_minutes_var.set(st_cfg.get("rule_c_minutes_before_open", "30") or "30")

        self.st_hist_var.set(_truthy(st_cfg.get("context_history_enabled", "true")))
        self.st_ctx_retention_var.set(st_cfg.get("context_retention_days", "14") or "14")

        # Last-decision status panel (read-only)
        state_text = read_text(self.cfg_dir / "ScheduleAndTime.state.txt")
        self.st_status_text.configure(state="normal")
        self.st_status_text.delete("1.0", "end")
        self.st_status_text.insert(
            "1.0",
            state_text if state_text.strip() else "(no decision recorded yet)",
        )
        self.st_status_text.configure(state="disabled")

        # Market context viewer (read-only)
        ctx_path = (
            self.project_root / "Data" / "TimeAndSchedule"
            / datetime.now().strftime("%d_%m_%Y") / "market_context.json"
        )
        ctx_text = read_text(ctx_path)
        self.st_context_text.configure(state="normal")
        self.st_context_text.delete("1.0", "end")
        self.st_context_text.insert(
            "1.0",
            ctx_text if ctx_text.strip() else "(no market context produced yet today)",
        )
        self.st_context_text.configure(state="disabled")

        # AI Agent config
        ai_cfg = read_kv_dict(self.cfg_dir / "AIConfig.txt")
        self.ai_model_var.set(ai_cfg.get("model", "deepseek-reasoner") or "deepseek-reasoner")
        self.ai_temp_var.set(ai_cfg.get("temperature", "0") or "0")
        self.ai_max_tokens_var.set(ai_cfg.get("max_tokens", "4000") or "4000")
        self.ai_budget_var.set(ai_cfg.get("daily_token_budget", "200000") or "200000")
        mtf_raw = (ai_cfg.get("multi_timeframe", "true") or "true").lower()
        self.ai_mtf_var.set(mtf_raw in ("true", "1", "yes", "on"))
        self.ai_mtf_tfs_var.set(ai_cfg.get("mtf_timeframes", "D1, H4, H1") or "D1, H4, H1")

        # Token usage display (read from the AI Agent module's state file)
        usage_path = self.project_root / "AI AgentV0.1.3" / "token_usage.json"
        usage_msg = "Tokens used today: 0"
        try:
            import json as _json
            with open(usage_path, "r", encoding="utf-8") as f:
                doc = _json.load(f)
            if doc.get("date") == datetime.now().strftime("%Y-%m-%d"):
                usage_msg = f"Tokens used today: {int(doc.get('used', 0)):,}"
            else:
                usage_msg = "Tokens used today: 0 (no calls yet)"
        except (FileNotFoundError, ValueError, OSError):
            usage_msg = "Tokens used today: 0 (no calls yet)"
        self.ai_usage_var.set(usage_msg)

        # Market status (closed-market skip)
        ms_cfg = read_kv_dict(self.cfg_dir / "MarketStatus.txt")
        skip_raw = (ms_cfg.get("skip_closed_markets", "true") or "true").lower()
        self.skip_closed_var.set(skip_raw in ("true", "1", "yes", "on"))
        self.stale_minutes_var.set(ms_cfg.get("max_stale_minutes", "10") or "10")

        # Scheduling mode (persisted in Scheduler.txt)
        sched_cfg = read_scheduler_config(self.project_root)
        self.use_clock_var.set(sched_cfg["use_clock"])
        self.schedule_minutes_var.set(str(sched_cfg["clock_minutes"]))
        self.interval_seconds_var.set(str(sched_cfg["interval_seconds"]))

        # Auto-start at Windows logon (the Startup-folder file IS the state)
        bat = self._startup_bat_path()
        if bat.exists():
            self.autostart_var.set(True)
            content = read_text(bat)
            self.autostart_mode_var.set(
                "headless" if "--no-gui" in content else "gui")
            for bat_line in content.splitlines():
                parts = bat_line.strip().split()
                if (len(parts) >= 3 and parts[0].lower() == "timeout"
                        and parts[2].isdigit()):
                    self.autostart_delay_var.set(parts[2])
                    break
            else:
                self.autostart_delay_var.set("0")
            self.autostart_status_var.set("Status: INSTALLED in Startup folder")
        else:
            self.autostart_var.set(False)
            self.autostart_status_var.set("Status: not installed")

        # TakeStop
        ts = read_kv_dict(self.cfg_dir / "TakeStop.txt")
        self.stoploss_var.set(ts.get("StopLoss", ""))
        self.takeprofit_var.set(ts.get("TakeProfit", ""))

        # OperationCheck
        op = read_kv_dict(self.cfg_dir / "ConfigOperationCheck.txt")
        magics_raw = op.get("active_magic_numbers", "100, 200, 300, 400, 500")
        self.magics_var.set(magics_raw)
        self.max_profit_day_var.set(op.get("MAX Profit per Day", "5"))
        self.max_loss_day_var.set(op.get("MAX Loss per Day", "10"))
        self._rebuild_max_rows(preset=op)

        # API key
        env_content = read_text(self.env_path)
        api_value = ""
        for line in env_content.splitlines():
            if line.strip().startswith("DEEPSEEK_API_KEY"):
                _, _, v = line.partition("=")
                api_value = v.strip()
                break
        self.api_key_var.set(api_value)

        # Notes
        self.notes_text.delete("1.0", "end")
        self.notes_text.insert("1.0", read_text(self.cfg_dir / "Note.txt"))

        self.status_var.set("Config loaded.")

    # ---------- Save configs ----------
    def _save_all(self):
        try:
            # Symbols
            symbols = [
                self.symbols_list.get(i) for i in range(self.symbols_list.size())
            ]
            write_lines(self.cfg_dir / "Symbols.txt", symbols)

            # Timeframes
            active_tfs = [tf for tf in VALID_TIMEFRAMES if self.tf_vars[tf].get()]
            write_lines(self.cfg_dir / "Timeframe.txt", active_tfs)

            # TimeFrameCount
            tfcount = self.tfcount_var.get().strip()
            if not tfcount.isdigit():
                raise ValueError("TimeFrameCount must be a positive integer.")
            write_text(self.cfg_dir / "TimeFrameCount.txt", tfcount + "\n")

            # Retention limit
            rl = self.retention_var.get().strip() or "0"
            if not rl.isdigit():
                raise ValueError(
                    "Retention limit must be a non-negative integer "
                    "(0 = keep all files)."
                )
            write_text(self.cfg_dir / "RetentionLimit.txt", rl + "\n")

            # Risk sizing
            mode = self.risk_mode_var.get().strip().lower()
            if mode not in ("percent", "money", "min"):
                raise ValueError(
                    f"Risk mode must be percent/money/min (got '{mode}')."
                )
            raw_value = (self.risk_value_var.get() or "0").strip()
            try:
                risk_val = float(raw_value)
            except ValueError:
                raise ValueError(
                    f"Risk value must be a number (got '{raw_value}')."
                )
            if mode in ("percent", "money") and risk_val <= 0:
                raise ValueError(
                    "Risk value must be > 0 unless Risk Sizing is Disabled."
                )
            raw_cap = (self.max_lot_var.get() or "0").strip()
            try:
                max_lot = float(raw_cap)
            except ValueError:
                raise ValueError(
                    f"Max lot cap must be a number (got '{raw_cap}')."
                )
            if max_lot < 0:
                raise ValueError("Max lot cap cannot be negative.")
            write_text(
                self.cfg_dir / "Risk.txt",
                f"mode={mode}\nvalue={risk_val}\nmax_lot={max_lot}\n",
            )

            # Schedule & Time
            for label, raw in (
                ("window_start", self.st_window_start_var.get().strip()),
                ("window_end", self.st_window_end_var.get().strip()),
            ):
                try:
                    h_s, m_s = raw.split(":")
                    if not (0 <= int(h_s) <= 23 and 0 <= int(m_s) <= 59):
                        raise ValueError
                except (ValueError, AttributeError):
                    raise ValueError(
                        f"{label} must be HH:MM in 24-hour form (got '{raw}')."
                    )

            tz_pick = self.st_timezone_var.get().strip().lower()
            if tz_pick not in ("local", "utc", "broker"):
                raise ValueError(
                    f"Timezone must be local/utc/broker (got '{tz_pick}')."
                )

            action_pick = self.st_action_var.get().strip().lower()
            if action_pick not in ("halt", "note"):
                raise ValueError(
                    f"Out-of-window action must be halt/note (got '{action_pick}')."
                )

            active_days = sorted(
                i for i, v in self.st_day_vars.items() if v.get()
            )
            if not active_days:
                raise ValueError(
                    "Pick at least one day of the week, or set Master to "
                    "disabled if you want a permanent no-op."
                )

            holidays_raw = self.st_holidays_text.get("1.0", "end-1c")
            holidays_clean = []
            for h_raw in (
                holidays_raw.replace(";", ",").replace("\n", ",").split(",")
            ):
                h_raw = h_raw.strip()
                if not h_raw:
                    continue
                try:
                    datetime.strptime(h_raw, "%Y-%m-%d")
                except ValueError:
                    raise ValueError(
                        f"Holiday date '{h_raw}' must be YYYY-MM-DD."
                    )
                holidays_clean.append(h_raw)

            # Market-rules validation
            for label, raw in (
                ("Pre-market start", self.st_premarket_var.get().strip()),
                ("Market open", self.st_open_var.get().strip()),
                ("Market close", self.st_close_var.get().strip()),
            ):
                try:
                    h_s, m_s = raw.split(":")
                    if not (0 <= int(h_s) <= 23 and 0 <= int(m_s) <= 59):
                        raise ValueError
                except (ValueError, AttributeError):
                    raise ValueError(f"{label} must be HH:MM (got '{raw}').")

            int_fields = {
                "Rule A minutes post-open": self.st_ra_minutes_var,
                "Rule B minutes before": self.st_rb_before_var,
                "Rule B minutes after": self.st_rb_after_var,
                "Calendar refresh minutes": self.st_rb_refresh_var,
                "Rule C minutes before open": self.st_rc_minutes_var,
                "Context retention days": self.st_ctx_retention_var,
            }
            for label, var in int_fields.items():
                raw = (var.get() or "").strip()
                if not raw.isdigit():
                    raise ValueError(f"{label} must be a non-negative integer (got '{raw}').")

            def _magic_csv(var, label):
                raw = (var.get() or "").strip()
                if not raw:
                    return ""
                parts = [p.strip() for p in raw.replace(";", ",").split(",") if p.strip()]
                for p in parts:
                    if not p.isdigit():
                        raise ValueError(f"{label} must be comma-separated integers (got '{p}').")
                return ", ".join(parts)

            ra_magics = _magic_csv(self.st_ra_magics_var, "Rule A magics")
            rb_magics = _magic_csv(self.st_rb_magics_var, "Rule B magics")
            if self.st_ra_enabled_var.get() and not ra_magics:
                raise ValueError("Rule A is enabled but has no allowed magics.")

            write_text(
                self.cfg_dir / "ScheduleAndTime.txt",
                "\n".join([
                    f"enabled = {'true' if self.st_enabled_var.get() else 'false'}",
                    f"window_start = {self.st_window_start_var.get().strip()}",
                    f"window_end = {self.st_window_end_var.get().strip()}",
                    f"timezone = {tz_pick}",
                    f"allowed_days = {','.join(str(d) for d in active_days)}",
                    f"holidays = {','.join(holidays_clean)}",
                    f"out_of_window_action = {action_pick}",
                    "",
                    "# Market context rules - see ScheduleAndTime V0.0.1/scheduleandtime.md",
                    f"market_tz = {self.st_market_tz_var.get().strip() or 'America/New_York'}",
                    f"premarket_start = {self.st_premarket_var.get().strip()}",
                    f"market_open = {self.st_open_var.get().strip()}",
                    f"market_close = {self.st_close_var.get().strip()}",
                    f"rule_a_enabled = {'true' if self.st_ra_enabled_var.get() else 'false'}",
                    f"rule_a_restriction_minutes = {self.st_ra_minutes_var.get().strip()}",
                    f"rule_a_gap_magics = {ra_magics}",
                    f"rule_a_symbols = {self.st_ra_symbols_var.get().strip()}",
                    f"rule_b_enabled = {'true' if self.st_rb_enabled_var.get() else 'false'}",
                    f"rule_b_buffer_before_minutes = {self.st_rb_before_var.get().strip()}",
                    f"rule_b_buffer_after_minutes = {self.st_rb_after_var.get().strip()}",
                    f"rule_b_min_impact = {self.st_rb_impact_var.get().strip() or 'High'}",
                    f"rule_b_currencies = {self.st_rb_currencies_var.get().strip()}",
                    f"rule_b_allowed_magics = {rb_magics}",
                    f"rule_b_calendar_refresh_minutes = {self.st_rb_refresh_var.get().strip()}",
                    f"rule_c_enabled = {'true' if self.st_rc_enabled_var.get() else 'false'}",
                    f"rule_c_minutes_before_open = {self.st_rc_minutes_var.get().strip()}",
                    f"context_history_enabled = {'true' if self.st_hist_var.get() else 'false'}",
                    f"context_retention_days = {self.st_ctx_retention_var.get().strip()}",
                ]) + "\n",
            )

            # AI Agent config
            model_pick = self.ai_model_var.get().strip()
            if not model_pick:
                raise ValueError("AI model cannot be empty.")
            temp_raw = (self.ai_temp_var.get() or "0").strip()
            try:
                temp_val = float(temp_raw)
                if not (0.0 <= temp_val <= 2.0):
                    raise ValueError
            except ValueError:
                raise ValueError(
                    f"Temperature must be a number between 0 and 2 (got '{temp_raw}')."
                )
            mt_raw = (self.ai_max_tokens_var.get() or "").strip()
            if not mt_raw.isdigit() or int(mt_raw) <= 0:
                raise ValueError(f"Max output tokens must be a positive integer (got '{mt_raw}').")
            budget_raw = (self.ai_budget_var.get() or "0").strip()
            if not budget_raw.isdigit():
                raise ValueError(
                    f"Daily token budget must be a non-negative integer (got '{budget_raw}')."
                )
            mtf_tfs = [
                t.strip().upper()
                for t in self.ai_mtf_tfs_var.get().replace(";", ",").split(",")
                if t.strip()
            ]
            bad_tfs = [t for t in mtf_tfs if t not in VALID_TIMEFRAMES]
            if bad_tfs:
                raise ValueError(
                    f"Invalid context timeframe(s): {', '.join(bad_tfs)}. "
                    f"Valid: {', '.join(VALID_TIMEFRAMES)}."
                )
            if self.ai_mtf_var.get() and not mtf_tfs:
                raise ValueError(
                    "Multi-timeframe context is enabled but no timeframes are listed."
                )
            write_text(
                self.cfg_dir / "AIConfig.txt",
                "\n".join([
                    f"model = {model_pick}",
                    f"temperature = {temp_val:g}",
                    f"max_tokens = {mt_raw}",
                    f"daily_token_budget = {budget_raw}",
                    f"multi_timeframe = {'true' if self.ai_mtf_var.get() else 'false'}",
                    f"mtf_timeframes = {', '.join(mtf_tfs)}",
                ]) + "\n",
            )

            # Market status (closed-market skip)
            stale_raw = (self.stale_minutes_var.get() or "").strip()
            if not stale_raw.isdigit() or int(stale_raw) <= 0:
                raise ValueError(
                    f"Stale tick threshold must be a positive integer (got '{stale_raw}')."
                )
            write_text(
                self.cfg_dir / "MarketStatus.txt",
                f"skip_closed_markets = "
                f"{'true' if self.skip_closed_var.get() else 'false'}\n"
                f"max_stale_minutes = {stale_raw}\n",
            )

            # Scheduling mode (persist so restarts/auto-start keep it)
            iv_raw = (self.interval_seconds_var.get() or "").strip()
            cm_raw = (self.schedule_minutes_var.get() or "").strip()
            if not iv_raw.isdigit() or int(iv_raw) <= 0:
                raise ValueError(
                    f"Interval seconds must be a positive integer (got '{iv_raw}').")
            if not cm_raw.isdigit() or int(cm_raw) <= 0:
                raise ValueError(
                    f"Clock interval minutes must be a positive integer (got '{cm_raw}').")
            write_text(
                self.cfg_dir / "Scheduler.txt",
                f"scheduling_mode = "
                f"{'clock' if self.use_clock_var.get() else 'interval'}\n"
                f"clock_minutes = {cm_raw}\n"
                f"interval_seconds = {iv_raw}\n",
            )

            # Auto-start at Windows logon (install/remove Startup shortcut)
            delay_raw = (self.autostart_delay_var.get() or "0").strip()
            if not delay_raw.isdigit():
                raise ValueError(
                    f"Auto-start boot delay must be a non-negative integer "
                    f"in seconds (got '{delay_raw}')."
                )
            bat = self._startup_bat_path()
            if self.autostart_var.get():
                write_text(bat, self._autostart_bat_content(
                    self.autostart_mode_var.get(), int(delay_raw)))
                self.autostart_status_var.set("Status: INSTALLED in Startup folder")
            else:
                if bat.exists():
                    bat.unlink()
                self.autostart_status_var.set("Status: not installed")

            # TakeStop
            write_text(
                self.cfg_dir / "TakeStop.txt",
                f"StopLoss={self.stoploss_var.get().strip()}\n"
                f"TakeProfit={self.takeprofit_var.get().strip()}\n",
            )

            # OperationCheck
            magics = self._parse_magics()
            lines = [f"active_magic_numbers = {', '.join(magics)}"]
            for m in magics:
                v = self.max_profit_per_magic.get(m)
                val = v.get().strip() if v else "5"
                lines.append(f"MAX profit {m} = {val}")
            lines.append(f"MAX Profit per Day= {self.max_profit_day_var.get().strip()}")
            lines.append(f"MAX Loss per Day= {self.max_loss_day_var.get().strip()}")
            write_text(
                self.cfg_dir / "ConfigOperationCheck.txt", "\n".join(lines) + "\n"
            )

            # API key
            write_text(
                self.env_path, f"DEEPSEEK_API_KEY={self.api_key_var.get().strip()}\n"
            )

            # Notes
            write_text(self.cfg_dir / "Note.txt", self.notes_text.get("1.0", "end-1c"))

            self.status_var.set(
                f"Saved at {datetime.now().strftime('%H:%M:%S')}."
            )
            self._append_log("Config saved to disk.")
        except Exception as e:
            messagebox.showerror("Save failed", str(e))

    # ---------- Helpers ----------
    def _parse_magics(self):
        raw = self.magics_var.get()
        return [m.strip() for m in raw.replace(";", ",").split(",") if m.strip()]

    def _rebuild_max_rows(self, preset=None):
        for child in self.max_rows_frame.winfo_children():
            child.destroy()
        magics = self._parse_magics()
        old_values = {
            k: v.get() for k, v in self.max_profit_per_magic.items()
        }
        self.max_profit_per_magic = {}
        for i, m in enumerate(magics):
            ttk.Label(self.max_rows_frame, text=f"MAX profit {m} =").grid(
                row=i, column=0, sticky="w", padx=4, pady=2
            )
            existing = ""
            if preset and f"MAX profit {m}" in preset:
                existing = preset[f"MAX profit {m}"]
            elif m in old_values:
                existing = old_values[m]
            else:
                existing = "5"
            var = tk.StringVar(value=existing)
            self.max_profit_per_magic[m] = var
            ttk.Entry(self.max_rows_frame, textvariable=var, width=10).grid(
                row=i, column=1, sticky="w", padx=4, pady=2
            )

    def _add_symbol(self):
        s = self.new_symbol_var.get().strip()
        if not s:
            return
        existing = {
            self.symbols_list.get(i) for i in range(self.symbols_list.size())
        }
        if s in existing:
            return
        self.symbols_list.insert("end", s)
        self.new_symbol_var.set("")

    def _remove_symbols(self):
        for i in reversed(self.symbols_list.curselection()):
            self.symbols_list.delete(i)

    # ---------- Start / Stop ----------
    def _on_start(self):
        # Persist current settings first so sub-modules see them.
        self._save_all()

        step_numbers = [n for n, v in self.step_vars.items() if v.get()]
        if not step_numbers:
            messagebox.showwarning("No steps", "Select at least one step to run.")
            return

        try:
            interval_seconds = int(self.interval_seconds_var.get())
            schedule_minutes = int(self.schedule_minutes_var.get())
            if interval_seconds <= 0 or schedule_minutes <= 0:
                raise ValueError
        except ValueError:
            messagebox.showerror(
                "Bad scheduling value",
                "Interval seconds and clock minutes must be positive integers.",
            )
            return

        ok = self.runner.start(
            step_numbers=sorted(step_numbers),
            use_clock=self.use_clock_var.get(),
            schedule_minutes=schedule_minutes,
            interval_seconds=interval_seconds,
        )
        if not ok:
            messagebox.showinfo("Already running", "Pipeline is already running.")
            return
        self.start_btn.configure(state="disabled")
        self.stop_btn.configure(state="normal")
        self.status_var.set("Running")

    def _on_stop(self):
        self.runner.stop()
        self.status_var.set("Stopping...")
        self.stop_btn.configure(state="disabled")
        self.root.after(500, self._check_stopped)

    def _check_stopped(self):
        if self.runner.is_running():
            self.root.after(500, self._check_stopped)
        else:
            self.start_btn.configure(state="normal")
            self.stop_btn.configure(state="disabled")
            self.status_var.set("Idle")

    # ---------- Log pumping ----------
    # ---------- Detached log window ----------
    def _build_log_window(self):
        """
        Create the standalone Toplevel that hosts the log ScrolledText.

        Independent OS window:
            - draggable, resizable, can be moved to a different monitor
            - lives in the same Tk event loop (so no IPC / threading hazards),
              but visually decoupled from the main window
            - close button hides instead of destroys so it can be reopened
              from the main window's 'Show Log Window' button
        """
        win = tk.Toplevel(self.root)
        win.title("AI Trading Agent - Log")
        win.geometry("900x500")
        win.minsize(400, 200)
        # Hand the close button to our hide handler so we don't lose state.
        win.protocol("WM_DELETE_WINDOW", self._hide_log_window)

        # Toolbar inside the log window
        bar = ttk.Frame(win, padding=(8, 6))
        bar.pack(fill="x")
        ttk.Button(bar, text="Clear", command=self._clear_log).pack(side="left", padx=2)
        ttk.Checkbutton(
            bar,
            text="Always on top",
            variable=self.log_topmost_var,
            command=self._toggle_log_topmost,
        ).pack(side="left", padx=10)
        ttk.Button(bar, text="Hide", command=self._hide_log_window).pack(
            side="right", padx=2
        )

        # The log text area
        self.log_widget = scrolledtext.ScrolledText(
            win, font=("Consolas", 9), wrap="none"
        )
        self.log_widget.pack(fill="both", expand=True, padx=8, pady=(0, 8))
        self.log_widget.configure(state="disabled")

        self.log_window = win

    def _show_log_window(self):
        """Re-open the log window if the user hid it, or just lift it."""
        if self.log_window is None or not self.log_window.winfo_exists():
            # Rebuild from scratch if the user (somehow) destroyed it.
            self._build_log_window()
        self.log_window.deiconify()
        self.log_window.lift()

    def _hide_log_window(self):
        if self.log_window is not None and self.log_window.winfo_exists():
            self.log_window.withdraw()

    def _toggle_log_topmost(self):
        if self.log_window is not None and self.log_window.winfo_exists():
            self.log_window.attributes("-topmost", bool(self.log_topmost_var.get()))

    # ---------- Async log streaming ----------
    def _drain_log_queue(self):
        """
        Drain the runner -> GUI queue on the Tk event loop, NOT on the runner
        thread, so the background thread is never blocked by widget I/O.

        Capped per tick (`log_drain_batch`) so a burst of thousands of lines
        from a noisy step can't freeze the UI. Anything beyond the cap stays
        on the queue and is picked up on the next 150ms tick.
        """
        drained = 0
        try:
            while drained < self.log_drain_batch:
                msg = self.log_queue.get_nowait()
                self._append_log(msg)
                drained += 1
        except queue.Empty:
            pass
        self.root.after(150, self._drain_log_queue)

    def _append_log(self, msg: str):
        if self.log_widget is None or not self.log_widget.winfo_exists():
            return  # window destroyed during shutdown; drop the line
        self.log_widget.configure(state="normal")
        self.log_widget.insert("end", msg + "\n")

        # Bound history so a long-running session doesn't grow without limit.
        self.log_lines_count += 1
        if self.log_lines_count > self.log_max_lines:
            overflow = self.log_lines_count - self.log_max_lines
            self.log_widget.delete("1.0", f"{overflow + 1}.0")
            self.log_lines_count = self.log_max_lines

        self.log_widget.see("end")
        self.log_widget.configure(state="disabled")
        # Update the counter in the main window's status bar
        if hasattr(self, "log_count_var"):
            self.log_count_var.set(
                f"Log: {self.log_lines_count} line"
                f"{'s' if self.log_lines_count != 1 else ''} (in separate window)"
            )

    def _clear_log(self):
        if self.log_widget is None or not self.log_widget.winfo_exists():
            return
        self.log_widget.configure(state="normal")
        self.log_widget.delete("1.0", "end")
        self.log_widget.configure(state="disabled")
        self.log_lines_count = 0
        if hasattr(self, "log_count_var"):
            self.log_count_var.set("Log: 0 lines (in separate window)")

    def _on_close(self):
        if self.runner.is_running():
            if not messagebox.askyesno(
                "Pipeline running",
                "The pipeline is still running. Stop it and exit?",
            ):
                return
            self.runner.stop()
        # Close the detached log window too so we don't leak an orphan window
        if self.log_window is not None and self.log_window.winfo_exists():
            self.log_window.destroy()
        self.root.destroy()

    def run(self):
        self.root.mainloop()


# ============================================================
# CLI mode (preserves old behavior)
# ============================================================
def run_cli(args):
    script_path = Path(__file__).resolve()
    project_root = find_project_root(script_path)
    log_dir = script_path.parent / "Logs"
    logger = setup_cli_logging(log_dir)

    if args.steps.lower() == "all":
        step_numbers = list(STEP_MAP.keys())
    else:
        try:
            step_numbers = [int(s.strip()) for s in args.steps.split(",")]
        except ValueError:
            logger.error("Invalid --steps format. Use comma-separated numbers, e.g. '1,4'")
            sys.exit(1)

    sched_cfg = read_scheduler_config(project_root)
    runner = OrchestratorRunner(project_root, log_callback=logger.info)
    runner.start(
        step_numbers=step_numbers,
        use_clock=sched_cfg["use_clock"],
        schedule_minutes=sched_cfg["clock_minutes"],
        interval_seconds=sched_cfg["interval_seconds"],
    )
    try:
        while runner.is_running():
            time.sleep(0.5)
    except KeyboardInterrupt:
        logger.info("Stopped by user (Ctrl+C)")
        runner.stop()
        while runner.is_running():
            time.sleep(0.2)


def parse_arguments():
    parser = argparse.ArgumentParser(description="Run the trading pipeline.")
    parser.add_argument(
        "--no-gui",
        action="store_true",
        help="Run the pipeline loop without the GUI (legacy CLI mode).",
    )
    parser.add_argument(
        "--steps",
        type=str,
        default="all",
        help="CLI only: comma-separated step numbers (e.g. '1,4') or 'all'.",
    )
    parser.add_argument(
        "--autostart",
        action="store_true",
        help="GUI mode: start the pipeline automatically a few seconds after "
             "the window opens. Used by the Windows-logon Startup shortcut.",
    )
    return parser.parse_args()


def main():
    args = parse_arguments()
    if args.no_gui:
        run_cli(args)
        return

    script_path = Path(__file__).resolve()
    project_root = find_project_root(script_path)
    gui = OrchestratorGUI(project_root, autostart=args.autostart)
    gui.run()


if __name__ == "__main__":
    main()

import os
import glob
import logging
 
 
class DailyLimitChecker:
    """
    Reads sentinel files from Data\\OperationTarget\\DD_MM_YYYY\\ to determine
    whether daily risk/profit limits have been reached before any trade is sent.
 
    Sentinel files are created by external classes and follow this naming pattern:
 
        TargetReached_DailyLossLimit_HH_MM_SS.txt   → halt ALL strategies
        TargetReached_DailyProfitLimit_HH_MM_SS.txt → halt ALL strategies
        TargetReached_Super-{MAGIC}_HH_MM_SS.txt    → halt only that magic number
 
    The timestamp suffix is variable and irrelevant — file *presence* is the signal.
    """
 
    PREFIX_LOSS   = "TargetReached_DailyLossLimit_"
    PREFIX_PROFIT = "TargetReached_DailyProfitLimit_"
    PREFIX_MAGIC  = "TargetReached_Super-"          # e.g. TargetReached_Super-400_…
 
    def __init__(self, logger: logging.Logger, base_target_dir: str, date_str: str):
        """
        :param logger:           Shared logger from main.py
        :param base_target_dir:  Path to Data\\OperationTarget
        :param date_str:         Today's date folder name, e.g. "03_05_2026"
        """
        self.logger   = logger
        self.today_dir = os.path.join(base_target_dir, date_str)
 
        # Cache results so the directory is only scanned once per cycle
        self._global_halt:  bool | None = None
        self._halted_magics: set[int]   = set()
        self._scanned = False
 
    # ──────────────────────────────────────────────────────────────────────────
    # Public API
    # ──────────────────────────────────────────────────────────────────────────
 
    def scan(self) -> None:
        """
        Scan the OperationTarget folder once per cycle and cache the results.
        Call this at the start of _run_cycle() before processing any files.
        """
        self._global_halt   = False
        self._halted_magics = set()
 
        if not os.path.isdir(self.today_dir):
            self.logger.info(
                f"  [LIMITS] OperationTarget folder not found — no limits active: "
                f"{self.today_dir}"
            )
            self._scanned = True
            return
 
        all_files = glob.glob(os.path.join(self.today_dir, "*.txt"))
 
        for fpath in all_files:
            name = os.path.basename(fpath)
 
            if name.startswith(self.PREFIX_LOSS):
                self._global_halt = True
                self.logger.warning(
                    f"  [LIMITS] 🛑 Daily LOSS limit sentinel found: {name}"
                )
 
            elif name.startswith(self.PREFIX_PROFIT):
                self._global_halt = True
                self.logger.warning(
                    f"  [LIMITS] 🎯 Daily PROFIT limit sentinel found: {name}"
                )
 
            elif name.startswith(self.PREFIX_MAGIC):
                # Extract magic number: "TargetReached_Super-400_14_30_05.txt" → 400
                try:
                    after_prefix = name[len(self.PREFIX_MAGIC):]   # "400_14_30_05.txt"
                    magic_str    = after_prefix.split("_")[0]       # "400"
                    magic        = int(magic_str)
                    self._halted_magics.add(magic)
                    self.logger.warning(
                        f"  [LIMITS] ⚠️  Strategy limit sentinel found: "
                        f"{name} → magic {magic} halted for today."
                    )
                except (ValueError, IndexError):
                    self.logger.warning(
                        f"  [LIMITS] Could not parse magic number from: {name}"
                    )
 
        self._scanned = True
 
        if not self._global_halt and not self._halted_magics:
            self.logger.info("  [LIMITS] ✅ No daily limits reached — trading allowed.")
 
    def is_global_halt(self) -> bool:
        """
        Returns True if a DailyLossLimit or DailyProfitLimit sentinel is present.
        When True, the entire cycle should be aborted — no trades for any strategy.
        """
        self._ensure_scanned()
        return self._global_halt
 
    def is_magic_halted(self, magic: int) -> bool:
        """
        Returns True if a strategy-specific sentinel exists for this magic number.
        Use this per-signal to skip only the affected strategy while others run.
        """
        self._ensure_scanned()
        return magic in self._halted_magics
 
    # ──────────────────────────────────────────────────────────────────────────
    # Internal helpers
    # ──────────────────────────────────────────────────────────────────────────
 
    def _ensure_scanned(self) -> None:
        if not self._scanned:
            raise RuntimeError(
                "DailyLimitChecker.scan() must be called before querying limits."
            )
 
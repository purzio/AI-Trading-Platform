from __future__ import annotations

from datetime import datetime
from pathlib import Path

from elaborate_indicator_super_trend import SIGNAL_COLUMN, process_and_save


class TradingAnalyzer:
    def __init__(self) -> None:
        self.script_dir = Path(__file__).resolve().parent
        self.root_path = self.script_dir.parent
        self.config_path = self.root_path / "Data" / "Config"
        self.market_data_path = self.root_path / "Data" / "Market Data"
        self.log_path = self.script_dir / "Logs"
        self.log_path.mkdir(exist_ok=True)

    def log_message(self, message: str) -> None:
        timestamp = datetime.now().strftime("%H:%M:%S")
        datestamp = datetime.now().strftime("%Y-%m-%d")
        log_file = self.log_path / f"{datestamp}.txt"
        formatted_message = f"[{timestamp}] {message}"

        print(formatted_message)
        with log_file.open("a", encoding="utf-8") as handle:
            handle.write(formatted_message + "\n")

    def load_config(self) -> tuple[list[str], list[str], int, str, str]:
        with (self.config_path / "Symbols.txt").open("r", encoding="utf-8") as handle:
            symbols = [line.strip() for line in handle if line.strip()]
        with (self.config_path / "Timeframe.txt").open("r", encoding="utf-8") as handle:
            timeframes = [line.strip() for line in handle if line.strip()]
        with (self.config_path / "TimeFrameCount.txt").open("r", encoding="utf-8") as handle:
            row_count = int(handle.read().strip())

        note_text = ""
        note_file = self.config_path / "Note.txt"
        if note_file.exists():
            note_text = note_file.read_text(encoding="utf-8").strip()

        take_stop_text = ""
        take_stop_file = self.config_path / "TakeStop.txt"
        if take_stop_file.exists():
            take_stop_text = take_stop_file.read_text(encoding="utf-8").strip()

        return symbols, timeframes, row_count, note_text, take_stop_text

    def run(self) -> None:
        self.log_message("--- STARTING SUPER TREND INDICATOR ELABORATION ---")

        try:
            symbols, timeframes, row_count, note_text, take_stop_text = self.load_config()
            self.log_message(f"Config Loaded: {len(symbols)} symbols, {len(timeframes)} timeframes, tail rows={row_count}.")
            if note_text:
                self.log_message(f"Config Note: {note_text}")
            if take_stop_text:
                self.log_message(f"Take/Stop Config: {take_stop_text}")
        except Exception as exc:
            self.log_message(f"CRITICAL ERROR loading config: {exc}")
            return

        for symbol in symbols:
            self.log_message(f">> PROCESSING SYMBOL: {symbol}")
            for timeframe in timeframes:
                data, alert, status, log_steps = process_and_save(
                    self.market_data_path,
                    symbol,
                    timeframe,
                    row_count,
                )

                for step in log_steps:
                    self.log_message(f"    {step}")

                if data is None:
                    self.log_message(f"    [x] Failed {timeframe}: File not found, empty, or invalid.")
                    continue

                latest_signal = str(data[SIGNAL_COLUMN].iloc[-1]) if not data.empty else "Hold"
                if alert:
                    self.log_message(f"    [★] ALERT: {latest_signal.upper()} signal detected on {symbol} {timeframe}.")
                self.log_message(f"    [✓] Finished {timeframe}: {status} ({SIGNAL_COLUMN}={latest_signal})")

        self.log_message("--- SUPER TREND ELABORATION COMPLETE ---\n")


if __name__ == "__main__":
    analyzer = TradingAnalyzer()
    analyzer.run()

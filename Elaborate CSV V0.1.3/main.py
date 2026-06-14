import os
from pathlib import Path
from datetime import datetime
from elaborateCSV import CSVProcessor

class TradingAnalyzer:
    def __init__(self):
        # Paths relative to the project structure
        self.script_dir = Path(__file__).resolve().parent
        self.root_path = self.script_dir.parent
        self.config_path = self.root_path / "Data" / "Config"
        self.market_data_path = self.root_path / "Data" / "Market Data"
        self.log_path = self.script_dir / "Logs"
        
        # Ensure Logs folder exists
        self.log_path.mkdir(exist_ok=True)
        
        self.processor = CSVProcessor(self.market_data_path)

    def log_message(self, message):
        """Prints to console and appends to a daily log file."""
        timestamp = datetime.now().strftime("%H:%M:%S")
        datestamp = datetime.now().strftime("%Y-%m-%d")
        log_file = self.log_path / f"{datestamp}.txt"
        
        formatted_message = f"[{timestamp}] {message}"
        
        # Print to console
        print(formatted_message)
        
        # Append to daily file
        with open(log_file, "a", encoding="utf-8") as f:
            f.write(formatted_message + "\n")

    def run(self):
        self.log_message("--- STARTING AI AGENT ANALYSIS ---")
        
        # 1. Load Config
        try:
            with open(self.config_path / "Symbols.txt", "r") as f:
                symbols = [line.strip() for line in f if line.strip()]
            with open(self.config_path / "Timeframe.txt", "r") as f:
                timeframes = [line.strip() for line in f if line.strip()]
            with open(self.config_path / "TimeFrameCount.txt", "r") as f:
                row_count = int(f.read().strip())
            
            self.log_message(f"Config Loaded: {len(symbols)} symbols, {len(timeframes)} timeframes.")
        except Exception as e:
            self.log_message(f"CRITICAL ERROR loading config: {e}")
            return

        # 2. Process each Symbol
        for symbol in symbols:
            self.log_message(f">> PROCESSING SYMBOL: {symbol}")
            for tf in timeframes:
                # Get the logs from the processor
                data, alert, status, log_steps = self.processor.process_and_save(symbol, tf, row_count)
                
                # Log the detailed steps from elaborateCSV
                for step in log_steps:
                    self.log_message(f"    {step}")
                
                if data is not None:
                    if alert:
                        self.log_message(f"  [★] ALERT: GOLDEN CROSS DETECTED ON {symbol} {tf}!")
                    self.log_message(f"    [✓] Finished {tf}: {status}")
                else:
                    self.log_message(f"    [x] Failed {tf}: File not found or empty.")

        self.log_message("--- ANALYSIS TASK COMPLETE ---\n")

if __name__ == "__main__":
    analyzer = TradingAnalyzer()
    analyzer.run()
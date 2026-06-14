import os
import json
import time
import logging
import re
import sys
from pathlib import Path
from datetime import datetime
from dotenv import load_dotenv
from agent import agent 

# --- 1. API KEY LOADER ---
def ai_api_key():
    script_dir = Path(__file__).parent
    env_path = script_dir / "DEEPSEEK_API_KEY.env"
    load_dotenv(dotenv_path=env_path)
    api_key = os.getenv("DEEPSEEK_API_KEY")
    if not api_key:
        raise ValueError("❌ ERROR: DEEPSEEK_API_KEY not found in .env file.")
    return api_key

# --- 2. PATH CONFIGURATION ---
script_dir = Path(__file__).resolve().parent 
BASE_DIR = script_dir.parent
DATA_DIR = BASE_DIR / "Data"
CONFIG_DIR = DATA_DIR / "Config"
MARKET_DIR = DATA_DIR / "Market Data"
RESULT_DIR = DATA_DIR / "Data Result AI Analysis"
LOGS_DIR = script_dir / "Logs"

for folder in [RESULT_DIR, LOGS_DIR]:
    folder.mkdir(parents=True, exist_ok=True)

# --- 3. LOGGING SETUP ---
log_filename = f"log_{datetime.now().strftime('%Y_%m_%d')}.txt"
log_path = LOGS_DIR / log_filename

logger = logging.getLogger()
logger.setLevel(logging.INFO)

file_handler = logging.FileHandler(log_path, encoding='utf-8')
file_handler.setFormatter(logging.Formatter('%(asctime)s - %(levelname)s - %(message)s'))
stream_handler = logging.StreamHandler(sys.stdout)
stream_handler.setFormatter(logging.Formatter('%(asctime)s - %(levelname)s - %(message)s'))

if logger.hasHandlers():
    logger.handlers.clear()
logger.addHandler(file_handler)
logger.addHandler(stream_handler)

# --- 4. UTILITIES ---
def read_config_file(filename):
    path = CONFIG_DIR / filename
    if not path.exists():
        return []
    with open(path, "r") as f:
        return [line.strip() for line in f if line.strip()]


def read_ai_config():
    """
    Parse Data/Config/AIConfig.txt (key=value). Missing file or malformed
    fields fall back to defaults - the agent never crashes on bad config.
    """
    defaults = {
        "model": "deepseek-reasoner",
        "temperature": 0.0,
        "max_tokens": 4000,
        "daily_token_budget": 200000,   # 0 = unlimited
        "multi_timeframe": True,
        "mtf_timeframes": ["D1", "H4", "H1"],
    }
    path = CONFIG_DIR / "AIConfig.txt"
    if not path.exists():
        return defaults
    raw = {}
    try:
        with open(path, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                k, v = line.split("=", 1)
                raw[k.strip().lower()] = v.strip()
    except OSError:
        return defaults

    cfg = dict(defaults)
    if raw.get("model"):
        cfg["model"] = raw["model"]
    try:
        cfg["temperature"] = float(raw.get("temperature", cfg["temperature"]))
    except ValueError:
        pass
    for key in ("max_tokens", "daily_token_budget"):
        try:
            cfg[key] = int(raw.get(key, cfg[key]))
        except ValueError:
            pass
    if "multi_timeframe" in raw:
        cfg["multi_timeframe"] = raw["multi_timeframe"].lower() in (
            "true", "1", "yes", "on")
    if raw.get("mtf_timeframes"):
        tfs = [t.strip().upper() for t in raw["mtf_timeframes"].replace(";", ",").split(",") if t.strip()]
        if tfs:
            cfg["mtf_timeframes"] = tfs
    return cfg


class TokenBudget:
    """
    Daily token-budget guard. Persists usage to token_usage.json in the
    module folder so the count survives across pipeline cycles within the
    same day. Resets automatically when the date changes.
    """
    def __init__(self, path, daily_limit):
        self.path = Path(path)
        self.limit = max(0, int(daily_limit))
        self.date = datetime.now().strftime("%Y-%m-%d")
        self.used = 0
        try:
            with open(self.path, "r", encoding="utf-8") as f:
                doc = json.load(f)
            if doc.get("date") == self.date:
                self.used = int(doc.get("used", 0))
        except (FileNotFoundError, json.JSONDecodeError, ValueError, OSError):
            pass

    def add(self, tokens):
        self.used += max(0, int(tokens))
        try:
            with open(self.path, "w", encoding="utf-8") as f:
                json.dump({"date": self.date, "used": self.used}, f)
        except OSError:
            pass

    def exceeded(self):
        return self.limit > 0 and self.used >= self.limit

    def describe(self):
        if self.limit <= 0:
            return f"{self.used} tokens used today (no budget limit)"
        return f"{self.used}/{self.limit} tokens used today"

def validate_and_clean_json(raw_response):
    if not raw_response: return None
    clean_text = re.sub(r'```json\s?|```', '', raw_response).strip()
    try:
        data = json.loads(clean_text)
        required = [
            "trend_direction",
            "suggested_action",
            "technical_summary",
            "stop_loss_suggestion",
            "brief_reasoning",
        ]
        return data if all(k in data for k in required) else None
    except json.JSONDecodeError:
        return None

# UPDATED: Now requires 'csv_filename' to match the output perfectly
def save_analysis(symbol, tf, raw_content, csv_filename):
    validated_data = validate_and_clean_json(raw_content)
    
    if validated_data:
        target_folder = RESULT_DIR / symbol / tf
        target_folder.mkdir(parents=True, exist_ok=True)
        
        # Save using the original CSV name (e.g., analysis_DOGUSD.a_M15_20260224_104140.txt)
        file_path = target_folder / f"analysis_{csv_filename}.txt"
        
        with open(file_path, "w", encoding="utf-8") as f:
            json.dump(validated_data, f, indent=4)
        
        action = validated_data.get("suggested_action", "HOLD")
        logging.info(f"✅ Saved {symbol} [{tf}] result.")
        return True
    return False

# --- 5. MAIN ---
def main():
    try:
        logging.info("🚀 AI Agent V.0.1.0 Starting...")
        print(f"📂 Results will be saved to: {RESULT_DIR.absolute()}")
        print(f"📝 Daily Logs updating at: {LOGS_DIR.absolute()}")
        
        api_key = ai_api_key()
        ai_cfg = read_ai_config()
        logging.info(
            f"⚙️ AI config: model={ai_cfg['model']} temp={ai_cfg['temperature']} "
            f"max_tokens={ai_cfg['max_tokens']} "
            f"budget={ai_cfg['daily_token_budget'] or 'unlimited'} "
            f"MTF={'on (' + ','.join(ai_cfg['mtf_timeframes']) + ')' if ai_cfg['multi_timeframe'] else 'off'}"
        )
        ai_bot = agent(
            api_key=api_key,
            model=ai_cfg["model"],
            temperature=ai_cfg["temperature"],
            max_tokens=ai_cfg["max_tokens"],
        )
        budget = TokenBudget(script_dir / "token_usage.json",
                             ai_cfg["daily_token_budget"])
        logging.info(f"🪙 Token budget: {budget.describe()}")

        symbols = read_config_file("Symbols.txt")
        timeframes = read_config_file("Timeframe.txt")

        budget_hit = False
        for symbol in symbols:
            if budget_hit:
                break

            # Build the higher-timeframe context block once per symbol.
            htf_context = ""
            if ai_cfg["multi_timeframe"]:
                htf_paths = {}
                for htf in ai_cfg["mtf_timeframes"]:
                    folder = MARKET_DIR / symbol / htf
                    if folder.exists():
                        files = sorted(folder.glob("*.csv"))
                        if files:
                            htf_paths[htf] = files[-1]
                htf_context = ai_bot.build_htf_snapshot(htf_paths)

            for tf in timeframes:
                # Budget gate - checked before every API call.
                if budget.exceeded():
                    logging.warning(
                        f"🛑 Daily token budget reached ({budget.describe()}). "
                        f"Stopping analysis until tomorrow."
                    )
                    budget_hit = True
                    break

                # 1. Locate Market Data folder
                symbol_tf_folder = MARKET_DIR / symbol / tf
                if not symbol_tf_folder.exists():
                    continue

                csv_files = sorted(list(symbol_tf_folder.glob("*.csv")))
                if not csv_files:
                    continue

                # 2. Identify the latest file
                latest_file = csv_files[-1]
                csv_stem = latest_file.stem # Gets filename WITHOUT '.csv'

                # 3. CHECK IF ALREADY ANALYZED
                target_folder = RESULT_DIR / symbol / tf
                expected_result_file = target_folder / f"analysis_{csv_stem}.txt"

                if expected_result_file.exists():
                    logging.info(f"⏭️ Skipping {symbol} [{tf}] - Already analyzed: {latest_file.name}")
                    continue # Skip to the next timeframe/symbol

                # 4. If not analyzed, process it!
                logging.info(f"🔍 Analyzing NEW file: {symbol} [{tf}] | {latest_file.name}")
                result = ai_bot.analyze_csv(
                    str(latest_file), symbol, f"TF: {tf}",
                    htf_context=htf_context,
                )
                budget.add(ai_bot.last_token_usage)
                if ai_bot.last_token_usage:
                    logging.info(
                        f"🪙 Call used {ai_bot.last_token_usage} tokens "
                        f"({budget.describe()})"
                    )

                # 5. Save using the matched name
                if result:
                    save_analysis(symbol, tf, result, csv_stem)

                time.sleep(1)

        logging.info("✨ Full scan complete.")

    except Exception as e:
        logging.error(f"CRITICAL ERROR: {e}")

if __name__ == "__main__":
    main()

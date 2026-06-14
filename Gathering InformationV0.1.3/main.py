from mt5_client import MT5Client
import MetaTrader5 as mt5
import time
import os

def main():
    # 1. Instantiate the client (Handles paths for Config, Data, and Logs)
    client = MT5Client()
    
    # --- PERFORMANCE & STATUS TRACKING ---
    start_time = time.time()
    success_count = 0    # New files actually downloaded
    skipped_count = 0    # Files skipped because they already exist
    failure_count = 0    # Errors/Connection issues
    total_expected = 0
    
    # Visual start in terminal and log file
    print("\n" + "="*50)
    client.log_event("🚀 INITIALIZING AI TRADING AGENT EXTRACTION")
    print("="*50)

    # 2. LOAD CONFIGURATIONS
    try:
        symbols = client.get_config_symbols()      # Returns a list: ['BTCUSD.a', 'ETHUSD.a']
        data_count = client.get_config_timeframe_count() # Returns an integer: e.g., 240
        timeframes = client.get_config_timeframes() # Returns a list: ['M15', 'H1', 'D1']
        
        client.log_event(f"📋 Config Loaded: {len(symbols)} symbols, {len(timeframes)} timeframes.")
    except Exception as e:
        client.log_event(f"❌ CRITICAL ERROR reading config files: {e}")
        return

    if not symbols or not timeframes:
        client.log_event("🛑 Error: Configuration files are empty or missing.")
        return

    # Calculate how many files we ARE TRYING to download
    total_expected = len(symbols) * len(timeframes)

    # 3. CONNECT TO MT5
    if not client.connect():
        # log_event already prints the error from MT5 if connection fails
        return

    # --- SMART BROKER CONNECTION WAIT ---
    client.log_event("⏳ Waiting for MT5 to sync with the broker server...")
    timeout = 20
    start_wait = time.time()
    
    # Loop until MT5 is connected to the broker OR we hit the timeout limit
    while not mt5.terminal_info().connected:
        if time.time() - start_wait > timeout:
            client.log_event("⚠️ Timeout waiting for broker connection. Proceeding anyway...")
            break
        time.sleep(1) # Check again every 1 second
        
    # Adding a tiny 2-second buffer just to ensure historical data is fully cached
    time.sleep(2)
    # ------------------------------------

    # --- MARKET-CLOSED DETECTION (configurable) ---
    # Compares each symbol's last tick against the freshest tick across all
    # symbols. Symbols whose market is closed (e.g. index CFDs overnight)
    # are skipped entirely so the cycle moves on to live markets.
    ms_cfg = client.get_market_status_config()
    open_map = None
    if ms_cfg["skip_closed_markets"]:
        open_map = client.get_market_open_map(symbols, ms_cfg["max_stale_minutes"])
        closed = [s for s, is_open in open_map.items() if not is_open]
        if closed:
            client.log_event(
                f"⏸️ Closed markets detected (ticks > {ms_cfg['max_stale_minutes']} "
                f"min behind freshest): {', '.join(closed)}"
            )

    try:
        # 4. OUTER LOOP: Iterate through each Symbol in Symbols.txt
        for symbol in symbols:
            print("\n" + "-"*40)
            client.log_event(f"💠 SYMBOL: {symbol}")
            print("-"*40)

            # Skip symbols whose market is closed (no fresh ticks).
            if open_map is not None and not open_map.get(symbol, True):
                client.log_event(
                    f"⏸️ {symbol}: market appears CLOSED. Skipping all timeframes."
                )
                skipped_count += len(timeframes)
                continue

            # Update the client's current active symbol
            client.set_symbol(symbol)
            
            # Verify the symbol is available and get latest price
            market_state = client.get_market_data()
            
            # Check if we can get market data for this symbol
            if market_state:
                
                # 5. INNER LOOP: Iterate through each timeframe for the current asset
                for tf in timeframes:
                    client.log_event(f"   ∟ ⏳ Processing {tf}...")
                    
                    # Attempt to download and save the CSV
                    result = client.get_historical_data(tf, data_count)
                    if result == "SKIPPED":
                        client.log_event(f"   ∟ ⏭️  {tf} already exists for this period. Skipping.")
                        skipped_count += 1
                    elif result:
                        success_count += 1
                    else:
                        failure_count += 1
                    
                    # 0.5s pause to prevent flooding the MT5 API
                    time.sleep(0.5)
            else:
                client.log_event(f"⚠️ Symbol {symbol} not active. Skipping all timeframes.")
                # If the symbol is invalid, all timeframes for it technically 'fail'
                failure_count += len(timeframes)

            # Short pause between different symbols
            time.sleep(0.5)

    except KeyboardInterrupt:
        client.log_event("⚠️ Session cancelled by user.")
    except Exception as e:
        client.log_event(f"🔥 Critical Failure: {e}")
    finally:
        # 6. DISCONNECT & CALCULATE TIME
        client.disconnect()
        end_time = time.time()  # Capture the end time
        duration_seconds = end_time - start_time
        
        # Convert seconds into a more readable format (Minutes:Seconds)
        minutes = int(duration_seconds // 60)
        seconds = int(duration_seconds % 60)
        
        # Total "Successful Operations" = (New Downloads + Correct Skips)
        total_handled = success_count + skipped_count
        
        # --- FINAL STATUS REPORT ---
        print("\n" + "="*50)
        client.log_event("📊 FINAL STATUS REPORT")
        print("-" * 50)
        client.log_event(f"✅ New Files Saved:    {success_count}")
        client.log_event(f"⏭️  Files Skipped:      {skipped_count}")
        client.log_event(f"❌ Downloads Failed:   {failure_count}")
        client.log_event(f"⏱️  Total Time:         {minutes}m {seconds}s")
        print("="*50 + "\n")

        # Calculate success rate as a percentage
        if total_expected > 0:
            # We count skipped files as a success because the logic was executed correctly
            success_rate = (total_handled / total_expected) * 100
            client.log_event(f"🎯 Success Rate: {success_rate:.1f}%")
        
        print("="*50 + "\n")

if __name__ == "__main__":
    main()
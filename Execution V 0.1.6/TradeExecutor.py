import MetaTrader5 as mt5


class TradeExecutor:
    """
    Executes market orders with risk-based position sizing.

    Lot calculation (when risk_config['mode'] is 'percent' or 'money'):
        risk_amount   = balance * pct/100        # for 'percent'
                      = fixed value              # for 'money'
        risk_per_lot  = (|entry - sl| / tick_size) * tick_value
        lot_raw       = risk_amount / risk_per_lot
        lot           = floor(lot_raw / volume_step) * volume_step
        lot           = max(lot, volume_min)     # bump up if too small
        lot           = min(lot, volume_max)     # clamp to broker max
        lot           = min(lot, user_max_lot)   # optional user cap

    Fallback (mode 'min', missing config, or any computation error):
        lot = volume_min  (preserves the pre-risk behaviour).
    """

    def __init__(self, logger, max_trades_per_symbol=1, risk_config=None):
        self.logger = logger
        self.max_trades = max_trades_per_symbol
        self.risk_config = risk_config or {"mode": "min"}

    def get_open_positions_count(self, symbol):
        positions = mt5.positions_get(symbol=symbol)
        return len(positions) if positions else 0

    # ──────────────────────────────────────────────────────────────────────
    # Position sizing
    # ──────────────────────────────────────────────────────────────────────
    def _format_lot(self, lot, step):
        """Round a lot value to the precision implied by volume_step."""
        if step <= 0:
            return round(lot, 2)
        s = f"{step:.10f}".rstrip("0").rstrip(".")
        decimals = len(s.split(".")[1]) if "." in s else 0
        return round(lot, max(2, decimals))

    def _compute_lot_size(self, symbol, entry, sl, info):
        """
        Compute a broker-valid lot size from the configured risk policy.
        Any error falls back to info.volume_min so a single misconfiguration
        never causes a trade to be skipped silently.
        """
        rc = self.risk_config or {}
        mode = str(rc.get("mode", "min")).lower()

        if mode not in ("percent", "money"):
            self.logger.info(
                f"  [SIZING] {symbol}: mode='{mode}' (disabled) - "
                f"using broker minimum lot {info.volume_min}."
            )
            return info.volume_min

        try:
            # 1. Risk budget in account currency
            if mode == "percent":
                acct = mt5.account_info()
                if acct is None:
                    raise RuntimeError(f"mt5.account_info() returned None: {mt5.last_error()}")
                pct = float(rc.get("value", 0))
                if pct <= 0:
                    raise ValueError(f"risk_value must be > 0 (got {pct})")
                risk_amount = acct.balance * pct / 100.0
                self.logger.info(
                    f"  [SIZING] {symbol}: percent mode "
                    f"-> balance={acct.balance:.2f} {acct.currency}, "
                    f"risk={pct}% -> risk_amount={risk_amount:.2f} {acct.currency}"
                )
            else:  # money
                risk_amount = float(rc.get("value", 0))
                if risk_amount <= 0:
                    raise ValueError(f"risk_value must be > 0 (got {risk_amount})")
                self.logger.info(
                    f"  [SIZING] {symbol}: money mode -> fixed risk={risk_amount:.2f}"
                )

            # 2. Stop-loss distance in price units
            sl_distance = abs(float(entry) - float(sl))
            if sl_distance <= 0:
                raise ValueError(f"SL distance is {sl_distance} (entry={entry}, sl={sl})")

            tick_size  = float(getattr(info, "trade_tick_size", 0) or 0)
            tick_value = float(getattr(info, "trade_tick_value", 0) or 0)
            if tick_size <= 0 or tick_value <= 0:
                raise ValueError(
                    f"bad tick metadata: trade_tick_size={tick_size}, "
                    f"trade_tick_value={tick_value}"
                )

            # 3. Money risk for 1.0 standard lot
            risk_per_lot = (sl_distance / tick_size) * tick_value
            if risk_per_lot <= 0:
                raise ValueError(f"risk_per_lot computed as {risk_per_lot}")

            # 4. Raw lot, then snap DOWN to volume_step so we never exceed risk
            lot_raw = risk_amount / risk_per_lot
            step = float(getattr(info, "volume_step", 0) or 0) or float(info.volume_min)
            if step <= 0:
                raise ValueError(f"volume_step is {step}")
            steps = int(lot_raw / step)
            lot = steps * step

            # 5. Floors / ceilings
            bumped_to_min = False
            if lot < info.volume_min:
                lot = info.volume_min
                bumped_to_min = True

            vol_max = float(getattr(info, "volume_max", 0) or 0)
            if vol_max and lot > vol_max:
                lot = vol_max

            # Optional user cap
            user_cap = float(rc.get("max_lot", 0) or 0)
            capped_by_user = False
            if user_cap > 0 and lot > user_cap:
                cap_steps = int(user_cap / step)
                lot = max(info.volume_min, cap_steps * step)
                capped_by_user = True

            lot = self._format_lot(lot, step)

            note_bits = []
            if bumped_to_min:
                note_bits.append(f"bumped up to broker min {info.volume_min}")
            if capped_by_user:
                note_bits.append(f"capped by user max_lot={user_cap}")
            note = (" (" + "; ".join(note_bits) + ")") if note_bits else ""

            self.logger.info(
                f"  [SIZING] {symbol}: SL distance={sl_distance}, "
                f"tick_size={tick_size}, tick_value={tick_value}, "
                f"risk/lot={risk_per_lot:.2f} -> raw lot={lot_raw:.4f} "
                f"-> lot={lot}{note}"
            )
            return lot

        except Exception as e:
            self.logger.warning(
                f"  [SIZING] {symbol}: risk-based sizing failed ({e}). "
                f"Falling back to broker minimum lot {info.volume_min}."
            )
            return info.volume_min

    # ──────────────────────────────────────────────────────────────────────
    # Margin clamping
    # ──────────────────────────────────────────────────────────────────────
    MARGIN_SAFETY_BUFFER = 0.10   # leave 10% of free margin unused as cushion

    def _clamp_to_available_margin(self, symbol, type_mt5, lot, price, info):
        """
        Reduce `lot` so the broker's required margin fits inside
        account_info.margin_free (minus a small safety buffer for slippage
        and spread). MT5 retcode 10019 ("No money") fires when the broker
        can't satisfy the margin requirement for the requested size - even
        when the risk budget is well within the account.

        Returns
        -------
        float : a broker-valid lot that fits inside free margin
        None  : even volume_min would exceed free margin -> caller should
                hold the signal (no retry counter increment)
        """
        try:
            account = mt5.account_info()
            if account is None:
                self.logger.warning(
                    f"  [MARGIN] {symbol}: account_info() returned None "
                    f"({mt5.last_error()}). Skipping margin check."
                )
                return lot

            currency = getattr(account, "currency", "")
            free = float(getattr(account, "margin_free", 0) or 0)
            if free <= 0:
                self.logger.error(
                    f"  [MARGIN] {symbol}: free margin is {free} {currency}. "
                    f"Cannot open any new position."
                )
                return None

            required = mt5.order_calc_margin(type_mt5, symbol, lot, price)
            if required is None:
                # Some brokers refuse to compute margin pre-trade (e.g. exotic
                # instruments). Fall through without clamping - if there's
                # really no margin, MT5 will still reject with 10019 and the
                # existing failure branch logs it.
                self.logger.warning(
                    f"  [MARGIN] {symbol}: order_calc_margin returned None "
                    f"({mt5.last_error()}). Skipping margin check."
                )
                return lot

            cap = free * (1.0 - self.MARGIN_SAFETY_BUFFER)

            if required <= cap:
                self.logger.info(
                    f"  [MARGIN] {symbol}: lot={lot} needs {required:.2f} {currency}; "
                    f"free margin {free:.2f} {currency} (cap {cap:.2f} after "
                    f"{int(self.MARGIN_SAFETY_BUFFER*100)}% buffer). OK."
                )
                return lot

            # Margin scales linearly with lot, so the maximum lot that fits
            # the cap is (lot * cap / required). Snap down to volume_step.
            max_lot = (lot * cap) / required
            step = float(getattr(info, "volume_step", 0) or 0) or float(info.volume_min)
            steps = int(max_lot / step)
            clamped = self._format_lot(steps * step, step)

            if clamped < info.volume_min:
                # Even volume_min won't fit; ask the broker how much it'd cost
                # so the log message is concrete.
                min_required = mt5.order_calc_margin(
                    type_mt5, symbol, info.volume_min, price
                )
                self.logger.error(
                    f"  [MARGIN] {symbol}: INSUFFICIENT MARGIN. "
                    f"Even volume_min ({info.volume_min}) needs "
                    f"{min_required:.2f} {currency} but only {free:.2f} {currency} "
                    f"is free. Signal will be held for the next cycle."
                )
                return None

            self.logger.warning(
                f"  [MARGIN] {symbol}: requested lot {lot} needs {required:.2f} "
                f"{currency} but cap is {cap:.2f} (free={free:.2f}, "
                f"{int(self.MARGIN_SAFETY_BUFFER*100)}% buffer). "
                f"Clamping lot to {clamped}."
            )
            return clamped

        except Exception as e:
            self.logger.warning(
                f"  [MARGIN] {symbol}: margin clamp failed ({e}). "
                f"Proceeding with original lot {lot}."
            )
            return lot

    # ──────────────────────────────────────────────────────────────────────
    # Order execution
    # ──────────────────────────────────────────────────────────────────────
    def execute_market_order(self, symbol, entry, order_type, sl, tp, magic, comment="AI Agent"):
        # 1. Exposure Check
        if self.get_open_positions_count(symbol) >= self.max_trades:
            self.logger.warning(f"🛑 [MAX EXPOSURE] {symbol} already open. Skipping.")
            return "MAX_EXPOSURE"

        # 2. Data Gathering
        tick = mt5.symbol_info_tick(symbol)
        info = mt5.symbol_info(symbol)
        if not info or not tick:
            self.logger.error(f"❌ [{symbol}] Data missing from MT5.")
            return None

        # 3. Dynamic risk-based lot size (falls back to volume_min on error).
        lot = self._compute_lot_size(symbol, entry, sl, info)

        # 4. Preparation
        if order_type.upper() == "BUY":
            price = tick.ask
            type_mt5 = mt5.ORDER_TYPE_BUY
        else:
            price = tick.bid
            type_mt5 = mt5.ORDER_TYPE_SELL

        # 4b. Margin clamp - shrink the lot if broker margin would reject it.
        #     Returning None means even volume_min wouldn't fit; the caller
        #     should HOLD the signal (no retry counter increment).
        clamped = self._clamp_to_available_margin(symbol, type_mt5, lot, price, info)
        if clamped is None:
            return "INSUFFICIENT_MARGIN"
        lot = clamped

        # 5. Filling Mode Detect
        filling_type = mt5.ORDER_FILLING_FOK if info.filling_mode & 1 else \
                       mt5.ORDER_FILLING_IOC if info.filling_mode & 2 else \
                       mt5.ORDER_FILLING_RETURN

        request = {
            "action": mt5.TRADE_ACTION_DEAL,
            "symbol": symbol,
            "volume": lot,
            "type": type_mt5,
            "price": price,
            "sl": float(sl),
            "tp": float(tp),
            "deviation": 30,
            "magic": int(magic),
            "comment": comment,
            "type_time": mt5.ORDER_TIME_GTC,
            "type_filling": filling_type,
        }

        # Log includes target entry from file vs actual market price
        self.logger.info(f"📡 Sending {order_type} | Target Entry: {entry} | Market: {price} | Magic: {magic}")
        result = mt5.order_send(request)

        if result and result.retcode == mt5.TRADE_RETCODE_DONE:
            self.logger.info(f"✅ [{symbol}] EXECUTED: ID {result.order}")
        else:
            err = getattr(result, 'comment', 'Unknown Error')
            self.logger.error(f"❌ [{symbol}] FAILED: {err} (Code: {result.retcode if result else 'N/A'})")
        
        return result
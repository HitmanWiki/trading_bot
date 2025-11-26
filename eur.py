import MetaTrader5 as mt5
import pandas as pd
import numpy as np
import ta
from datetime import datetime
import logging
import time
import sys

class SuperTrendTradingBot:
    def __init__(self, symbol="EURUSD", timeframe=mt5.TIMEFRAME_M1, lot_size=0.1):
        self.symbol = symbol
        self.timeframe = timeframe
        self.lot_size = lot_size
        self.position_open = False
        self.position_type = None
        self.position_ticket = None
        self.last_log_time = datetime.now()
        self.last_signal_check = datetime.now()
        self.previous_direction = None  # Track previous direction for flip detection
        
        # Setup comprehensive logging
        logging.basicConfig(
            level=logging.INFO,
            format='%(asctime)s - %(levelname)s - %(message)s',
            handlers=[
                logging.FileHandler('supertrend_trading_bot.log', encoding='utf-8'),
                logging.StreamHandler(sys.stdout)
            ]
        )
        self.logger = logging.getLogger(__name__)
        
        # MT5 connection details
        self.mt5_path = "C:/Program Files/MetaTrader 5/terminal64.exe"
        self.mt5_login = 213660982
        self.mt5_password = "eeH%7#hE"
        self.mt5_server = "OctaFX-Demo"

    def initialize_mt5(self):
        """Initialize and login to MT5 demo account"""
        try:
            # Initialize MT5
            if not mt5.initialize(path=self.mt5_path):
                self.logger.error(f"MT5 initialization failed. Error: {mt5.last_error()}")
                return False
            
            self.logger.info("MT5 initialized successfully")
            
            # Login to account
            login_success = mt5.login(
                login=self.mt5_login,
                password=self.mt5_password,
                server=self.mt5_server
            )
            
            if not login_success:
                self.logger.error(f"MT5 login failed. Error: {mt5.last_error()}")
                return False
            
            self.logger.info(f"Successfully logged in to MT5 Demo Account")
            self.logger.info(f"Account: {self.mt5_login}, Server: {self.mt5_server}")
            
            # Get account info separately
            account_info = mt5.account_info()
            if account_info:
                self.logger.info(f"Balance: ${account_info.balance:.2f}, Equity: ${account_info.equity:.2f}")
                self.logger.info(f"Leverage: 1:{account_info.leverage}")
            else:
                self.logger.warning("Could not retrieve account info")
            
            # Enable symbol trading
            symbol_info = mt5.symbol_info(self.symbol)
            if symbol_info is None:
                self.logger.error(f"Symbol {self.symbol} not found")
                return False
            
            if not symbol_info.visible:
                if not mt5.symbol_select(self.symbol, True):
                    self.logger.error(f"Failed to select symbol {self.symbol}")
                    return False
            
            self.logger.info(f"Symbol {self.symbol} enabled for trading")
            self.logger.info(f"Symbol digits: {symbol_info.digits}, Point: {symbol_info.point}")
            
            return True
            
        except Exception as e:
            self.logger.error(f"MT5 initialization error: {e}")
            return False

    def get_account_info(self):
        """Get current account information"""
        try:
            account_info = mt5.account_info()
            positions = mt5.positions_get(symbol=self.symbol)
            
            if account_info:
                return {
                    'balance': account_info.balance,
                    'equity': account_info.equity,
                    'margin': account_info.margin,
                    'free_margin': account_info.margin_free,
                    'open_positions': len(positions) if positions else 0
                }
            return None
        except Exception as e:
            self.logger.error(f"Error getting account info: {e}")
            return None

    def print_status_log(self):
        """Print comprehensive status every 30 seconds"""
        current_time = datetime.now()
        if (current_time - self.last_log_time).total_seconds() >= 30:
            account_info = self.get_account_info()
            positions = mt5.positions_get(symbol=self.symbol)
            
            self.logger.info("=" * 60)
            self.logger.info("STATUS UPDATE - 30 SECOND INTERVAL")
            self.logger.info("=" * 60)
            
            if account_info:
                self.logger.info(f"Balance: ${account_info['balance']:.2f}")
                self.logger.info(f"Equity: ${account_info['equity']:.2f}")
                self.logger.info(f"Free Margin: ${account_info['free_margin']:.2f}")
                self.logger.info(f"Open Positions: {account_info['open_positions']}")
            else:
                self.logger.info("Account info not available")
            
            if positions:
                for pos in positions:
                    pos_type = "BUY" if pos.type == 0 else "SELL"
                    current_profit = pos.profit
                    self.logger.info(f"Position {pos.ticket}: {pos_type} | Lots: {pos.volume} | Open: {pos.price_open:.5f} | SL: {pos.sl:.5f} | Profit: ${current_profit:.2f}")
            else:
                self.logger.info("No open positions")
            
            # Market info
            tick = mt5.symbol_info_tick(self.symbol)
            if tick:
                self.logger.info(f"Market Price - Bid: {tick.bid:.5f}, Ask: {tick.ask:.5f}")
            
            # Current signal info
            signal, supertrend, direction = self.get_current_signal()
            signal_text = "BUY" if signal == 1 else "SELL" if signal == -1 else "NO SIGNAL"
            direction_text = "BULLISH" if direction == 1 else "BEARISH" if direction == -1 else "UNKNOWN"
            self.logger.info(f"SuperTrend - Signal: {signal_text}, Direction: {direction_text}, Value: {supertrend:.5f}")
            
            self.logger.info("=" * 60)
            self.last_log_time = current_time

    def fetch_data(self, bars=100):
        """Fetch historical data from MT5"""
        try:
            rates = mt5.copy_rates_from_pos(self.symbol, self.timeframe, 0, bars)
            if rates is None:
                self.logger.error(f"Failed to fetch data for {self.symbol}. Error: {mt5.last_error()}")
                return None
            
            df = pd.DataFrame(rates)
            df['time'] = pd.to_datetime(df['time'], unit='s')
            df.set_index('time', inplace=True)
            
            df.rename(columns={
                'open': 'Open', 'high': 'High', 'low': 'Low', 'close': 'Close'
            }, inplace=True)
            
            self.logger.debug(f"Fetched {len(df)} bars of data")
            return df
            
        except Exception as e:
            self.logger.error(f"Error fetching data: {e}")
            return None

    def calculate_supertrend(self, df, atr_period=10, multiplier=3):
        """Calculate SuperTrend indicator"""
        try:
            df = df.copy()
            
            # Calculate ATR
            df['atr'] = ta.volatility.average_true_range(df['High'], df['Low'], df['Close'], window=atr_period)
            
            # Calculate basic upper and lower bands
            df['hl2'] = (df['High'] + df['Low']) / 2
            df['upper_band'] = df['hl2'] + (multiplier * df['atr'])
            df['lower_band'] = df['hl2'] - (multiplier * df['atr'])
            
            # Initialize SuperTrend columns
            df['super_trend'] = 0.0
            df['super_trend_direction'] = 0
            
            # Calculate SuperTrend
            for i in range(1, len(df)):
                if i == 1:
                    df.iloc[i, df.columns.get_loc('super_trend')] = df['lower_band'].iloc[i]
                    df.iloc[i, df.columns.get_loc('super_trend_direction')] = 1
                    continue
                    
                prev_supertrend = df['super_trend'].iloc[i-1]
                prev_direction = df['super_trend_direction'].iloc[i-1]
                
                if prev_direction == 1:  # Previous was bullish
                    if df['Close'].iloc[i] > prev_supertrend:
                        current_supertrend = max(df['lower_band'].iloc[i], prev_supertrend)
                        direction = 1
                    else:
                        current_supertrend = df['upper_band'].iloc[i]
                        direction = -1
                else:  # Previous was bearish
                    if df['Close'].iloc[i] < prev_supertrend:
                        current_supertrend = min(df['upper_band'].iloc[i], prev_supertrend)
                        direction = -1
                    else:
                        current_supertrend = df['lower_band'].iloc[i]
                        direction = 1
                
                df.iloc[i, df.columns.get_loc('super_trend')] = current_supertrend
                df.iloc[i, df.columns.get_loc('super_trend_direction')] = direction
            
            return df
            
        except Exception as e:
            self.logger.error(f"Error calculating SuperTrend: {e}")
            return None

    def get_current_signal(self):
        """Get the latest SuperTrend signal with flip detection"""
        try:
            df = self.fetch_data(bars=50)
            if df is None or len(df) < 2:
                return 0, 0, 0
            
            df = self.calculate_supertrend(df)
            if df is None:
                return 0, 0, 0
            
            current_direction = df['super_trend_direction'].iloc[-1]
            prev_direction = df['super_trend_direction'].iloc[-2]
            current_supertrend = df['super_trend'].iloc[-1]
            
            signal = 0
            if prev_direction == -1 and current_direction == 1:
                signal = 1  # Buy signal
                self.logger.info("🎯 BULLISH FLIP DETECTED - BUY SIGNAL")
            elif prev_direction == 1 and current_direction == -1:
                signal = -1  # Sell signal
                self.logger.info("🎯 BEARISH FLIP DETECTED - SELL SIGNAL")
            
            return signal, current_supertrend, current_direction
            
        except Exception as e:
            self.logger.error(f"Error getting current signal: {e}")
            return 0, 0, 0

    def place_order(self, order_type, sl_price):
        """Place market order with stop loss"""
        try:
            symbol_info = mt5.symbol_info(self.symbol)
            if symbol_info is None:
                self.logger.error(f"Symbol info not found for {self.symbol}")
                return False
            
            tick = mt5.symbol_info_tick(self.symbol)
            
            if order_type == mt5.ORDER_TYPE_BUY:
                price = tick.ask
                order_type_code = mt5.ORDER_TYPE_BUY
                sl = sl_price
                self.logger.info(f"Placing BUY order at {price:.5f} with SL at {sl:.5f}")
            else:  # SELL
                price = tick.bid
                order_type_code = mt5.ORDER_TYPE_SELL
                sl = sl_price
                self.logger.info(f"Placing SELL order at {price:.5f} with SL at {sl:.5f}")
            
            request = {
                "action": mt5.TRADE_ACTION_DEAL,
                "symbol": self.symbol,
                "volume": self.lot_size,
                "type": order_type_code,
                "price": price,
                "sl": sl,
                "deviation": 20,
                "magic": 1001,
                "comment": "SuperTrend Bot",
                "type_time": mt5.ORDER_TIME_GTC,
                "type_filling": mt5.ORDER_FILLING_RETURN,  # Use RETURN for forex
            }
            
            result = mt5.order_send(request)
            if result.retcode != mt5.TRADE_RETCODE_DONE:
                self.logger.error(f"Order failed. Retcode: {result.retcode}, Error: {result.comment}")
                
                # Try with FOK filling mode if RETURN fails
                if result.retcode == 10030:  # Unsupported filling mode
                    self.logger.info("Retrying with ORDER_FILLING_FOK...")
                    request["type_filling"] = mt5.ORDER_FILLING_FOK
                    result = mt5.order_send(request)
                    
                    if result.retcode == mt5.TRADE_RETCODE_DONE:
                        self.logger.info(f"✅ Order placed successfully with FOK filling mode")
                    else:
                        self.logger.error(f"Order still failed. Retcode: {result.retcode}, Error: {result.comment}")
                        return False
                else:
                    return False
            
            self.logger.info(f"✅ Order placed successfully: {'BUY' if order_type_code == mt5.ORDER_TYPE_BUY else 'SELL'}")
            self.logger.info(f"   Price: {price:.5f}, SL: {sl:.5f}, Volume: {self.lot_size}")
            self.position_open = True
            self.position_type = order_type_code
            self.position_ticket = result.order
            
            return True
            
        except Exception as e:
            self.logger.error(f"Error placing order: {e}")
            return False

    def close_all_positions(self):
        """Close all open positions for the symbol"""
        try:
            positions = mt5.positions_get(symbol=self.symbol)
            if not positions:
                self.logger.info("No positions to close")
                return True
            
            closed_count = 0
            for position in positions:
                order_type = mt5.ORDER_TYPE_SELL if position.type == 0 else mt5.ORDER_TYPE_BUY  # Opposite to close
                tick = mt5.symbol_info_tick(self.symbol)
                price = tick.ask if order_type == mt5.ORDER_TYPE_BUY else tick.bid
                
                request = {
                    "action": mt5.TRADE_ACTION_DEAL,
                    "symbol": self.symbol,
                    "volume": position.volume,
                    "type": order_type,
                    "position": position.ticket,
                    "price": price,
                    "deviation": 20,
                    "magic": 1001,
                    "comment": "Close by Bot",
                    "type_time": mt5.ORDER_TIME_GTC,
                    "type_filling": mt5.ORDER_FILLING_RETURN,  # Use RETURN for forex
                }
                
                result = mt5.order_send(request)
                if result.retcode == mt5.TRADE_RETCODE_DONE:
                    closed_count += 1
                    self.logger.info(f"✅ Closed position: {position.ticket}, Profit: ${position.profit:.2f}")
                else:
                    self.logger.error(f"❌ Failed to close position {position.ticket}. Retcode: {result.retcode}")
                    
                    # Try with FOK filling mode if RETURN fails
                    if result.retcode == 10030:
                        self.logger.info("Retrying with ORDER_FILLING_FOK...")
                        request["type_filling"] = mt5.ORDER_FILLING_FOK
                        result = mt5.order_send(request)
                        
                        if result.retcode == mt5.TRADE_RETCODE_DONE:
                            closed_count += 1
                            self.logger.info(f"✅ Closed position: {position.ticket}, Profit: ${position.profit:.2f}")
                        else:
                            self.logger.error(f"❌ Still failed to close position {position.ticket}. Retcode: {result.retcode}")
            
            if closed_count == len(positions):
                self.position_open = False
                self.position_type = None
                self.position_ticket = None
                self.logger.info("All positions closed successfully")
                return True
            else:
                return False
                
        except Exception as e:
            self.logger.error(f"Error closing positions: {e}")
            return False

    def modify_stop_loss(self, sl_price):
        """Modify stop loss for current position"""
        try:
            positions = mt5.positions_get(symbol=self.symbol)
            if not positions:
                return False
            
            for position in positions:
                if abs(position.sl - sl_price) > 0.00001:  # Only modify if SL changed significantly
                    request = {
                        "action": mt5.TRADE_ACTION_SLTP,
                        "symbol": self.symbol,
                        "sl": sl_price,
                        "position": position.ticket,
                    }
                    
                    result = mt5.order_send(request)
                    if result.retcode == mt5.TRADE_RETCODE_DONE:
                        self.logger.info(f"🔄 SL modified to: {sl_price:.5f}")
                    else:
                        self.logger.error(f"Failed to modify SL. Retcode: {result.retcode}")
                        return False
            
            return True
            
        except Exception as e:
            self.logger.error(f"Error modifying stop loss: {e}")
            return False

    def check_position_status(self):
        """Check if current position is still open"""
        try:
            positions = mt5.positions_get(symbol=self.symbol)
            if not positions:
                if self.position_open:  # Position was closed
                    self.logger.info("Position closed (SL/TP hit or manually closed)")
                self.position_open = False
                self.position_type = None
                self.position_ticket = None
                return False
            
            # Check if our position is still there
            if self.position_ticket:
                for pos in positions:
                    if pos.ticket == self.position_ticket:
                        return True
            
            # Position not found
            self.position_open = False
            self.position_type = None
            self.position_ticket = None
            return False
            
        except Exception as e:
            self.logger.error(f"Error checking position status: {e}")
            return False

    def run_trading_bot(self):
        """Main trading bot loop"""
        self.logger.info("🚀 Starting SuperTrend Trading Bot...")
        self.logger.info("📈 Strategy: Buy on Bullish Flip, Sell on Bearish Flip, Trailing SL at SuperTrend")
        self.logger.info("⏰ Bot will check signals every 30 seconds")
        
        try:
            while True:
                # Print status every 30 seconds
                self.print_status_log()
                
                # Check if position was closed by stop loss or manually
                if self.position_open:
                    if not self.check_position_status():
                        self.logger.info("Position was closed, waiting for new signals...")
                        # Continue to check for new signals even if position was closed
                
                # Get current signal
                signal, current_supertrend, current_direction = self.get_current_signal()
                
                if self.position_open:
                    # Modify trailing stop loss
                    if self.modify_stop_loss(current_supertrend):
                        self.logger.debug(f"Trailing SL updated to: {current_supertrend:.5f}")
                    
                    # Check for exit by opposite signal (optional - you can remove this if you only want to use trailing SL)
                    if (self.position_type == mt5.ORDER_TYPE_BUY and signal == -1) or \
                       (self.position_type == mt5.ORDER_TYPE_SELL and signal == 1):
                        self.logger.info("🔄 Opposite signal detected, closing position...")
                        self.close_all_positions()
                
                else:
                    # Check for new entry signals
                    if signal == 1:  # Buy signal
                        self.logger.info("🎯 EXECUTING BUY ORDER - Bullish Flip Detected")
                        if self.place_order(mt5.ORDER_TYPE_BUY, current_supertrend):
                            self.logger.info("✅ BUY position opened successfully")
                        else:
                            self.logger.error("❌ Failed to open BUY position")
                    
                    elif signal == -1:  # Sell signal
                        self.logger.info("🎯 EXECUTING SELL ORDER - Bearish Flip Detected")
                        if self.place_order(mt5.ORDER_TYPE_SELL, current_supertrend):
                            self.logger.info("✅ SELL position opened successfully")
                        else:
                            self.logger.error("❌ Failed to open SELL position")
                
                # Wait for next check (30 seconds)
                time.sleep(30)
                
        except KeyboardInterrupt:
            self.logger.info("🛑 Bot stopped by user")
        except Exception as e:
            self.logger.error(f"❌ Bot error: {e}")
        finally:
            self.logger.info("🔴 Shutting down bot...")
            self.close_all_positions()
            mt5.shutdown()
            self.logger.info("✅ Bot shutdown complete")

# Run the trading bot
if __name__ == "__main__":
    bot = SuperTrendTradingBot(
        symbol="EURUSD",
        timeframe=mt5.TIMEFRAME_M1,
        lot_size=0.1
    )
    
    if bot.initialize_mt5():
        bot.run_trading_bot()
    else:
        print("❌ Failed to initialize MT5. Please check your connection details.")
"""
Backtest de las señales con velas 1h de BingX. No envía nada ni opera.

  python backtest.py --days 30            reglas nuevas
  python backtest.py --days 30 --old      reglas v1.0 (aproximadas: solo velas cerradas)
  python backtest.py --coins GATO,FRAX

Límites: solo monedas que HOY siguen listadas (sesgo de supervivencia), filtradas
por el volumen actual, sin funding. Si una vela toca stop y objetivo, cuenta el stop.
"""
import argparse
import logging

import config
import utils
import bot_scanner
import bot_validator
import bot_signal

WARMUP = 100
HOLD_HOURS = 24
COST = 0.002  # comisiones + deslizamiento, ida y vuelta


def signal_new(w):
    pump = bot_scanner.detect_pump(w)
    if not pump:
        return None
    val = bot_validator.evaluate(w, pump['price'], pump['high_24h'])
    if not val['is_valid']:
        return None
    plan = bot_signal.build_trade_plan(pump, val)
    return plan and (plan['stop'], plan['targets'][0][1])


def signal_old(w):
    price = float(w['close'].iloc[-1])
    change = utils.calculate_price_change_percent(w, 24)
    if not (change >= config.PUMP_THRESHOLD_PERCENT
            and utils.calculate_rsi(w).iloc[-1] >= config.RSI_OVERBOUGHT
            and (w['volume'] * w['close']).tail(24).sum() >= config.MIN_VOLUME_24H_USDT):
        return None
    r = w.tail(20)
    vwap = (r['volume'] * (r['high'] + r['low'] + r['close']) / 3).sum() / r['volume'].sum()
    votes = (utils.detect_volume_divergence(r, config.VOLUME_DIVERGENCE_LOOKBACK),
             utils.detect_long_upper_wick(r, config.MIN_WICK_RATIO),
             (price - vwap) / r['close'].std() > 2.0)
    if sum(votes) < 2:
        return None
    mid = (price + price / (1 + change / 100)) / 2
    return w['high'].tail(24).max() * 1.02, vwap if vwap < price else mid


def simulate(df, rule):
    """Recorre el histórico y devuelve (R, subida máxima en contra) por señal."""
    trades, next_ok = [], 0
    hot = (df['close'].pct_change(24) * 100).rolling(config.PUMP_WINDOW_HOURS, min_periods=1).max()
    for i in range(WARMUP - 1, len(df) - HOLD_HOURS):
        if i < next_ok or not hot.iloc[i] >= config.PUMP_THRESHOLD_PERCENT:
            continue
        sig = rule(df.iloc[i - WARMUP + 1:i + 1])
        if not sig:
            continue
        stop, target = sig
        entry = df['close'].iloc[i]
        future = df.iloc[i + 1:i + 1 + HOLD_HOURS]
        exit_price = future['close'].iloc[-1]
        for high, low in zip(future['high'], future['low']):
            if high >= stop:
                exit_price = stop
                break
            if low <= target:
                exit_price = target
                break
        r = (entry - exit_price - entry * COST) / (stop - entry)
        trades.append((r, future['high'].max() / entry - 1))
        next_ok = i + config.SIGNAL_COOLDOWN_HOURS
    return trades


def main():
    p = argparse.ArgumentParser()
    p.add_argument('--days', type=int, default=30)
    p.add_argument('--coins', help="lista separada por comas")
    p.add_argument('--old', action='store_true')
    args = p.parse_args()
    logging.getLogger().setLevel(logging.WARNING)

    if args.coins:
        symbols = [utils.format_symbol(c.strip()) for c in args.coins.split(',')]
    else:
        tickers = utils.get_exchange().fetch_tickers()
        symbols = [s for s, t in tickers.items() if utils.is_crypto_perp(s)
                   and (t.get('quoteVolume') or 0) >= config.MIN_VOLUME_24H_USDT]

    days = min(args.days, 54)  # BingX devuelve como máximo 1440 velas
    limit = WARMUP + days * 24 + HOLD_HOURS
    trades = []
    for n, symbol in enumerate(symbols, 1):
        print(f"\r{n}/{len(symbols)} {symbol:<30}", end='', flush=True)
        df = utils.fetch_ohlcv(symbol, '1h', limit)
        if df is None or len(df) <= WARMUP + HOLD_HOURS:
            continue
        df = utils.drop_open_candle(df, '1h')
        trades += simulate(df, signal_old if args.old else signal_new)

    print(f"\n\nReglas: {'v1.0' if args.old else 'v1.1'} | {len(symbols)} monedas | {days} días")
    if not trades:
        print("Sin señales.")
        return
    rs = [r for r, _ in trades]
    n = len(rs)
    print(f"Señales: {n} ({n / days:.1f} al día)")
    print(f"Ganadoras: {sum(r > 0 for r in rs) / n:.0%}")
    print(f"R medio por señal: {sum(rs) / n:+.2f} | R total: {sum(rs):+.1f}  (1R = lo arriesgado hasta el stop)")
    for level in (0.2, 0.5, 1.0):
        print(f"Sin stop, subieron más de {level:.0%} en contra en {HOLD_HOURS}h: "
              f"{sum(m > level for _, m in trades) / n:.0%}")


if __name__ == '__main__':
    main()

"""
BOT 1: SCANNER
Detecta pumps extremos recientes (subida 24h y RSI altos en las últimas horas).
Este bot SOLO filtra el ruido. No confirma nada todavía.
"""
import logging
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Dict, List, Optional

import pandas as pd

import config
import utils

logger = logging.getLogger(__name__)


def detect_pump(df: pd.DataFrame) -> Optional[Dict]:
    """
    Recibe velas de 1h (la última puede estar formándose).
    El pump se "recuerda" PUMP_WINDOW_HOURS: así el Bot 2 puede confirmar el giro
    cuando el RSI ya ha empezado a bajar.
    """
    window = config.PUMP_WINDOW_HOURS
    if len(df) < 24 + window:
        return None

    changes = (df['close'].pct_change(24) * 100).tail(window)
    if not (changes.max() >= config.PUMP_THRESHOLD_PERCENT):
        return None

    price = float(df['close'].iloc[-1])
    base = float(df['close'].shift(24).loc[changes.idxmax()])
    peak = float(df['high'].tail(24).max())
    if peak <= base or (peak - price) / (peak - base) * 100 > config.MAX_RETRACE_PERCENT:
        return None

    rsi = utils.calculate_rsi(df)
    if not (rsi.tail(window).max() >= config.RSI_OVERBOUGHT):
        return None

    # Volumen 24h en USDT (aprox.)
    volume_24h = float((df['volume'] * df['close']).tail(24).sum())
    if not (volume_24h >= config.MIN_VOLUME_24H_USDT):
        return None

    return {
        'price': price,
        'base_price': base,
        'price_change_24h': round(float(changes.max()), 2),
        'rsi': round(float(rsi.iloc[-1]), 2),
        'rsi_peak': round(float(rsi.tail(window).max()), 2),
        'volume_24h': round(volume_24h, 2),
        'high_24h': peak,
        'low_24h': float(df['low'].tail(24).min()),
    }


def build_universe() -> List[str]:
    """Todas las monedas de BingX, o solo la watchlist si SCAN_ALL_MARKETS=false."""
    if config.SCAN_ALL_MARKETS:
        try:
            return utils.list_all_coins()
        except Exception as e:
            logger.error(f"No se pudo obtener la lista de BingX, uso la watchlist: {e}")
    return list(config.WATCHLIST)


def _analyze(coin: str):
    """Descarga las velas de una moneda. Devuelve (tiene_datos, candidato o None)."""
    try:
        symbol = utils.format_symbol(coin)
        df = utils.fetch_ohlcv(symbol, config.CANDLE_TIMEFRAME, config.LOOKBACK_CANDLES)
        if df is None:
            return False, None
        pump = detect_pump(df)
        return True, pump and {'coin': coin, 'symbol': symbol, 'df': df, **pump}
    except Exception as e:
        logger.error(f"Error analizando {coin}: {e}")
        return False, None


def scan_for_pumps() -> List[Dict]:
    """Analiza todas las monedas y retorna las que cumplen los criterios iniciales."""
    coins = build_universe()
    logger.info(f"Analizando {len(coins)} monedas...")
    start = time.monotonic()

    with ThreadPoolExecutor(config.SCAN_WORKERS) as pool:
        results = list(pool.map(_analyze, coins))
    failed = sum(not ok for ok, _ in results)

    # Segunda descarga solo de los candidatos: el precio de la señal debe ser actual
    candidates = []
    for _, hit in results:
        if not hit:
            continue
        fresh = _analyze(hit['coin'])[1]
        if fresh:
            candidates.append(fresh)
            logger.info(f"✅ {fresh['coin']} pasa al Bot 2 (pump {fresh['price_change_24h']}%, RSI pico {fresh['rsi_peak']})")

    logger.info(f"Scanner completado: {len(candidates)} candidatos de {len(coins)} monedas "
                f"({failed} sin datos) en {time.monotonic() - start:.0f}s")
    return candidates

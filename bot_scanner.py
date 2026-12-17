"""
BOT 1: SCANNER
Detecta pumps extremos (>20% en 24h) con RSI>75.
Este bot SOLO filtra el ruido. No confirma nada todavía.
"""
import logging
from typing import Dict, List
import config
import utils

logger = logging.getLogger(__name__)


def scan_for_pumps() -> List[Dict]:
    """
    Escanea toda la watchlist buscando pumps extremos.
    Retorna lista de monedas que cumplen criterios iniciales.
    """
    candidates = []

    coins = utils.list_coins()
    for coin in coins:
        try:
            symbol = utils.format_symbol(coin)
            logger.info(f"Escaneando {coin}...")

            # Obtener velas
            df = utils.fetch_ohlcv(symbol, config.CANDLE_TIMEFRAME, config.LOOKBACK_CANDLES)
            if df is None or len(df) < 25:
                continue

            # Calcular indicadores
            price_change = utils.calculate_price_change_percent(df, periods=24)
            rsi_series = utils.calculate_rsi(df)
            rsi_now = rsi_series.iloc[-1]
            current_price = df['close'].iloc[-1]
            # Volumen 24h en USDT (aprox.): volumen en moneda base x precio de cierre de cada vela
            volume_24h = float((df['volume'] * df['close']).tail(24).sum())

            logger.info(f"{coin}: Pump {price_change:.2f}%, RSI {rsi_now:.2f}, Vol ${volume_24h:,.0f}")

            # Filtros (en positivo: un NaN también descarta la moneda)
            if not (price_change >= config.PUMP_THRESHOLD_PERCENT):
                continue
            if not (rsi_now >= config.RSI_OVERBOUGHT):
                continue
            if not (volume_24h >= config.MIN_VOLUME_24H_USDT):
                continue

            candidate = {
                'coin': coin,
                'symbol': symbol,
                'price': current_price,
                'price_change_24h': round(price_change, 2),
                'rsi': round(rsi_now, 2),
                'volume_24h': round(volume_24h, 2),
                'high_24h': float(df['high'].tail(24).max()),
                'low_24h': float(df['low'].tail(24).min()),
            }

            candidates.append(candidate)
            logger.info(f"✅ {coin} pasa al Bot 2 (pump {price_change:.1f}%, RSI {rsi_now:.1f})")

        except Exception as e:
            logger.error(f"Error escaneando {coin}: {e}")
            continue

    logger.info(f"Scanner completado: {len(candidates)} candidatos de {len(coins)} monedas analizadas")
    return candidates


def vote(candidate: Dict) -> bool:
    """
    El Bot 1 vota SÍ si detectó pump extremo.
    Este bot ya hizo su trabajo en scan_for_pumps(), así que siempre vota True
    para los candidatos que recibe.
    """
    return True

"""
Funciones compartidas entre los 3 bots.
Incluye conexión a BingX, cálculo de indicadores y envío a Telegram.
"""
import ccxt
import pandas as pd
import ta
import requests
import logging
from datetime import datetime
from typing import Optional, Dict, List

import config

logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)


# ═══════════════════════════════════════════════════════
# CONEXIÓN A BINGX
# ═══════════════════════════════════════════════════════
_exchange: Optional[ccxt.bingx] = None


def get_exchange() -> ccxt.bingx:
    """Devuelve una única instancia de BingX (reutiliza los mercados ya cargados)."""
    global _exchange
    if _exchange is None:
        _exchange = ccxt.bingx({
            'apiKey': config.BINGX_API_KEY,
            'secret': config.BINGX_API_SECRET,
            'enableRateLimit': True,
            'options': {
                'defaultType': 'swap',  # Futuros perpetuos
            }
        })
    return _exchange


def fetch_ohlcv(symbol: str, timeframe: str = "1h", limit: int = 48) -> Optional[pd.DataFrame]:
    """
    Obtiene velas OHLCV de BingX y las convierte a DataFrame.
    symbol: formato "BTC/USDT:USDT" para perpetuos
    """
    try:
        exchange = get_exchange()
        ohlcv = exchange.fetch_ohlcv(symbol, timeframe, limit=limit)
        df = pd.DataFrame(ohlcv, columns=['timestamp', 'open', 'high', 'low', 'close', 'volume'])
        df['timestamp'] = pd.to_datetime(df['timestamp'], unit='ms')
        return df
    except Exception as e:
        logger.error(f"Error obteniendo OHLCV de {symbol}: {e}")
        return None


def format_symbol(coin: str) -> str:
    """Convierte 'GATO' a 'GATO/USDT:USDT' para perpetuos."""
    return f"{coin.upper()}/USDT:USDT"


# ═══════════════════════════════════════════════════════
# UNIVERSO DE MONEDAS
def list_coins() -> List[str]:
    """
    Monedas a analizar. Con WATCHLIST=ALL usa UNA consulta de tickers de todos los perpetuos
    y deja solo las que ya apuntan a pump y tienen volumen suficiente.
    """
    if config.WATCHLIST != ["ALL"]:
        return config.WATCHLIST
    exchange = get_exchange()
    markets = exchange.load_markets(True)          # recarga: incluye monedas nuevas
    tickers = exchange.fetch_tickers()
    found, total, with_data = [], 0, 0
    for symbol, t in tickers.items():
        m = markets.get(symbol)
        if (not m or not m.get('swap') or m.get('quote') != 'USDT' or m.get('settle') != 'USDT'
                or m.get('active') is False or str(m.get('id', '')).startswith('NC')):  # NC = TradFi
            continue
        total += 1
        pct = t.get('percentage')
        if pct is None:
            raw = str((t.get('info') or {}).get('priceChangePercent', '')).rstrip('%')
            pct = float(raw) if raw else None
        if pct is None:
            continue
        with_data += 1
        volume = t.get('quoteVolume')
        # Margen del 20%: el filtro exacto lo hace después el scanner con las velas
        if pct >= config.PUMP_THRESHOLD_PERCENT * 0.8 and (
                volume is None or volume >= config.MIN_VOLUME_24H_USDT):
            found.append((pct, m['base']))
    if not with_data:
        raise RuntimeError("BingX no devolvió la variación 24h de ningún perpetuo")
    logger.info(f"Universo: {total} perpetuos USDT, {len(found)} para analizar")
    return [coin for _, coin in sorted(found, reverse=True)]


# INDICADORES TÉCNICOS
# ═══════════════════════════════════════════════════════
def calculate_rsi(df: pd.DataFrame, period: int = 14) -> pd.Series:
    """Calcula RSI."""
    return ta.momentum.RSIIndicator(df['close'], window=period).rsi()


def calculate_price_change_percent(df: pd.DataFrame, periods: int = 24) -> float:
    """Calcula % de cambio en las últimas N velas."""
    if len(df) < periods + 1:
        return 0.0
    current = df['close'].iloc[-1]
    past = df['close'].iloc[-(periods + 1)]
    return ((current - past) / past) * 100


def calculate_volume_ma(df: pd.DataFrame, period: int = 20) -> pd.Series:
    """Media móvil de volumen."""
    return df['volume'].rolling(window=period).mean()


def detect_long_upper_wick(df: pd.DataFrame, min_ratio: float = 1.5) -> bool:
    """
    Detecta mecha superior larga (señal de agotamiento).
    Ratio = mecha_superior / cuerpo_de_la_vela
    """
    last = df.iloc[-1]
    body = abs(last['close'] - last['open'])
    upper_wick = last['high'] - max(last['close'], last['open'])

    if body == 0:
        return upper_wick > 0

    ratio = upper_wick / body
    return ratio >= min_ratio


def detect_volume_divergence(df: pd.DataFrame, lookback: int = 5) -> bool:
    """
    Detecta divergencia bajista: precio sube pero volumen baja.
    """
    if len(df) < lookback + 1:
        return False

    price_up = df['close'].iloc[-1] > df['close'].iloc[-lookback]
    vol_ma = calculate_volume_ma(df, 20)
    vol_now = df['volume'].iloc[-1]
    vol_avg = vol_ma.iloc[-1]

    return price_up and (vol_now < vol_avg * 0.8)


# ═══════════════════════════════════════════════════════
# DATOS ADICIONALES (Open Interest)
# ═══════════════════════════════════════════════════════
def fetch_open_interest(symbol: str) -> Optional[Dict]:
    """Obtiene Open Interest actual."""
    try:
        exchange = get_exchange()
        return exchange.fetch_open_interest(symbol)
    except Exception as e:
        logger.warning(f"No se pudo obtener OI de {symbol}: {e}")
        return None


# ═══════════════════════════════════════════════════════
# TELEGRAM
# ═══════════════════════════════════════════════════════
def send_telegram_message(message: str) -> bool:
    """Envía mensaje al canal de Telegram configurado."""
    if not config.TELEGRAM_BOT_TOKEN or not config.TELEGRAM_CHAT_ID:
        logger.error("Faltan credenciales de Telegram")
        return False

    url = f"https://api.telegram.org/bot{config.TELEGRAM_BOT_TOKEN}/sendMessage"
    payload = {
        'chat_id': config.TELEGRAM_CHAT_ID,
        'text': message,
        'parse_mode': 'HTML',
        'disable_web_page_preview': True
    }

    try:
        response = requests.post(url, json=payload, timeout=10)
        response.raise_for_status()
        logger.info("Mensaje enviado a Telegram")
        return True
    except Exception as e:
        # Los errores de requests incluyen la URL (y por tanto el token): se oculta en el log
        err = str(e).replace(config.TELEGRAM_BOT_TOKEN, "***")
        logger.error(f"Error enviando a Telegram: {err}")
        return False


# ═══════════════════════════════════════════════════════
# CÁLCULO DE TAMAÑO DE POSICIÓN (Sosnoff)
# ═══════════════════════════════════════════════════════
def calculate_position_size(entry_price: float, stop_price: float) -> Dict:
    """
    Calcula tamaño de posición basado en riesgo fijo (1-2% del capital).
    Filosofía Sosnoff: el tamaño es tu única protección.
    El nocional nunca supera MAX_LEVERAGE x capital.
    """
    capital = config.TOTAL_CAPITAL_USDT
    risk_amount = capital * (config.RISK_PER_TRADE_PERCENT / 100)
    price_risk = abs(entry_price - stop_price)

    if price_risk == 0 or entry_price <= 0:
        return {
            'size': 0,
            'notional': 0,
            'risk_usdt': round(risk_amount, 2),
            'leverage': 0,
            'capped': False,
        }

    size = risk_amount / price_risk
    notional = size * entry_price

    # Tope de apalancamiento: si el riesgo fijo pide más nocional, se recorta el tamaño
    max_notional = capital * config.MAX_LEVERAGE
    capped = notional > max_notional
    if capped:
        notional = max_notional
        size = notional / entry_price

    return {
        'size': round(size, 6),
        'notional': round(notional, 2),
        'risk_usdt': round(risk_amount, 2),
        'leverage': (notional / capital) if capital > 0 else 0,
        'capped': capped,
    }

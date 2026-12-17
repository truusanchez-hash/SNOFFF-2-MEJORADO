"""
Funciones compartidas entre los 3 bots.
Incluye conexión a BingX, cálculo de indicadores y envío a Telegram.
"""
import math
import re
import threading
import time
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


_pace_lock = threading.Lock()
_next_slot = 0.0


def _wait_turn():
    """Reparte las peticiones entre hilos sin superar REQUESTS_PER_SECOND."""
    global _next_slot
    with _pace_lock:
        now = time.monotonic()
        slot = max(now, _next_slot)
        _next_slot = slot + 1 / config.REQUESTS_PER_SECOND
    time.sleep(slot - now)


def fetch_ohlcv(symbol: str, timeframe: str = "1h", limit: int = 48) -> Optional[pd.DataFrame]:
    """
    Obtiene velas OHLCV de BingX y las convierte a DataFrame.
    symbol: formato "BTC/USDT:USDT" para perpetuos
    """
    try:
        exchange = get_exchange()
        _wait_turn()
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
        return False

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
def calculate_position_size(entry_price: float, stop_price: float,
                            volume_24h: Optional[float] = None) -> Dict:
    """
    Calcula tamaño de posición basado en riesgo fijo (1-2% del capital).
    Filosofía Sosnoff: el tamaño es tu única protección.
    El nocional nunca supera MAX_LEVERAGE x capital ni MAX_NOTIONAL_VOL_PCT % del volumen 24h
    (si no hay liquidez para entrar y salir, el tamaño se recorta).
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

    # Tope de apalancamiento/liquidez: si el riesgo fijo pide más nocional, se recorta el tamaño
    max_notional = capital * config.MAX_LEVERAGE
    if volume_24h:
        max_notional = min(max_notional, volume_24h * config.MAX_NOTIONAL_VOL_PCT / 100)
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


# ═══════════════════════════════════════════════════════
# VELAS CERRADAS, ATR Y UNIVERSO DE MERCADO
# ═══════════════════════════════════════════════════════
# Perpetuos de acciones, materias primas, divisas e índices de BingX (no son cripto)
TRADFI_RE = re.compile(r"^NC(SK|CO|FX|SI)")


def drop_open_candle(df: pd.DataFrame, timeframe: str) -> pd.DataFrame:
    """Quita la última vela si todavía se está formando."""
    seconds = ccxt.Exchange.parse_timeframe(timeframe)
    now = pd.Timestamp.utcnow().tz_localize(None)
    if df['timestamp'].iloc[-1] + pd.Timedelta(seconds=seconds) > now:
        return df.iloc[:-1]
    return df


def calculate_atr(df: pd.DataFrame, period: int = 14) -> pd.Series:
    """Rango verdadero medio (volatilidad en precio)."""
    return ta.volatility.AverageTrueRange(df['high'], df['low'], df['close'], window=period).average_true_range()


def is_crypto_perp(symbol: str) -> bool:
    coin = symbol.split('/')[0]
    return symbol.endswith('/USDT:USDT') and not TRADFI_RE.match(coin) and coin not in config.EXCLUDE


def list_all_coins() -> List[str]:
    """Todas las monedas con perpetuo USDT activo. Recarga para incluir las recién listadas."""
    markets = get_exchange().load_markets(True)
    return sorted(s.split('/')[0] for s, m in markets.items()
                  if is_crypto_perp(s) and m.get('active') is not False)


def missing_symbols(coins: List[str]) -> List[str]:
    """Monedas de la watchlist que no tienen perpetuo en BingX."""
    markets = get_exchange().load_markets()
    return [c for c in coins if format_symbol(c) not in markets]


def fetch_funding_percent(symbol: str) -> Optional[float]:
    """Funding actual en %. Positivo: los longs pagan a los shorts."""
    try:
        rate = get_exchange().fetch_funding_rate(symbol).get('fundingRate')
        return None if rate is None else float(rate) * 100
    except Exception as e:
        logger.warning(f"No se pudo obtener funding de {symbol}: {e}")
        return None


def fetch_btc_context() -> Optional[str]:
    """
    Régimen de volatilidad de BTC, tomado del indicador DVOL:
    volatilidad realizada 30d / DVOL, y HV14 frente a HV30. Solo informativo.
    """
    try:
        now = int(time.time() * 1000)
        r = requests.get(
            "https://www.deribit.com/api/v2/public/get_volatility_index_data",
            params={'currency': 'BTC', 'resolution': '1D',
                    'start_timestamp': now - 91 * 86_400_000, 'end_timestamp': now},
            timeout=10)
        r.raise_for_status()
        closes = [row[4] for row in r.json()['result']['data']]
        dvol = closes[-1]
        percentile = 100 * sum(c <= dvol for c in closes[:-1]) / (len(closes) - 1)

        df = drop_open_candle(fetch_ohlcv("BTC/USDT:USDT", "1d", 40), "1d")
        returns = (df['close'] / df['close'].shift(1)).map(math.log)
        hv14, hv30 = (returns.tail(n).std() * math.sqrt(365) * 100 for n in (14, 30))
        ratio = hv30 / dvol * 100
        state = ("EXPANSION" if ratio >= 95 else "IGNITION" if hv14 > hv30
                 else "COILED" if ratio < 60 else "NORMAL")
        return f"{state} | DVOL {dvol:.1f} (percentil 90d: {percentile:.0f}) | RV30/DVOL {ratio:.0f}%"
    except Exception as e:
        logger.warning(f"Sin contexto BTC: {e}")
        return None


# ═══════════════════════════════════════════════════════
# COSTES Y OPEN INTEREST (v2)
# ═══════════════════════════════════════════════════════
def estimate_cost_pct(volume_24h_usdt: Optional[float]) -> float:
    """Coste ida y vuelta en %: comisiones + slippage estimado según el volumen 24h."""
    v = volume_24h_usdt or 0
    slippage = 0.10 if v >= 10e6 else 0.25 if v >= 3e6 else 0.50 if v >= 1e6 else 1.0
    return config.FEE_PCT + slippage


def fetch_open_interest_value(symbol: str) -> Optional[float]:
    """OI actual como número (en monedas si el exchange lo da, así no depende del precio)."""
    oi = fetch_open_interest(symbol)
    if not oi:
        return None
    value = oi.get('openInterestAmount') or oi.get('openInterestValue')
    try:
        return float(value) if value else None
    except (TypeError, ValueError):
        return None

"""
Configuración centralizada del sistema.
Carga variables de entorno y define parámetros de la estrategia.
"""
import os
from dotenv import load_dotenv

load_dotenv()

# Huella de versión: se imprime al arrancar para detectar despliegues con archivos mezclados
CODE_VERSION = "sosnoff-bots-bingx v2.0.0"


def _env(name: str, default: str = "") -> str:
    """Lee una variable de entorno sin espacios ni comillas sobrantes (Railway Raw Editor)."""
    value = os.getenv(name, default).strip().strip('"').strip("'").strip()
    return value or default


def _bool(name: str, default: str) -> bool:
    return _env(name, default).lower() == "true"


# ═══════════════════════════════════════════════════════
# CREDENCIALES
# ═══════════════════════════════════════════════════════
BINGX_API_KEY = _env("BINGX_API_KEY")
BINGX_API_SECRET = _env("BINGX_API_SECRET")
TELEGRAM_BOT_TOKEN = _env("TELEGRAM_BOT_TOKEN")
TELEGRAM_CHAT_ID = _env("TELEGRAM_CHAT_ID")

# ═══════════════════════════════════════════════════════
# GESTIÓN DE RIESGO
# ═══════════════════════════════════════════════════════
TOTAL_CAPITAL_USDT = float(_env("TOTAL_CAPITAL_USDT", "1000"))
RISK_PER_TRADE_PERCENT = float(_env("RISK_PER_TRADE_PERCENT", "1.0"))
MAX_LEVERAGE = int(float(_env("MAX_LEVERAGE", "3")))
MAX_OPEN_SIGNALS = int(_env("MAX_OPEN_SIGNALS", "3"))            # Señales abiertas a la vez (riesgo correlacionado)
DAILY_MAX_LOSS_R = float(_env("DAILY_MAX_LOSS_R", "3.0"))        # Si el día suma ≤ -N R, no se emiten más señales
MAX_NOTIONAL_VOL_PCT = float(_env("MAX_NOTIONAL_VOL_PCT", "0.5"))  # Nocional ≤ N% del volumen 24h (liquidez)

# ═══════════════════════════════════════════════════════
# UMBRALES DE DETECCIÓN (Bot 1)
# ═══════════════════════════════════════════════════════
PUMP_THRESHOLD_PERCENT = float(_env("PUMP_THRESHOLD_PERCENT", "20.0"))
RSI_OVERBOUGHT = float(_env("RSI_OVERBOUGHT", "75"))
MIN_VOLUME_24H_USDT = float(_env("MIN_VOLUME_24H_USDT", "1000000"))  # 1M: por debajo el slippage destruye el edge

# ═══════════════════════════════════════════════════════
# LISTA DE MONEDAS
# ═══════════════════════════════════════════════════════
WATCHLIST_RAW = _env("WATCHLIST", "BROKU,FRAX,GATO,POWER,MONTRA,FLOAT,ZESTU")
WATCHLIST = [coin.strip().upper() for coin in WATCHLIST_RAW.split(",") if coin.strip()]

# ═══════════════════════════════════════════════════════
# INTERVALOS Y TIMING
# ═══════════════════════════════════════════════════════
SCAN_INTERVAL_SECONDS = 300      # Cada cuánto escanear (5 min)
CANDLE_TIMEFRAME = "1h"          # Temporalidad para análisis
LOOKBACK_CANDLES = 100           # Velas hacia atrás (margen para RSI/ATR)
SIGNAL_COOLDOWN_HOURS = float(_env("SIGNAL_COOLDOWN_HOURS", "6"))  # 1 señal por moneda cada N horas (persistente)
HOLD_HOURS = int(_env("HOLD_HOURS", "24"))                          # Salida por tiempo

# ═══════════════════════════════════════════════════════
# VALIDACIÓN (Bot 2): 5 votos, el breakdown es obligatorio
# ═══════════════════════════════════════════════════════
MIN_WICK_RATIO = 1.5             # Mecha superior debe ser 1.5x el cuerpo
VOLUME_DIVERGENCE_LOOKBACK = 5   # Velas para comparar divergencia (regla v1.0 del backtest)
OI_DROP_THRESHOLD_PERCENT = float(_env("OI_DROP_THRESHOLD_PERCENT", "10"))  # Caída de OI desde su pico reciente
USE_OI = _bool("USE_OI", "true")
MIN_VOTES_REQUIRED = int(_env("MIN_VOTES_REQUIRED", "3"))          # De 5 votos
REQUIRE_RED_CANDLE = _bool("REQUIRE_RED_CANDLE", "true")           # No shortear con la última vela verde
REQUIRE_BREAKDOWN = _bool("REQUIRE_BREAKDOWN", "true")             # Ruptura de estructura obligatoria
VOLUME_FADE_RATIO = 0.5          # Volumen < 50% del pico de las últimas 12 velas
MIN_ATR_EXTENSION = 2.0          # Precio a N ATR por encima del VWAP

# ═══════════════════════════════════════════════════════
# PLAN DE OPERACIÓN (Bot 3)
# ═══════════════════════════════════════════════════════
STOP_ATR_MULT = float(_env("STOP_ATR_MULT", "1.0"))              # Stop = máximo + N ATR
STOP_MIN_PERCENT = float(_env("STOP_MIN_PERCENT", "2.0"))        # ...con un mínimo de N% sobre el máximo
MIN_RR = float(_env("MIN_RR", "1.5"))                            # R:R ponderado mínimo
PARTIAL_CLOSE_FRACTION = float(_env("PARTIAL_CLOSE_FRACTION", "0.5"))  # % que se cierra en T1 (luego stop a breakeven)
MAX_NEG_FUNDING_PERCENT = float(_env("MAX_NEG_FUNDING_PERCENT", "0.05"))  # Funding ≤ -N%: squeeze, no se shortea

# ═══════════════════════════════════════════════════════
# COSTES (backtest, diario y mensaje)
# ═══════════════════════════════════════════════════════
FEE_PCT = float(_env("FEE_PCT", "0.10"))                        # Comisiones ida y vuelta (taker 0.05% x2)
# El slippage se estima por volumen 24h en utils.estimate_cost_pct()

# ═══════════════════════════════════════════════════════
# UNIVERSO, MEMORIA DEL PUMP Y DIARIO
# ═══════════════════════════════════════════════════════
SCAN_ALL_MARKETS = _bool("SCAN_ALL_MARKETS", "true")
EXCLUDE = {c.strip().upper() for c in _env("EXCLUDE").split(",") if c.strip()}
REQUESTS_PER_SECOND = float(_env("REQUESTS_PER_SECOND", "8"))   # Margen bajo el límite de BingX
SCAN_WORKERS = 8                 # Descargas en paralelo
PUMP_WINDOW_HOURS = int(_env("PUMP_WINDOW_HOURS", "6"))        # El pump sigue "vivo" N horas
MAX_RETRACE_PERCENT = float(_env("MAX_RETRACE_PERCENT", "30"))  # Si ya devolvió más, llegamos tarde
BTC_CONTEXT = _bool("BTC_CONTEXT", "true")
# En Railway monta un Volume en /data y usa DB_PATH=/data/journal.db para no perder el diario al redesplegar
DB_PATH = _env("DB_PATH", "journal.db")
STATS_DAYS = int(_env("STATS_DAYS", "30"))

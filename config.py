"""
Configuración centralizada del sistema.
Carga variables de entorno y define parámetros de la estrategia.
"""
import os
from dotenv import load_dotenv

load_dotenv()

# Huella de versión: se imprime al arrancar para detectar despliegues con archivos mezclados
CODE_VERSION = "sosnoff-bots-bingx v1.1.0"


def _env(name: str, default: str = "") -> str:
    """Lee una variable de entorno sin espacios ni comillas sobrantes (Railway Raw Editor)."""
    value = os.getenv(name, default).strip().strip('"').strip("'").strip()
    return value or default


# ═══════════════════════════════════════════════════════
# CREDENCIALES
# ═══════════════════════════════════════════════════════
BINGX_API_KEY = _env("BINGX_API_KEY")
BINGX_API_SECRET = _env("BINGX_API_SECRET")
TELEGRAM_BOT_TOKEN = _env("TELEGRAM_BOT_TOKEN")
TELEGRAM_CHAT_ID = _env("TELEGRAM_CHAT_ID")

# ═══════════════════════════════════════════════════════
# GESTIÓN DE RIESGO (Filosofía Sosnoff)
# ═══════════════════════════════════════════════════════
TOTAL_CAPITAL_USDT = float(_env("TOTAL_CAPITAL_USDT", "1000"))
RISK_PER_TRADE_PERCENT = float(_env("RISK_PER_TRADE_PERCENT", "2.0"))
MAX_LEVERAGE = int(float(_env("MAX_LEVERAGE", "3")))

# ═══════════════════════════════════════════════════════
# UMBRALES DE DETECCIÓN
# ═══════════════════════════════════════════════════════
PUMP_THRESHOLD_PERCENT = float(_env("PUMP_THRESHOLD_PERCENT", "20.0"))
RSI_OVERBOUGHT = float(_env("RSI_OVERBOUGHT", "75"))
MIN_VOLUME_24H_USDT = float(_env("MIN_VOLUME_24H_USDT", "100000"))

# ═══════════════════════════════════════════════════════
# LISTA DE MONEDAS
# ═══════════════════════════════════════════════════════
WATCHLIST_RAW = _env("WATCHLIST", "ALL")
WATCHLIST = [coin.strip().upper() for coin in WATCHLIST_RAW.split(",") if coin.strip()]

# ═══════════════════════════════════════════════════════
# INTERVALOS Y TIMING
MAX_SIGNALS_PER_CYCLE = int(_env("MAX_SIGNALS_PER_CYCLE", "5"))
STATE_FILE = _env("STATE_FILE", os.path.join(_env("RAILWAY_VOLUME_MOUNT_PATH", "."), "cooldown.json"))
# ═══════════════════════════════════════════════════════
SCAN_INTERVAL_SECONDS = 300      # Cada cuánto escanear (5 min)
CANDLE_TIMEFRAME = "1h"          # Temporalidad para análisis
LOOKBACK_CANDLES = 48            # Velas hacia atrás (48h en 1h)
SIGNAL_COOLDOWN_HOURS = float(_env("SIGNAL_COOLDOWN_HOURS", "6"))  # Anti-spam: 1 señal por moneda cada N horas

# ═══════════════════════════════════════════════════════
# VALIDACIÓN (Bot 2)
# ═══════════════════════════════════════════════════════
MIN_WICK_RATIO = 1.5             # Mecha superior debe ser 1.5x el cuerpo
VOLUME_DIVERGENCE_LOOKBACK = 5   # Velas para comparar divergencia
OI_DROP_THRESHOLD_PERCENT = 10   # Caída mínima de OI para confirmar

# ═══════════════════════════════════════════════════════
# SISTEMA DE VOTACIÓN
# ═══════════════════════════════════════════════════════
MIN_VOTES_REQUIRED = 2           # De 3 votos del Bot 2, al menos 2 deben ser SÍ

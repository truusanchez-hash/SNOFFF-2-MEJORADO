"""
MAIN: Orquestador del Comité de Bots.
Corre los 3 bots en secuencia cada SCAN_INTERVAL_SECONDS.
Desplegar en Railway como worker.
"""
import json
import time
import logging
import signal
import sys
from typing import Dict

import config
import utils
import bot_scanner
import bot_validator
import bot_signal

logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)

# Anti-spam: instante (epoch) de la última señal enviada por moneda
last_signal_at: Dict[str, float] = {}


def in_cooldown(coin: str) -> bool:
    """True si ya se envió señal de esta moneda dentro de SIGNAL_COOLDOWN_HOURS."""
    last = last_signal_at.get(coin)
    return last is not None and (time.time() - last) < config.SIGNAL_COOLDOWN_HOURS * 3600


def load_cooldowns():
    try:
        with open(config.STATE_FILE, encoding="utf-8") as fh:
            last_signal_at.update(json.load(fh))
    except FileNotFoundError:
        pass
    except (OSError, ValueError) as e:
        logger.warning(f"No se pudo leer el cooldown: {e}")


def save_cooldowns():
    try:
        with open(config.STATE_FILE, "w", encoding="utf-8") as fh:
            json.dump(last_signal_at, fh)
    except OSError as e:
        logger.warning(f"No se pudo guardar el cooldown: {e}")


def run_scan_cycle():
    """
    Ejecuta un ciclo completo:
    1. Bot 1 escanea pumps
    2. Bot 2 valida order flow
    3. Bot 3 envía señal si hay consenso
    """
    logger.info("=" * 60)
    logger.info("🔄 Iniciando ciclo de escaneo")
    logger.info("=" * 60)

    # ─────────────────────────────────────────────────
    # PASO 1: Bot 1 - Scanner
    # ─────────────────────────────────────────────────
    candidates = bot_scanner.scan_for_pumps()

    if not candidates:
        logger.info("💤 No hay pumps extremos. Durmiendo...")
        return

    logger.info(f"🎯 {len(candidates)} candidatos detectados")

    # ─────────────────────────────────────────────────
    # PASO 2: Bot 2 - Validator
    # ─────────────────────────────────────────────────
    validated = []
    for candidate in candidates:
        try:
            validation = bot_validator.validate_candidate(candidate)
        except Exception as e:
            # Un fallo en una moneda no debe abortar el ciclo de las demás
            logger.error(f"Error validando {candidate['coin']}: {e}", exc_info=True)
            continue

        if validation['is_valid']:
            validated.append({
                'candidate': candidate,
                'validation': validation
            })
            logger.info(f"✅ {candidate['coin']} VALIDADO ({validation['affirmative_count']}/3 votos)")
        else:
            logger.info(f"❌ {candidate['coin']} rechazado ({validation['affirmative_count']}/3 votos)")

    if not validated:
        logger.info("💤 Ningún candidato pasó la validación. Durmiendo...")
        return

    # ─────────────────────────────────────────────────
    # PASO 3: Bot 3 - Signal Aggregator
    # ─────────────────────────────────────────────────
    sent = 0
    for item in validated:
        coin = item['candidate']['coin']

        # Evitar spam: solo 1 señal por moneda cada SIGNAL_COOLDOWN_HOURS
        if in_cooldown(coin):
            logger.info(f"⏭️ {coin} en cooldown ({config.SIGNAL_COOLDOWN_HOURS:g}h). Saltando.")
            continue

        if sent >= config.MAX_SIGNALS_PER_CYCLE:
            break

        success = bot_signal.process_signal(item['candidate'], item['validation'])
        if success:
            last_signal_at[coin] = time.time()
            sent += 1
            save_cooldowns()
            logger.info(f"📱 Señal de {coin} enviada a Telegram")

    logger.info("=" * 60)
    logger.info(f"✅ Ciclo completado. {sent} señales enviadas ({len(validated)} validadas).")
    logger.info("=" * 60)


def main():
    """Loop principal."""
    logger.info("🚀 Iniciando Comité de Bots Sosnoff para BingX")
    logger.info(f"🧬 Versión: {config.CODE_VERSION}")
    logger.info(f"📋 Watchlist: {config.WATCHLIST}")
    logger.info(f"💰 Capital: ${config.TOTAL_CAPITAL_USDT}")
    logger.info(f"⚠️  Riesgo/trade: {config.RISK_PER_TRADE_PERCENT}%")

    load_cooldowns()

    # Enviar mensaje de inicio
    try:
        bot_signal.send_startup_message()
    except Exception as e:
        logger.error(f"No se pudo enviar mensaje de inicio: {e}")

    # Loop infinito
    while True:
        try:
            run_scan_cycle()
            logger.info(f"💤 Durmiendo {config.SCAN_INTERVAL_SECONDS}s hasta próximo escaneo...")
            time.sleep(config.SCAN_INTERVAL_SECONDS)
        except KeyboardInterrupt:
            logger.info("🛑 Apagado por usuario")
            sys.exit(0)
        except Exception as e:
            logger.error(f"Error en ciclo principal: {e}", exc_info=True)
            time.sleep(60)  # Espera 1 min antes de reintentar


if __name__ == "__main__":
    # Manejo graceful de señales
    def signal_handler(sig, frame):
        logger.info("🛑 Señal de apagado recibida")
        sys.exit(0)

    signal.signal(signal.SIGTERM, signal_handler)
    signal.signal(signal.SIGINT, signal_handler)

    main()

"""
MAIN: Orquestador del Comité de Bots.
Cada SCAN_INTERVAL_SECONDS: 1) resuelve señales abiertas del diario, 2) escanea,
3) valida, 4) emite señales (con frenos de riesgo). Informe diario a las 00:00 UTC.
Desplegar en Railway como worker.
"""
import logging
import signal
import sys
import time
from datetime import datetime, timezone

import config
import journal
import utils
import bot_scanner
import bot_validator
import bot_signal

logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)

_last_report_day = datetime.now(timezone.utc).strftime("%Y-%m-%d")


def in_cooldown(coin: str) -> bool:
    """True si ya se envió señal de esta moneda dentro de SIGNAL_COOLDOWN_HOURS (persistente)."""
    last = journal.last_signal_ts(coin)
    return last is not None and (time.time() - last) < config.SIGNAL_COOLDOWN_HOURS * 3600


def maybe_daily_report():
    """Envía las estadísticas del diario una vez al día (cambio de día UTC)."""
    global _last_report_day
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    if today != _last_report_day:
        _last_report_day = today
        utils.send_telegram_message(journal.stats_message())


def run_scan_cycle():
    logger.info("=" * 60)
    logger.info("🔄 Iniciando ciclo de escaneo")
    logger.info("=" * 60)

    # PASO 0: resolver señales abiertas (forward test)
    try:
        journal.update_open_signals()
    except Exception as e:
        logger.error(f"Error actualizando el diario: {e}", exc_info=True)

    # PASO 1: Bot 1 - Scanner
    candidates = bot_scanner.scan_for_pumps()
    if not candidates:
        logger.info("💤 No hay pumps extremos. Durmiendo...")
        return
    logger.info(f"🎯 {len(candidates)} candidatos detectados")

    # PASO 2: Bot 2 - Validator
    validated = []
    for candidate in candidates:
        try:
            validation = bot_validator.validate_candidate(candidate)
        except Exception as e:
            logger.error(f"Error validando {candidate['coin']}: {e}", exc_info=True)
            continue
        total = validation.get('total_votes', 5)
        if validation['is_valid']:
            validated.append({'candidate': candidate, 'validation': validation})
            logger.info(f"✅ {candidate['coin']} VALIDADO ({validation['affirmative_count']}/{total} votos)")
        else:
            logger.info(f"❌ {candidate['coin']} rechazado ({validation['affirmative_count']}/{total} votos)")

    if not validated:
        logger.info("💤 Ningún candidato pasó la validación. Durmiendo...")
        return

    # PASO 3: Bot 3 - Signal Aggregator (mejores primero: más votos, luego más volumen)
    validated.sort(key=lambda i: (-i['validation']['affirmative_count'], -i['candidate']['volume_24h']))
    sent = 0
    for item in validated:
        coin = item['candidate']['coin']
        if in_cooldown(coin):
            logger.info(f"⏭️ {coin} en cooldown ({config.SIGNAL_COOLDOWN_HOURS:g}h). Saltando.")
            continue
        allowed, reason = journal.risk_gate()
        if not allowed:
            logger.warning(f"⛔ Freno de riesgo: {reason}. No se emiten más señales en este ciclo.")
            break
        if bot_signal.process_signal(item['candidate'], item['validation']):
            sent += 1

    logger.info("=" * 60)
    logger.info(f"✅ Ciclo completado. {sent} señales enviadas ({len(validated)} validadas).")
    logger.info("=" * 60)


def main():
    """Loop principal."""
    logger.info("🚀 Iniciando Comité de Bots Sosnoff para BingX")
    logger.info(f"🧬 Versión: {config.CODE_VERSION}")
    logger.info(f"💰 Capital: ${config.TOTAL_CAPITAL_USDT} · Riesgo/trade: {config.RISK_PER_TRADE_PERCENT}%")
    logger.info(f"🗄️  Diario: {config.DB_PATH}")

    journal.init()
    try:
        bot_signal.send_startup_message()
    except Exception as e:
        logger.error(f"No se pudo enviar mensaje de inicio: {e}")

    while True:
        try:
            run_scan_cycle()
            maybe_daily_report()
            logger.info(f"💤 Durmiendo {config.SCAN_INTERVAL_SECONDS}s hasta próximo escaneo...")
            time.sleep(config.SCAN_INTERVAL_SECONDS)
        except KeyboardInterrupt:
            logger.info("🛑 Apagado por usuario")
            sys.exit(0)
        except Exception as e:
            logger.error(f"Error en ciclo principal: {e}", exc_info=True)
            time.sleep(60)


if __name__ == "__main__":
    def signal_handler(sig, frame):
        logger.info("🛑 Señal de apagado recibida")
        sys.exit(0)

    signal.signal(signal.SIGTERM, signal_handler)
    signal.signal(signal.SIGINT, signal_handler)
    main()

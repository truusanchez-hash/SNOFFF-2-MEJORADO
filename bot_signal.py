"""
BOT 3: SIGNAL AGGREGATOR
Recibe candidatos validados, calcula tamaño de posición estilo Sosnoff,
y envía señal detallada a Telegram.
"""
import logging
from datetime import datetime
from typing import Dict, List
import config
import utils

logger = logging.getLogger(__name__)


def build_signal_message(candidate: Dict, validation: Dict) -> str:
    """
    Construye el mensaje HTML detallado para Telegram.
    """
    coin = candidate['coin']
    price = candidate['price']
    pump_pct = candidate['price_change_24h']
    rsi = candidate['rsi']

    # Calcular stop loss (sobre el máximo de la mecha)
    high_24h = candidate['high_24h']
    stop_price = high_24h * 1.02  # 2% sobre el máximo

    # Tamaño de posición (Sosnoff: 1-2% del capital)
    pos = utils.calculate_position_size(price, stop_price)

    # Target 2: 50% del pump (retroceso a la mitad del movimiento de 24h)
    base_price = price / (1 + pump_pct / 100)
    target_2 = (price + base_price) / 2
    reward_2_pct = ((price - target_2) / price) * 100

    # Target 1: VWAP (reversión a la media). Si no está por debajo del precio, usa Target 2
    vwap = validation.get('vwap')
    target_1 = vwap if vwap and vwap < price else target_2
    reward_1_pct = ((price - target_1) / price) * 100

    # Risk/Reward
    risk_pct = ((stop_price - price) / price) * 100
    rr_ratio = reward_1_pct / risk_pct if risk_pct > 0 else 0

    # Timestamp
    now = datetime.utcnow().strftime("%Y-%m-%d %H:%M UTC")

    # Construir razones
    reasons_text = "\n".join([f"  • {r}" for r in validation.get('reasons', [])])

    # Aviso si el tope de apalancamiento recortó el tamaño
    capped_note = "\n  ⚠️ Tamaño recortado por el tope de apalancamiento" if pos.get('capped') else ""

    message = f"""
🚨 <b>SEÑAL SOSNOFF — FADE THE PUMP</b> 🚨

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
<b>🪙 Moneda:</b> #{coin}/USDT (Perpetuo)
<b>📅 Fecha:</b> {now}
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

📊 <b>CONTEXTO DEL PUMP</b>
  • Precio actual: <code>${price:.8f}</code>
  • Subida 24h: <b>+{pump_pct:.1f}%</b> 🔥
  • RSI (14): <b>{rsi:.1f}</b> (sobrecompra)
  • Máximo 24h: <code>${high_24h:.8f}</code>

✅ <b>VALIDACIÓN (Bot 2)</b>
  • Votos afirmativos: <b>{validation['affirmative_count']}/3</b>
{reasons_text}

💰 <b>OPERACIÓN SUGERIDA (SHORT)</b>
  • Entrada: <code>${price:.8f}</code>
  • Stop Loss: <code>${stop_price:.8f}</code> (-{risk_pct:.2f}%)
  • Target 1 (VWAP): <code>${target_1:.8f}</code> (+{reward_1_pct:.2f}%)
  • Target 2 (50% pump): <code>${target_2:.8f}</code> (+{reward_2_pct:.2f}%)
  • Risk/Reward: <b>1:{rr_ratio:.2f}</b>

🎯 <b>TAMAÑO DE POSICIÓN (Sosnoff)</b>
  • Capital total: ${config.TOTAL_CAPITAL_USDT:,.2f}
  • Riesgo por trade: {config.RISK_PER_TRADE_PERCENT}% = <b>${pos['risk_usdt']:,.2f}</b>
  • Tamaño sugerido: <code>{pos['size']:.6f} {coin}</code>
  • Nocional: ${pos['notional']:,.2f}
  • Apalancamiento máx: <b>{pos['leverage']:.1f}x</b>{capped_note}

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
⚠️ <b>RECORDATORIOS SOSNOFF</b>
  ⚠️ El riesgo calculado SOLO se cumple si sales en el stop
  ⚠️ Sin stop, la pérdida de un short no tiene límite
  ✅ Cierra 50% al tocar VWAP
  ✅ Si rompe máximo con volumen → cierra manual
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

<i>Este bot NO es consejo financiero. Opera bajo tu propio riesgo.</i>
"""
    return message.strip()


def process_signal(candidate: Dict, validation: Dict) -> bool:
    """
    Procesa una señal validada y la envía a Telegram.
    """
    try:
        message = build_signal_message(candidate, validation)
        success = utils.send_telegram_message(message)

        if success:
            logger.info(f"✅ Señal de {candidate['coin']} enviada a Telegram")
        else:
            logger.error(f"❌ Error enviando señal de {candidate['coin']}")

        return success
    except Exception as e:
        logger.error(f"Error procesando señal: {e}")
        return False


def send_startup_message():
    """Mensaje de inicio al arrancar el bot."""
    msg = f"""
🤖 <b>Comité de Bots Sosnoff — ONLINE</b>

✅ Bot 1 (Scanner): Activo
✅ Bot 2 (Validator): Activo
✅ Bot 3 (Signal): Activo

📋 <b>Configuración:</b>
  • Versión: {config.CODE_VERSION}
  • Watchlist: {', '.join(config.WATCHLIST)}
  • Umbral pump: {config.PUMP_THRESHOLD_PERCENT}%
  • RSI sobrecompra: {config.RSI_OVERBOUGHT}
  • Capital: ${config.TOTAL_CAPITAL_USDT:,.2f}
  • Riesgo/trade: {config.RISK_PER_TRADE_PERCENT}%
  • Intervalo escaneo: {config.SCAN_INTERVAL_SECONDS}s

🔍 Esperando pumps extremos...
"""
    utils.send_telegram_message(msg.strip())

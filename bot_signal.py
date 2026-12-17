"""
BOT 3: SIGNAL AGGREGATOR
Recibe candidatos validados, construye el plan (stop duro, objetivos, R:R ponderado),
filtra por funding y liquidez, calcula el tamaño por riesgo fijo, registra la señal
en el diario y la envía a Telegram.
"""
import logging
from datetime import datetime, timezone
from typing import Dict, Optional

import config
import journal
import utils

logger = logging.getLogger(__name__)


def build_trade_plan(candidate: Dict, validation: Dict) -> Optional[Dict]:
    """
    Stop y objetivos. Devuelve None si no hay objetivo por debajo del precio
    o si el R:R ponderado no llega a MIN_RR. Función pura: la usa también el backtest.
    """
    price = candidate['price']
    peak = candidate['high_24h']
    # Stop: máximo + N ATR (mínimo N% del máximo). Más volatilidad = stop más lejos = menos tamaño
    stop = peak + max((validation.get('atr') or 0) * config.STOP_ATR_MULT,
                      peak * config.STOP_MIN_PERCENT / 100)

    targets = [("50% del pump", (peak + candidate['base_price']) / 2)]
    vwap = validation.get('vwap')
    if vwap:
        targets.append(("VWAP", vwap))
    targets = sorted([t for t in targets if t[1] < price], key=lambda t: -t[1])[:2]
    if not targets:
        return None

    risk = stop - price
    if risk <= 0:
        return None
    d1 = price - targets[0][1]
    if len(targets) > 1:
        reward = config.PARTIAL_CLOSE_FRACTION * d1 + (1 - config.PARTIAL_CLOSE_FRACTION) * (price - targets[1][1])
    else:
        reward = d1  # el resto va a salida por tiempo: no se cuenta
    rr = reward / risk
    if rr < config.MIN_RR:
        return None
    return {'stop': stop, 'targets': targets, 'rr': rr}


def build_signal_message(signal_id: int, candidate: Dict, validation: Dict, plan: Dict, pos: Dict,
                         cost_pct: float, funding: Optional[float] = None,
                         btc: Optional[str] = None) -> str:
    """Construye el mensaje HTML detallado para Telegram."""
    coin = candidate['coin']
    price = candidate['price']
    stop_price = plan['stop']
    risk_pct = (stop_price - price) / price * 100
    cost_r = cost_pct / risk_pct

    target_lines = "\n".join(
        f"  • T{i} ({name}): <code>${value:.8f}</code> (-{(price - value) / price * 100:.2f}%)"
        for i, (name, value) in enumerate(plan['targets'], 1))

    if funding is None:
        funding_line = ""
    else:
        note = " (a favor del short)" if funding >= 0 else " ⚠️ los shorts pagan"
        funding_line = f"\n  • Funding: <b>{funding:+.4f}%</b>{note}"
    btc_line = f"\n  • BTC: {btc}" if btc else ""
    reasons_text = "\n".join(f"  • {r}" for r in validation.get('reasons', []))
    capped_note = "\n  ⚠️ Tamaño recortado por apalancamiento/liquidez" if pos.get('capped') else ""
    now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    partial = int(config.PARTIAL_CLOSE_FRACTION * 100)
    final_leg = "T2" if len(plan['targets']) > 1 else f"salida por tiempo ({config.HOLD_HOURS}h)"

    message = f"""
🚨 <b>SEÑAL #{signal_id} — FADE THE PUMP (SHORT)</b> 🚨

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
<b>🪙 Moneda:</b> #{coin}/USDT (Perpetuo)
<b>📅 Fecha:</b> {now}
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

📊 <b>CONTEXTO DEL PUMP</b>
  • Precio actual: <code>${price:.8f}</code>
  • Subida 24h (pico reciente): <b>+{candidate['price_change_24h']:.1f}%</b> 🔥
  • RSI (14): <b>{candidate['rsi']:.1f}</b> (pico {candidate['rsi_peak']:.1f})
  • Máximo 24h: <code>${candidate['high_24h']:.8f}</code>
  • Volumen 24h: ${candidate['volume_24h']:,.0f}{funding_line}{btc_line}

✅ <b>VALIDACIÓN (Bot 2)</b>
  • Votos: <b>{validation['affirmative_count']}/{validation.get('total_votes', 5)}</b>
{reasons_text}

💰 <b>OPERACIÓN</b>
  • Entrada: <code>${price:.8f}</code>
  • Stop duro: <code>${stop_price:.8f}</code> (+{risk_pct:.2f}% en contra)
{target_lines}
  • R:R ponderado: <b>1:{plan['rr']:.2f}</b> · coste est. {cost_pct:.2f}% ≈ {cost_r:.2f}R

🎯 <b>TAMAÑO</b>
  • Capital: ${config.TOTAL_CAPITAL_USDT:,.2f} · Riesgo: {config.RISK_PER_TRADE_PERCENT}% = <b>${pos['risk_usdt']:,.2f}</b>
  • Tamaño: <code>{pos['size']:.6f} {coin}</code> · Nocional: ${pos['notional']:,.2f}
  • Apalancamiento: <b>{pos['leverage']:.1f}x</b>{capped_note}

📋 <b>GESTIÓN</b>
  ✅ Coloca el STOP DURO en el exchange al abrir
  ✅ Cierra {partial}% en T1 y mueve el stop a la entrada
  ✅ Resto: {final_leg}
  ❌ No promedies en contra ni muevas el stop hacia arriba
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

<i>Este bot NO es consejo financiero. Opera bajo tu propio riesgo.</i>
"""
    return message.strip()


def process_signal(candidate: Dict, validation: Dict) -> bool:
    """Procesa una señal validada: filtros finales, diario y envío a Telegram."""
    coin = candidate['coin']
    signal_id = None
    try:
        plan = build_trade_plan(candidate, validation)
        if plan is None:
            logger.info(f"{coin}: sin plan válido (sin objetivo o R:R < {config.MIN_RR:g})")
            return False

        funding = utils.fetch_funding_percent(candidate['symbol'])
        if funding is not None and funding <= -config.MAX_NEG_FUNDING_PERCENT:
            logger.info(f"{coin}: funding {funding:+.4f}% (riesgo de squeeze), descartada")
            return False

        pos = utils.calculate_position_size(candidate['price'], plan['stop'], candidate.get('volume_24h'))
        if pos['size'] <= 0:
            logger.info(f"{coin}: tamaño 0, descartada")
            return False

        cost_pct = utils.estimate_cost_pct(candidate.get('volume_24h'))
        signal_id = journal.record_signal(candidate, validation, plan, cost_pct)
        btc = utils.fetch_btc_context() if config.BTC_CONTEXT else None
        message = build_signal_message(signal_id, candidate, validation, plan, pos, cost_pct, funding, btc)

        if utils.send_telegram_message(message):
            logger.info(f"✅ Señal #{signal_id} de {coin} enviada a Telegram")
            return True
        logger.error(f"❌ Error enviando señal de {coin}")
        journal.discard_signal(signal_id)
        return False
    except Exception as e:
        logger.error(f"Error procesando señal de {coin}: {e}", exc_info=True)
        if signal_id is not None:
            journal.discard_signal(signal_id)
        return False


def send_startup_message():
    """Mensaje de inicio al arrancar el bot."""
    try:
        missing = utils.missing_symbols(config.WATCHLIST)
    except Exception as e:
        logger.warning(f"No se pudo comprobar la watchlist: {e}")
        missing = []
    universe = "solo watchlist"
    if config.SCAN_ALL_MARKETS:
        try:
            universe = f"todas las cripto de BingX ({len(utils.list_all_coins())} monedas)"
        except Exception as e:
            logger.warning(f"No se pudo contar las monedas: {e}")
            universe = "todas las cripto de BingX"
    missing_line = f"\n  ⚠️ Sin perpetuo en BingX: {', '.join(missing)}" if missing else ""
    msg = f"""
🤖 <b>Comité de Bots Sosnoff — ONLINE</b>

✅ Bot 1 (Scanner) · ✅ Bot 2 (Validator) · ✅ Bot 3 (Signal) · ✅ Diario

📋 <b>Configuración:</b>
  • Versión: {config.CODE_VERSION}
  • Universo: {universe}{missing_line}
  • Pump ≥ {config.PUMP_THRESHOLD_PERCENT}% · RSI ≥ {config.RSI_OVERBOUGHT} · Vol ≥ ${config.MIN_VOLUME_24H_USDT:,.0f}
  • Votos: {config.MIN_VOTES_REQUIRED}/5 · Breakdown obligatorio: {'sí' if config.REQUIRE_BREAKDOWN else 'no'}
  • R:R mínimo: {config.MIN_RR:g} · Máx. abiertas: {config.MAX_OPEN_SIGNALS} · Límite diario: -{config.DAILY_MAX_LOSS_R:g}R
  • Capital: ${config.TOTAL_CAPITAL_USDT:,.2f} · Riesgo/trade: {config.RISK_PER_TRADE_PERCENT}%
  • Intervalo escaneo: {config.SCAN_INTERVAL_SECONDS}s

{journal.stats_message()}

🔍 Esperando pumps extremos...
"""
    utils.send_telegram_message(msg.strip())

"""
BOT 2: VALIDATOR
Confirma agotamiento del pump con order flow:
- Divergencia de volumen
- Mecha superior larga
- Sobreextensión vs VWAP (z-score)
- Open Interest (solo informativo por ahora)
"""
import logging
from typing import Dict
import config
import utils

logger = logging.getLogger(__name__)


def _build_result(coin: str, is_valid: bool, reason: str) -> Dict:
    """Resultado mínimo cuando no se puede validar (p. ej. error obteniendo datos)."""
    return {
        'coin': coin,
        'is_valid': is_valid,
        'votes': {},
        'affirmative_count': 0,
        'reasons': [reason],
        'current_price': None,
        'vwap': None,
        'z_score': 0,
    }


def validate_candidate(candidate: Dict) -> Dict:
    """
    Valida si el candidato muestra señales de agotamiento.
    Retorna dict con votos individuales y veredicto final.
    """
    coin = candidate['coin']
    symbol = candidate['symbol']

    logger.info(f"Validando {coin}...")

    df = utils.fetch_ohlcv(symbol, config.CANDLE_TIMEFRAME, 25)
    if df is not None:
        df = df.iloc[:-1].tail(20)      # solo velas CERRADAS: la actual aún no tiene todo su volumen
    if df is None or len(df) < 10:
        return _build_result(coin, False, "Error obteniendo datos")

    votes = {}
    reasons = []

    # ─────────────────────────────────────────────────
    # VOTO 1: Divergencia de volumen
    # ─────────────────────────────────────────────────
    has_vol_div = utils.detect_volume_divergence(df, config.VOLUME_DIVERGENCE_LOOKBACK)
    votes['volume_divergence'] = has_vol_div
    if has_vol_div:
        reasons.append("📉 Divergencia bajista de volumen")

    # ─────────────────────────────────────────────────
    # VOTO 2: Mecha superior larga
    # ─────────────────────────────────────────────────
    has_long_wick = utils.detect_long_upper_wick(df, config.MIN_WICK_RATIO)
    votes['long_upper_wick'] = has_long_wick
    if has_long_wick:
        reasons.append("🕯️ Mecha superior larga (rechazo)")

    # ─────────────────────────────────────────────────
    # VOTO 3: Precio lejos de VWAP (sobreextensión)
    # ─────────────────────────────────────────────────
    vwap = (df['volume'] * (df['high'] + df['low'] + df['close']) / 3).cumsum() / df['volume'].cumsum()
    current_price = df['close'].iloc[-1]
    vwap_now = vwap.iloc[-1]
    z_score = (current_price - vwap_now) / df['close'].std() if df['close'].std() > 0 else 0
    is_overextended = z_score > 2.0
    votes['overextended'] = is_overextended
    if is_overextended:
        reasons.append(f"📊 Z-Score {z_score:.2f} (sobreextensión)")

    # ─────────────────────────────────────────────────
    # VOTO 4: Caída de Open Interest (opcional)
    # ─────────────────────────────────────────────────
    oi_data = utils.fetch_open_interest(symbol)
    if oi_data and 'openInterestAmount' in oi_data:
        votes['oi_available'] = True
        reasons.append(f"💼 OI disponible para monitoreo")
    else:
        votes['oi_available'] = False

    # ─────────────────────────────────────────────────
    # VEREDICTO FINAL
    # ─────────────────────────────────────────────────
    affirmative_votes = sum([has_vol_div, has_long_wick, is_overextended])
    is_valid = affirmative_votes >= config.MIN_VOTES_REQUIRED

    return {
        'coin': coin,
        'is_valid': is_valid,
        'votes': votes,
        'affirmative_count': affirmative_votes,
        'reasons': reasons,
        'current_price': current_price,
        'vwap': round(vwap_now, 8),
        'z_score': round(z_score, 2),
    }


def vote(candidate: Dict) -> bool:
    """El Bot 2 vota SÍ solo si hay al menos MIN_VOTES_REQUIRED señales."""
    result = validate_candidate(candidate)
    return result['is_valid']

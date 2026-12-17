"""
BOT 2: VALIDATOR
Confirma agotamiento del pump usando SOLO velas cerradas. 5 votos:
- Caída de volumen tras el clímax
- Mecha superior larga cerca del máximo
- Sobreextensión vs VWAP medida en ATR
- Ruptura del mínimo de la vela anterior (OBLIGATORIA por defecto: confirma el giro)
- Caída del Open Interest desde su pico (cierre de longs; solo en vivo, tras acumular snapshots)
"""
import logging
from typing import Dict, Optional

import pandas as pd

import config
import journal
import utils

logger = logging.getLogger(__name__)


def _is_rejection(candle: pd.Series, peak: float) -> bool:
    """Mecha superior larga, relevante respecto al rango, y cerca del máximo."""
    rng = candle['high'] - candle['low']
    body = abs(candle['close'] - candle['open'])
    wick = candle['high'] - max(candle['close'], candle['open'])
    return bool(rng > 0 and wick >= config.MIN_WICK_RATIO * body
                and wick >= 0.4 * rng and candle['high'] >= peak * 0.97)


def evaluate(df: pd.DataFrame, price: float, peak: float,
             oi_drop_pct: Optional[float] = None) -> Dict:
    """
    Votos sobre velas CERRADAS. Función pura: la usan el bot y el backtest.
    oi_drop_pct=None (backtest o sin historia de OI) → ese voto no suma.
    """
    if len(df) < 20:
        return {'is_valid': False, 'votes': {}, 'affirmative_count': 0, 'total_votes': 5,
                'reasons': ["Faltan velas"], 'vwap': None, 'atr': None}

    last, prev = df.iloc[-1], df.iloc[-2]
    atr = float(utils.calculate_atr(df).iloc[-1])
    recent = df.tail(20)
    typical = (recent['high'] + recent['low'] + recent['close']) / 3
    vwap = float((typical * recent['volume']).sum() / recent['volume'].sum())

    votes = {
        'volume_fade': bool(last['volume'] < df['volume'].tail(12).max() * config.VOLUME_FADE_RATIO),
        'long_upper_wick': _is_rejection(last, peak) or _is_rejection(prev, peak),
        'overextended': bool(atr > 0 and (price - vwap) / atr >= config.MIN_ATR_EXTENSION),
        'breakdown': bool(last['close'] < prev['low']),
        'oi_drop': bool(oi_drop_pct is not None and oi_drop_pct >= config.OI_DROP_THRESHOLD_PERCENT),
    }
    labels = {
        'volume_fade': "📉 El volumen se desinfla tras el clímax",
        'long_upper_wick': "🕯️ Mecha superior larga (rechazo)",
        'overextended': f"📊 Precio {(price - vwap) / atr if atr else 0:.1f} ATR sobre el VWAP",
        'breakdown': "🔻 Cierra bajo el mínimo de la vela anterior",
        'oi_drop': f"🧯 Open Interest -{oi_drop_pct or 0:.0f}% desde su pico (longs cerrando)",
    }
    count = sum(votes.values())
    red = bool(last['close'] < last['open'])
    valid = (count >= config.MIN_VOTES_REQUIRED
             and (red or not config.REQUIRE_RED_CANDLE)
             and (votes['breakdown'] or not config.REQUIRE_BREAKDOWN))
    return {
        'is_valid': valid,
        'votes': votes,
        'affirmative_count': count,
        'total_votes': len(votes),
        # Sin "<" en los textos: el mensaje de Telegram va en HTML
        'reasons': [labels[k] for k, v in votes.items() if v],
        'vwap': vwap,
        'atr': atr,
    }


def validate_candidate(candidate: Dict) -> Dict:
    """Valida si el candidato muestra señales de agotamiento."""
    logger.info(f"Validando {candidate['coin']}...")
    closed = utils.drop_open_candle(candidate['df'], config.CANDLE_TIMEFRAME)

    oi_drop = None
    if config.USE_OI:
        try:
            oi = utils.fetch_open_interest_value(candidate['symbol'])
            if oi:
                journal.save_oi(candidate['coin'], oi)
                oi_drop = journal.oi_drop_percent(candidate['coin'], oi)
        except Exception as e:
            logger.warning(f"OI no disponible para {candidate['coin']}: {e}")

    return {'coin': candidate['coin'],
            **evaluate(closed, candidate['price'], candidate['high_24h'], oi_drop)}

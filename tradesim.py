"""
Simulador de un short con gestión de la posición. Función pura: lo comparten el
backtest y el seguimiento en vivo del diario, así que miden exactamente lo mismo.

Gestión:
  - Stop duro en `stop`.
  - En T1 se cierra `partial` de la posición y el stop pasa a breakeven (entrada).
  - El resto va a T2 (si existe) o sale por tiempo al cierre de la última vela.
Convención conservadora: si una vela toca stop y objetivo, cuenta el stop; tras T1
la vela siguiente es la primera que puede tocar T2.
Resultado en R (1R = distancia entrada→stop), ya descontados los costes.
"""
from typing import Dict, Optional, Sequence

import config


def simulate_short(entry: float, stop: float, targets: Sequence[float],
                   highs: Sequence[float], lows: Sequence[float], closes: Sequence[float],
                   cost_pct: float, complete: bool = True,
                   partial: Optional[float] = None) -> Dict:
    """
    targets: precios objetivo ordenados del más cercano al más lejano (1 o 2).
    complete: True si la ventana de tenencia ya terminó (fuerza la salida por tiempo).
    Devuelve {'closed': bool, 'r': float, 'outcome': str}.
    Si no está cerrada, 'r' es el resultado a mercado con la última vela.
    """
    partial = config.PARTIAL_CLOSE_FRACTION if partial is None else partial
    risk = stop - entry
    if risk <= 0 or entry <= 0 or not targets:
        return {'closed': True, 'r': 0.0, 'outcome': 'invalid'}

    t1 = targets[0]
    t2 = targets[1] if len(targets) > 1 else None
    cost_r = cost_pct / 100 * entry / risk

    realized, remaining, cur_stop, hit_t1 = 0.0, 1.0, stop, False

    for high, low in zip(highs, lows):
        if high >= cur_stop:
            realized += remaining * (entry - cur_stop) / risk
            return {'closed': True, 'r': realized - cost_r, 'outcome': 'be' if hit_t1 else 'stop'}
        if hit_t1:
            if t2 is not None and low <= t2:
                realized += remaining * (entry - t2) / risk
                return {'closed': True, 'r': realized - cost_r, 'outcome': 'tp_full'}
        elif low <= t1:
            realized += partial * (entry - t1) / risk
            remaining -= partial
            cur_stop = entry
            hit_t1 = True

    last = closes[-1] if len(closes) else entry
    mtm = realized + remaining * (entry - last) / risk
    if complete:
        return {'closed': True, 'r': mtm - cost_r, 'outcome': 'time_after_t1' if hit_t1 else 'time'}
    return {'closed': False, 'r': mtm - cost_r, 'outcome': 'open_after_t1' if hit_t1 else 'open'}

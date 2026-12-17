"""
DIARIO (SQLite): registra cada señal, sigue su resultado con velas de 5m usando la misma
gestión que el backtest (tradesim), guarda snapshots de Open Interest, aplica los frenos
de riesgo (señales abiertas, pérdida diaria) y calcula estadísticas reales.

Es la única forma honesta de saber si el bot es rentable: forward test con datos propios.
"""
import json
import logging
import os
import sqlite3
import time
from contextlib import contextmanager
from typing import Dict, List, Optional, Tuple

import pandas as pd

import config
import tradesim
import utils

logger = logging.getLogger(__name__)

TRACK_TF = "5m"
TRACK_SECONDS = 300


@contextmanager
def _db():
    folder = os.path.dirname(config.DB_PATH)
    if folder:
        os.makedirs(folder, exist_ok=True)
    conn = sqlite3.connect(config.DB_PATH, timeout=15)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


def init() -> None:
    with _db() as c:
        c.executescript("""
            CREATE TABLE IF NOT EXISTS signals (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                ts REAL NOT NULL,
                coin TEXT NOT NULL,
                symbol TEXT NOT NULL,
                entry REAL NOT NULL,
                stop REAL NOT NULL,
                t1 REAL NOT NULL,
                t2 REAL,
                rr REAL,
                votes TEXT,
                vol24 REAL,
                cost_pct REAL,
                status TEXT NOT NULL DEFAULT 'open',
                closed_ts REAL,
                r REAL,
                outcome TEXT
            );
            CREATE INDEX IF NOT EXISTS idx_signals_coin ON signals(coin, ts);
            CREATE INDEX IF NOT EXISTS idx_signals_status ON signals(status);
            CREATE TABLE IF NOT EXISTS oi (
                coin TEXT NOT NULL,
                ts REAL NOT NULL,
                value REAL NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_oi_coin ON oi(coin, ts);
        """)


# ─────────────────────────────────────────────────
# Señales
# ─────────────────────────────────────────────────
def record_signal(candidate: Dict, validation: Dict, plan: Dict, cost_pct: float) -> int:
    targets = [v for _, v in plan['targets']]
    with _db() as c:
        cur = c.execute(
            "INSERT INTO signals (ts, coin, symbol, entry, stop, t1, t2, rr, votes, vol24, cost_pct) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            (time.time(), candidate['coin'], candidate['symbol'], candidate['price'], plan['stop'],
             targets[0], targets[1] if len(targets) > 1 else None, plan.get('rr'),
             json.dumps(validation.get('votes', {})), candidate.get('volume_24h'), cost_pct))
        return int(cur.lastrowid)


def discard_signal(signal_id: int) -> None:
    """Borra una señal que no llegó a enviarse."""
    with _db() as c:
        c.execute("DELETE FROM signals WHERE id=?", (signal_id,))


def last_signal_ts(coin: str) -> Optional[float]:
    with _db() as c:
        row = c.execute("SELECT MAX(ts) AS t FROM signals WHERE coin=?", (coin,)).fetchone()
    return row['t'] if row and row['t'] is not None else None


def open_signals() -> List[sqlite3.Row]:
    with _db() as c:
        return c.execute("SELECT * FROM signals WHERE status='open' ORDER BY ts").fetchall()


def close_signal(signal_id: int, r: float, outcome: str) -> None:
    with _db() as c:
        c.execute("UPDATE signals SET status='closed', closed_ts=?, r=?, outcome=? WHERE id=?",
                  (time.time(), r, outcome, signal_id))


# ─────────────────────────────────────────────────
# Frenos de riesgo
# ─────────────────────────────────────────────────
def risk_gate() -> Tuple[bool, str]:
    """(puede_emitir, motivo). Limita riesgo correlacionado y rachas malas."""
    with _db() as c:
        open_n = c.execute("SELECT COUNT(*) AS n FROM signals WHERE status='open'").fetchone()['n']
        day_start = time.time() - (time.time() % 86400)
        day_r = c.execute("SELECT COALESCE(SUM(r), 0) AS s FROM signals "
                          "WHERE status='closed' AND closed_ts >= ?", (day_start,)).fetchone()['s']
    if open_n >= config.MAX_OPEN_SIGNALS:
        return False, f"{open_n} señales abiertas (máx {config.MAX_OPEN_SIGNALS})"
    if day_r <= -config.DAILY_MAX_LOSS_R:
        return False, f"pérdida diaria {day_r:+.1f}R (límite -{config.DAILY_MAX_LOSS_R:g}R)"
    return True, ""


# ─────────────────────────────────────────────────
# Open Interest
# ─────────────────────────────────────────────────
def save_oi(coin: str, value: float) -> None:
    now = time.time()
    with _db() as c:
        c.execute("INSERT INTO oi (coin, ts, value) VALUES (?,?,?)", (coin, now, value))
        c.execute("DELETE FROM oi WHERE ts < ?", (now - 48 * 3600,))


def oi_drop_percent(coin: str, current: float, hours: float = 12) -> Optional[float]:
    """Caída (%) del OI actual frente a su pico de las últimas `hours`. None si no hay historia."""
    since = time.time() - hours * 3600
    with _db() as c:
        row = c.execute("SELECT MAX(value) AS peak, COUNT(*) AS n FROM oi WHERE coin=? AND ts>=?",
                        (coin, since)).fetchone()
    if not row or not row['n'] or row['n'] < 2 or not row['peak']:
        return None
    return max(0.0, (row['peak'] - current) / row['peak'] * 100)


# ─────────────────────────────────────────────────
# Seguimiento de resultados (forward test)
# ─────────────────────────────────────────────────
def _epoch_seconds(ts: pd.Series) -> pd.Series:
    return (ts - pd.Timestamp('1970-01-01')) // pd.Timedelta(seconds=1)


def _outcome_message(s: sqlite3.Row, r: float, outcome: str) -> str:
    labels = {'stop': "🛑 Stop", 'be': "⚖️ Breakeven tras T1", 'tp_full': "🎯 Objetivos completos",
              'time': "⏱️ Salida por tiempo", 'time_after_t1': "⏱️ Salida por tiempo (T1 cobrado)"}
    icon = "✅" if r > 0 else "❌"
    return (f"{icon} <b>Señal #{s['id']} cerrada — #{s['coin']}/USDT</b>\n"
            f"  • Resultado: <b>{r:+.2f}R</b> ({labels.get(outcome, outcome)})\n"
            f"  • Entrada <code>${s['entry']:.8f}</code> · Stop <code>${s['stop']:.8f}</code>")


def update_open_signals() -> int:
    """Resuelve las señales abiertas con velas de 5m cerradas. Devuelve cuántas cerró."""
    closed = 0
    limit = min(1000, config.HOLD_HOURS * 12 + 24)
    for s in open_signals():
        try:
            cutoff = s['ts'] + config.HOLD_HOURS * 3600
            df = utils.fetch_ohlcv(s['symbol'], TRACK_TF, limit)
            if df is None or df.empty:
                continue
            df = utils.drop_open_candle(df, TRACK_TF)
            t = _epoch_seconds(df['timestamp'])
            df = df[(t > s['ts']) & (t <= cutoff - TRACK_SECONDS)]
            complete = time.time() >= cutoff + TRACK_SECONDS
            if df.empty:
                continue
            targets = [s['t1']] + ([s['t2']] if s['t2'] else [])
            res = tradesim.simulate_short(s['entry'], s['stop'], targets, df['high'].values,
                                          df['low'].values, df['close'].values,
                                          s['cost_pct'] or 0.0, complete=complete)
            if res['closed']:
                close_signal(s['id'], res['r'], res['outcome'])
                utils.send_telegram_message(_outcome_message(s, res['r'], res['outcome']))
                closed += 1
                logger.info(f"Señal #{s['id']} {s['coin']} cerrada: {res['r']:+.2f}R ({res['outcome']})")
        except Exception as e:
            logger.error(f"Error siguiendo señal #{s['id']}: {e}", exc_info=True)
    return closed


# ─────────────────────────────────────────────────
# Estadísticas
# ─────────────────────────────────────────────────
def stats(days: int) -> Dict:
    since = time.time() - days * 86400
    with _db() as c:
        rows = c.execute("SELECT r FROM signals WHERE status='closed' AND closed_ts >= ? "
                         "ORDER BY closed_ts", (since,)).fetchall()
        n_open = c.execute("SELECT COUNT(*) AS n FROM signals WHERE status='open'").fetchone()['n']
    rs = [row['r'] for row in rows]
    out = {'n': len(rs), 'open': n_open}
    if not rs:
        return out
    wins, losses = sum(r for r in rs if r > 0), -sum(r for r in rs if r < 0)
    cum = peak = dd = 0.0
    for r in rs:
        cum += r
        peak = max(peak, cum)
        dd = max(dd, peak - cum)
    out.update({'win_rate': sum(r > 0 for r in rs) / len(rs), 'avg_r': sum(rs) / len(rs),
                'total_r': sum(rs), 'profit_factor': (wins / losses) if losses else float('inf'),
                'max_dd_r': dd, 'worst_r': min(rs)})
    return out


def stats_message(days: Optional[int] = None) -> str:
    days = days or config.STATS_DAYS
    s = stats(days)
    if not s['n']:
        return f"📈 <b>Diario ({days}d)</b>\n  • Sin señales cerradas todavía · abiertas: {s['open']}"
    pf = "∞" if s['profit_factor'] == float('inf') else f"{s['profit_factor']:.2f}"
    return (f"📈 <b>Diario ({days}d)</b>\n"
            f"  • Señales cerradas: <b>{s['n']}</b> · abiertas: {s['open']}\n"
            f"  • Ganadoras: {s['win_rate']:.0%} · R medio: <b>{s['avg_r']:+.2f}</b> · R total: <b>{s['total_r']:+.1f}</b>\n"
            f"  • Profit factor: {pf} · Drawdown máx: {s['max_dd_r']:.1f}R · Peor: {s['worst_r']:+.1f}R\n"
            f"  <i>Con menos de 40 señales cerradas no hay significancia estadística.</i>")

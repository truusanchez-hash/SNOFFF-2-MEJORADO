# 🤖 Comité de Bots Sosnoff para BingX

Sistema automatizado de detección de agotamiento de pumps en criptomonedas de BingX, basado en la filosofía de Tom Sosnoff (Tastytrade): **la volatilidad siempre revierte a la media**.

## 🎯 Filosofía
- Los precios son aleatorios. NO los predigas.
- La volatilidad SÍ revierte a la media.
- Protección = tamaño pequeño (1-2% del capital), NO stops.
- Operamos el "fade" del pump cuando el order flow muestra agotamiento.

## 🏗️ Arquitectura (3 Bots)
1. **bot_scanner.py**: Detecta pumps extremos (>20% en 24h) con RSI>75.
2. **bot_validator.py**: Confirma con divergencias de volumen, wicks largos y sobreextensión vs VWAP. El Open Interest se consulta, pero todavía no vota.
3. **bot_signal.py**: Agrega votos, calcula tamaño de posición, envía alerta a Telegram.

```
┌─────────────────┐     ┌──────────────────┐     ┌─────────────────┐
│  BOT 1: SCANNER │────▶│  BOT 2: VALIDATOR│────▶│  BOT 3: SIGNAL  │
│  (Detecta Pump) │     │  (Order Flow)    │     │  (Telegram +    │
│                 │     │                  │     │   Position Size)│
└─────────────────┘     └──────────────────┘     └─────────────────┘
        │                        │                        │
        └────────────────────────┴────────────────────────┘
                                  │
                                  ▼
                  [Solo si el Bot 2 reúne ≥ 2 de 3 votos]
                                  │
                                  ▼
                     📱 SEÑAL TELEGRAM DETALLADA
```

`main.py` los ejecuta en secuencia cada 5 minutos (`SCAN_INTERVAL_SECONDS`) y no repite la señal de una misma moneda durante `SIGNAL_COOLDOWN_HOURS` (6 h por defecto).

> El proyecto **solo envía alertas**: no coloca órdenes en BingX.

## Todas las monedas
`WATCHLIST=ALL` (por defecto) revisa cada 5 minutos todos los perpetuos USDT (sin TradFi).
El validador usa solo velas cerradas. `MAX_SIGNALS_PER_CYCLE` limita los avisos.
Con un Volume en Railway, el cooldown sobrevive a los redeploys.

## 🚀 Despliegue en Railway

### 1. Clona el repositorio
```bash
git clone https://github.com/TU_USUARIO/sosnoff-bots-bingx.git
cd sosnoff-bots-bingx
```

### 2. Prueba local (opcional)
```bash
cp .env.example .env
# edita .env con tus claves
pip install -r requirements.txt
python main.py
```
Usa Python 3.11 (ver `.python-version`).

### 3. Despliega en Railway
1. [railway.app](https://railway.app) → **New Project** → **Deploy from GitHub repo** → elige el repositorio.
2. En el servicio: **Variables** → **Raw Editor** → pega y completa:
   ```
   BINGX_API_KEY=tu_api_key_aqui
   BINGX_API_SECRET=tu_api_secret_aqui
   TELEGRAM_BOT_TOKEN=123456789:ABCdefGHIjklMNOpqrsTUVwxyz
   TELEGRAM_CHAT_ID=tu_chat_id_aqui
   TOTAL_CAPITAL_USDT=1000
   RISK_PER_TRADE_PERCENT=2.0
   MAX_LEVERAGE=3
   PUMP_THRESHOLD_PERCENT=20.0
   RSI_OVERBOUGHT=75
   MIN_VOLUME_24H_USDT=100000
   SIGNAL_COOLDOWN_HOURS=6
   WATCHLIST=ALL
   ```
3. Railway arranca `python main.py` como worker (`railway.json`; el `Procfile` queda de respaldo).
4. En **Deployments → Logs** debe aparecer `🚀 Iniciando Comité de Bots Sosnoff para BingX` y te llegará el mensaje **ONLINE** a Telegram.

## 🧠 Cómo decide cada bot

**Bot 1 — Scanner** (cada moneda de la watchlist, perpetuo `MONEDA/USDT:USDT`, velas 1h):
- Subida de las últimas 24 velas ≥ `PUMP_THRESHOLD_PERCENT`
- RSI(14) ≥ `RSI_OVERBOUGHT`
- Volumen 24h ≥ `MIN_VOLUME_24H_USDT` (aprox. en USDT)

**Bot 2 — Validator** (pasa con `MIN_VOTES_REQUIRED` = 2 de 3 votos):
1. Divergencia bajista de volumen: el precio sube pero el volumen cae por debajo del 80% de su media de 20 velas
2. Mecha superior ≥ 1.5× el cuerpo de la vela
3. Precio a más de 2 desviaciones del VWAP (20 velas)

**Bot 3 — Signal** arma el short sugerido:
- Stop de referencia: máximo 24h + 2%
- Target 1: VWAP · Target 2: retroceso del 50% del pump
- Tamaño: arriesga `RISK_PER_TRADE_PERCENT` del capital hasta ese stop, limitado por `MAX_LEVERAGE`

## ⚙️ Parámetros

| Variable | Por defecto | Qué hace |
|---|---|---|
| `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID` | — | Destino de las alertas (@BotFather / @userinfobot) |
| `BINGX_API_KEY`, `BINGX_API_SECRET` | — | Credenciales de BingX |
| `TOTAL_CAPITAL_USDT` | `1000` | Capital de referencia para el tamaño de posición |
| `RISK_PER_TRADE_PERCENT` | `2.0` | % del capital que se arriesga hasta el stop de referencia |
| `MAX_LEVERAGE` | `3` | Tope de apalancamiento del tamaño sugerido |
| `PUMP_THRESHOLD_PERCENT` | `20.0` | Subida mínima en 24h |
| `RSI_OVERBOUGHT` | `75` | RSI(14) mínimo |
| `MIN_VOLUME_24H_USDT` | `100000` | Volumen mínimo en 24h |
| `SIGNAL_COOLDOWN_HOURS` | `6` | Horas mínimas entre señales de la misma moneda |
| `WATCHLIST` | `BROKU,FRAX,GATO,POWER,MONTRA,FLOAT,ZESTU` | Monedas a vigilar (sin `/USDT`) |

Ajustes avanzados en `config.py`: temporalidad (`1h`), velas de lookback (48), `SCAN_INTERVAL_SECONDS` (300), `MIN_WICK_RATIO` (1.5), `VOLUME_DIVERGENCE_LOOKBACK` (5) y `MIN_VOTES_REQUIRED` (2).

## 📁 Estructura

```
sosnoff-bots-bingx/
├── README.md
├── .env.example
├── .gitignore
├── .python-version
├── requirements.txt
├── Procfile
├── railway.json
├── config.py
├── utils.py
├── bot_scanner.py
├── bot_validator.py
├── bot_signal.py
└── main.py
```

## ⚠️ Aviso

Shortear pumps extremos puede generar pérdidas mayores que el riesgo calculado si el precio sigue subiendo (squeeze) y no usas stop. Este proyecto no es consejo financiero: opera bajo tu propio riesgo.

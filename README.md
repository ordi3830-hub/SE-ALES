# 🤖 BingX Señales Bot

Bot en Python que analiza **todos los futuros perpetuos USDT de BingX** y envía
señales a **Telegram** para abrir trades **manualmente con órdenes límite**.
Pensado para **GitHub + Railway** (24/7).

## 🔒 Reglas del proyecto (no negociables)

- **Solo señales**: nunca abre ni cierra órdenes. **No usa claves API de BingX**
  (solo endpoints públicos de mercado).
- **Sin datos inventados**: todo lo que se muestra aquí es salida real de
  sondeos y pruebas ejecutadas.
- **Rate limits respetados**: limitador de tokens en el cliente + backoff ante
  429/5xx.
- **Solo velas cerradas**: la vela en formación se descarta siempre.

## 📡 Límites reales de BingX (verificados por sondeo, dic. 2026)

| Hecho | Valor |
|---|---|
| Máx. velas por petición `klines` | **1440** (error 109400 al exceder) |
| Rate limit público | **~300 peticiones / ventana de 10 s** por IP (cabeceras `X-RateLimit-*`) |
| Ráfaga de prueba | 30 peticiones seguidas → todas 200, sin 429 |
| Comisiones (contratos) | taker 0.05% / maker 0.02% (`takerFeeRate`) |
| Funding actual | `/openApi/swap/v2/quote/fundingRate` ✔ funciona |
| Historial de funding | **No se encontró endpoint público** (se intenta automáticamente; si no existe se reporta, no se inventa) |
| Universo | ~1320 contratos perpetuos, ~939 tickers con volumen |

## 🗺️ Fases del proyecto

| Fase | Estado | Contenido |
|---|---|---|
| **1. Datos** | ✅ | Cliente con rate limiter, universo líquido (volumen/spread configurables), descarga paginada ≥12 meses a Parquet, indicadores, tests |
| **2. Backtest** | ✅ | Velas reales, comisiones taker reales (0.05%) + slippage + funding, entrada en apertura de la vela siguiente, stop y objetivo en la misma vela = STOP, ajuste 70% / validación 30%, métricas (ops, % aciertos, PF, media R, caída máx). Si ninguna estrategia gana en el 30% final tras costes → se reporta y el bot NO envía señales de ella |
| **3. Señales** | ✅ | Señales a Telegram (par, lado, entrada, stop, TP1, TP2, motivo, hora, tamaño con riesgo 1% y máx. 2x), sin repetidas (UNIQUE SQLite), máximo diario, SQLite en volumen Railway, resumen semanal |
| **4. Despliegue** | ✅ | `Procfile` + `railway.json` (worker 24/7 con reinicio automático) y pasos GitHub/Railway abajo |

## 🚀 Cómo se usa (orden real)

```bash
pip install -r requirements.txt

# 1) DATOS: universo y velas (≥12 meses cuando existen)
python descargar_datos.py universo --top 20
python descargar_datos.py velas --symbol BTC-USDT --intervalos 1h,4h,5m --meses 12

# 2) BACKTEST: informe con costes y validación 70/30
python backtest.py --symbol BTC-USDT --meses 12
#    -> muestra ops, % aciertos, PF, media R, caída máx en ajuste y validación
#    -> guarda datos/informe_backtest.json
#    -> si NINGUNA estrategia gana en el 30% final: te lo dice y el bot no la envía

# 3) SEÑALES 24/7 (necesita TELEGRAM_BOT_TOKEN y TELEGRAM_CHAT_ID)
python main.py

# Tests
python -m unittest discover -p "test_*.py" -v
```

## 🚂 Despliegue GitHub + Railway (24/7)

1. **GitHub**: crea un repositorio (privado) y sube estos archivos. El `.gitignore`
   excluye `.env` y `datos/` (no se suben claves ni velas).
   ```bash
   git init
   git add .
   git commit -m "Bot de señales BingX"
   git remote add origin https://github.com/TU_USUARIO/TU_REPO.git
   git push -u origin main
   ```
2. **Railway**: [railway.app](https://railway.app) → *New Project* →
   *Deploy from GitHub repo* → elige el repositorio.
3. **Variables** del servicio (pestaña Variables):
   - `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID`
   - `CAPITAL_USDT`, `RIESGO_PCT`, `APALANCAMIENTO_MAX`, `MAX_SENALES_DIA`,
     `TOP_N_SENALES`, `SCAN_INTERVAL`, `MIN_QUOTE_VOLUME`, `MAX_SPREAD_PCT`,
     `UNIVERSO_MODO` (`liquido` o `todos`)
4. **Volumen** (para que SQLite sobreviva a los redepliegues): en el servicio,
   *Settings → Volumes → New Volume*, móntalo en `/data` y pon
   `DB_PATH=/data/senales.db` y `DATA_DIR=/data`.
5. Railway ejecuta `python main.py` (Procfile/railway.json) con reinicio
   automático (`ALWAYS`). Al arrancar recibirás "🤖 Bot de señales iniciado".
6. **Importante**: el informe de backtest debe existir en el volumen. O bien
   ejecuta el backtest localmente y sube `datos/informe_backtest.json` al
   volumen, o añade un *job* periódico en Railway con
   `startCommand: python backtest.py --symbol BTC-USDT --meses 12`.
   Sin informe validado, el bot avisa por Telegram y no envía señales.

## 📈 Estrategias a comparar (fase 2)

1. **Tendencia 1h/4h**: ruptura de máximos/mínimos de N velas, filtro EMA 200,
   stop por ATR, mitad en TP1 (1R) y resto en TP2 (2R).
2. **Tus estrategias** (portadas de `bingx-telegram-bot/strategy.py`, en su
   temporalidad original 5m): Failed Breakout del nivel diario y Trampa de
   Liquidez.
3. Pocos parámetros para no sobreajustar.

## 🚀 Fase 1 en uso

```bash
pip install -r requirements.txt

# Ver el universo líquido (top 20 por volumen)
python descargar_datos.py universo --top 20

# Descargar 12 meses de velas cerradas
python descargar_datos.py velas --symbol BTC-USDT,ETH-USDT --intervalos 1h,4h --meses 12
python descargar_datos.py velas --top 10 --intervalos 1h --meses 12   # los 10 más líquidos

# Funding actual + intento de historial (resultado real)
python descargar_datos.py funding --symbol BTC-USDT

# Qué hay descargado
python descargar_datos.py estado

# Tests
python -m unittest discover -p "test_*.py" -v
```

Las velas se guardan en `datos/parquet/SIMBOLO_INTERVALO.parquet`
(carpeta excluida de Git por `.gitignore`).

## ⚙️ Configuración (`.env`)

Copia `.env.example` a `.env`. Parámetros principales:

| Variable | Default | Descripción |
|---|---|---|
| `MIN_QUOTE_VOLUME` | `5000000` | Volumen 24h mínimo (USDT) |
| `MAX_SPREAD_PCT` | `0.10` | Spread bid/ask máximo (%) |
| `TOP_N` | `0` | 0 = todos los aprobados; N = solo los N más líquidos |
| `RATE_POR_SEGUNDO` | `15` | Tasa del limitador (margen bajo el límite real) |
| `MESES_DESCARGA` | `12` | Historial por defecto |

## 🧪 Tests

```bash
python -m unittest discover -p "test_*.py" -v
```

Cubren: rate limiter (reloj inyectado, sin esperas reales), filtros de
universo, normalización/deduplicación/vela-en-formación/Parquet, valores
conocidos de indicadores y ranking de señales (score_setup).

## 🏆 TOP del ciclo (TOP_SENALES_CICLO)

Cada barrido ya **no envía señal por señal**: primero recolecta TODAS las
candidatas del ciclo, las puntúa con `estrategias.score_setup()` (score
0–100) y **solo envía las N mejores** (default `TOP_SENALES_CICLO=3`;
`0` = enviar todas).

| Componente | Puntos | Qué mide |
|---|---|---|
| Volumen | 30 | Volumen de la vela señal vs SMA20 (tope 2×) |
| Tendencia | 30 | Cierre a favor de EMA200 (15) + fuerza ADX (15, tope 40) |
| Cierre de vela | 20 | Convicción: dónde cierra dentro del rango (tope a favor) |
| Momentum RSI | 20 | RSI14 a favor, con castigo en sobrecompra/sobreventa extremo |

- El mensaje de Telegram incluye medalla (🥇🥈🥉), posición TOP y el score.
- Las candidatas que **no** entraron al top NO se guardan en SQLite: se
  re-evalúan en el siguiente barrido (no se pierden).
- El tope diario (`MAX_SENALES_DIA`) se aplica después del ranking.

## 🧮 Reparación: informe de backtest automático (Railway)

**Problema**: en Railway el disco es efímero, así que `datos/informe_backtest.json`
desaparece en cada deploy y el bot se quedaba sin señales ("Estrategias validadas
activas: NINGUNA").

**Solución** (nuevas variables):

| Variable | Default | Qué hace |
|---|---|---|
| `REQUIERE_BACKTEST` | `true` | `true` = exige estrategias validadas; `false` = envía señales SIN validación (bajo tu responsabilidad) |
| `AUTO_BACKTEST` | `true` | Si el informe falta, el bot lo **genera solo al arrancar** (descarga velas + backtest 70/30 con costes reales; la 1ª vez tarda unos minutos) y te avisa por Telegram |
| `BACKTEST_SYMBOL` | `BTC-USDT` | Símbolo del backtest automático |
| `BACKTEST_MESES` | `12` | Meses de histórico |

Flujo al arrancar sin informe:
1. Telegram: "🧮 Generando informe de backtest automático…"
2. Descarga 1h/4h/5m y ejecuta el backtest 70/30 de las 3 estrategias
3. Guarda el informe y avisa: "· Tendencia 1h: ✅ validada · …"
4. A partir de ahí solo envía señales de estrategias validadas

**Importante en Railway**: monta un **Volume** en `/data` con `DATA_DIR=/data` y
`DB_PATH=/data/senales.db` para que el informe y las velas NO se re-descarguen
en cada reinicio. Sin volumen, el bot funciona pero repite el backtest automático
en cada deploy (unos minutos extra).

**Honestidad de los datos**: la auto-validación usa los mismos costes reales
(fee taker 0.05%, slippage, funding constante). Si una estrategia no gana en el
30% final, el bot NO la envía — así sucesivamente: solo se activa lo validado.

## 🌍 Análisis de TODAS las monedas de BingX (default)

`UNIVERSO_MODO=todos` (ahora es el **default**) analiza **todos los perpetuos
USDT activos** del exchange (~1.300 pares), sin filtros de volumen ni spread:

- Se ordenan por **volumen 24h** (los más líquidos se analizan primero; si un
  barrido se trunca por reinicio, nunca se pierden los mejores pares).
- Solo se descargan velas de las estrategias **validadas** por el backtest
  (las no validadas no consumen peticiones).
- De todos los hallazgos del barrido, se ranquea por score y **solo se envían
  las TOP N** (`TOP_SENALES_CICLO=3`), así el Telegram no se inunda.

**Timing recomendado** para el modo `todos`:

| Variable | Recomendado | Por qué |
|---|---|---|
| `SCAN_INTERVAL` | `900` (15 min) | Un barrido completo de ~1.300 pares tarda varios minutos |
| `RATE_POR_SEGUNDO` | `25` | Margen seguro bajo el límite real (~300/10s medido) |
| `TOP_SENALES_CICLO` | `3` | Solo las mejores señales por barrido |

Si prefieres barridos más rápidos y pares con spreads buenos, pon
`UNIVERSO_MODO=liquido` + `TOP_N_SENALES=30` (comportamiento anterior).

## ⚠️ Aviso

Esto es una herramienta de análisis, **no asesoramiento financiero**. Las
señales pueden fallar; opera con riesgo limitado y bajo tu responsabilidad.